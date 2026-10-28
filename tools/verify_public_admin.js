// Exercise administration through actual controls, using a disposable invited account.
const {chromium}=require('playwright'),fs=require('node:fs'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const base=process.env.GUANDAN_ACCEPT_BASE||'http://127.0.0.1:8766';
const output='data/public_service/admin-ui.json',receipt={base,started:new Date().toISOString(),checks:[],errors:[]};
async function main(){const browser=await chromium.launch();try{
  const a=await browser.newPage(),b=await browser.newPage();
  for(const p of [a,b]){p.setDefaultTimeout(15000);p.on('pageerror',e=>receipt.errors.push(e.message));}
  const go=async(p,url)=>{await p.goto(base+url);await p.waitForFunction(()=>!document.querySelector('main')?.inert);};
  const login=async(p,u,token)=>{await go(p,'/login');await p.locator('[name=name]').fill(u.name);await p.locator('[name=password]').fill(u.password);if(token)await p.locator('[name=token]').fill(token);await p.getByRole('button',{name:'进入牌桌大厅'}).click();};
  const admin=JSON.parse(fs.readFileSync('instance/service/private/qa-browser-users.json'))[0];
  await login(a,admin);await a.waitForURL(base+'/');await go(a,'/admin');await a.locator('#invite').click();
  await a.locator('#invite-result').filter({hasText:'邀请码'}).waitFor();
  const token=(await a.locator('#invite-result').textContent()).split('：').at(-1);
  const user={name:'qa-roles-'+Date.now(),password:crypto.randomBytes(18).toString('base64url')};
  await login(b,user,token);await b.waitForURL(base+'/');await go(b,'/settings');
  const uid=await b.evaluate(async()=> (await (await fetch('/api/session')).json()).user.id);
  for(const path of ['/api/admin/users','/api/eval/history'])assert.equal(await b.evaluate(async p=>(await fetch(p)).status,path),403);
  assert.equal(await b.evaluate(async()=> (await fetch('/api/preferences',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})).status),400);
  await b.locator('#preferences-form [name=funding]').selectOption('personal');await b.locator('#preferences-form button').click();await b.locator('#notice').filter({hasText:'已保存'}).waitFor();
  const invalid=await b.evaluate(async()=>{const before=await api('/api/preferences');let rejected=false;try{await api('/api/preferences',{...before.selection,model:'not-approved'});}catch(e){rejected=e.status===400;}return {before,after:await api('/api/preferences'),rejected};});
  assert.equal(invalid.rejected,true);assert.deepEqual(invalid.before,invalid.after);
  receipt.checks.push('invitation redeemed in browser; ordinary user blocked from admin/Eval; missing CSRF rejected; invalid preferences preserve previous value');
  const replacement=crypto.randomBytes(18).toString('base64url');
  await go(a,'/admin');await a.locator('#account-select').selectOption(uid);await a.locator('#account-form [name=password]').fill(replacement);await a.locator('#account-form button[value=reset]').click();await a.locator('#notice').filter({hasText:'账号已更新'}).waitFor();
  await go(b,'/settings');await b.waitForURL(base+'/login');
  await login(b,user);await b.locator('#notice').filter({hasText:'无效'}).waitFor();
  user.password=replacement;await login(b,user);await b.waitForURL(base+'/');
  receipt.checks.push('password reset invalidates old session and old password; replacement password signs in');
  for(const value of ['disable','enable']){await a.locator('#account-select').selectOption(uid);await a.locator(`#account-form button[value=${value}]`).click();await a.waitForFunction(()=>!document.querySelector('#account-form').dataset.busy);
    if(value==='disable'){await go(b,'/settings');await b.waitForURL(base+'/login');}}
  await login(b,user);await b.waitForURL(base+'/');await b.locator('#logout').click();await b.waitForURL(base+'/login');
  receipt.checks.push('disable invalidates session; enable allows login; logout completes');
  // Leave the disposable account disabled, without retaining its password.
  await a.locator('#account-select').selectOption(uid);await a.locator('#account-form button[value=disable]').click();await a.waitForFunction(()=>!document.querySelector('#account-form').dataset.busy);
  await a.locator('#profiles-form button').click();await a.locator('#notice').filter({hasText:'白名单已保存'}).waitFor();
  const previous=await a.locator('#profiles-json').inputValue();await a.locator('#profiles-json').fill('{}');await a.locator('#profiles-form button').click();await a.waitForFunction(()=>!document.querySelector('#profiles-form').dataset.busy);
  await go(a,'/admin');assert.deepEqual(JSON.parse(await a.locator('#profiles-json').inputValue()),JSON.parse(previous));
  receipt.checks.push('admin saves valid provider whitelist; empty replacement is rejected and persisted settings survive reload');
  assert.deepEqual(receipt.errors,[]);receipt.status='passed';
}catch(e){receipt.status='failed';receipt.error=e.stack;throw e;}finally{fs.writeFileSync(output,JSON.stringify(receipt,null,2));await browser.close();}}
main().catch(e=>{console.error(e.message);process.exitCode=1;});

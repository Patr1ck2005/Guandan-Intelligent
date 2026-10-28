// Explicit real provider acceptance using the operator's already-saved personal selection.
const {chromium}=require('playwright'),fs=require('node:fs'),assert=require('node:assert/strict');
if(!process.argv.includes('--paid'))throw new Error('--paid required');
const base='http://127.0.0.1:8766',result={base,started:new Date().toISOString(),checks:[],answers:[],errors:[]};
async function main(){const browser=await chromium.launch();try{
 const p=await browser.newPage({viewport:{width:1440,height:1000}});p.setDefaultTimeout(20000);
 p.on('pageerror',e=>result.errors.push(e.message));p.on('dialog',d=>d.accept());
 const go=async url=>{await p.goto(base+url);await p.waitForFunction(()=>!document.querySelector('main')?.inert);};
 await go('/login');const person=JSON.parse(fs.readFileSync('instance/service/private/qa-browser-users.json'))[0];
 await p.locator('[name=name]').fill(person.name);await p.locator('[name=password]').fill(person.password);await p.getByRole('button',{name:'进入牌桌大厅'}).click();await p.waitForURL(base+'/');await p.waitForFunction(()=>!document.querySelector('main').inert);
 await p.locator('#create-room-form [name=name]').fill('Acceptance real coach browser');await p.locator('#create-room-form [name=mode]').selectOption('practice');await p.locator('#create-room-form [name=ai]').selectOption('blind');await p.locator('#create-room-form button').click();await p.waitForURL(/\/game\?room=/);await p.waitForFunction(()=>roomState?.status==='lobby');
 await p.getByRole('button',{name:'准备',exact:true}).click();await p.waitForFunction(()=>roomState.members[0].ready);await p.getByRole('button',{name:'确认并开局'}).click();await p.waitForFunction(()=>roomState.game?.hand.length===27);
 const converse=async source=>{
  await p.locator('#coach-open').click();await p.locator('#coach-profile').filter({hasText:'个人 Key'}).waitFor();await p.locator('#coach-freeze').click();await p.locator('#coach-status').filter({hasText:'已冻结'}).waitFor({timeout:30000});
  const facts=await p.locator('#coach-facts').textContent();
  for(const [i,q] of ['请根据现有候选解释这一手的主要选择，不猜对手手牌。','请继续说明对家的配合，只讨论刚才那张快照。'].entries()){
   await p.locator('#coach-question').fill(q);await p.locator('#coach-send').click();await p.waitForFunction(n=>document.querySelectorAll('#coach-messages .answer').length===n,i+1,{timeout:75000});
   const answer=await p.locator('#coach-messages .answer').nth(i).textContent();assert.ok(answer.includes('deepseek-v4.1-flash'));assert.equal(await p.locator('#coach-facts').textContent(),facts);
   result.answers.push({source,turn:i+1,model:'deepseek-v4.1-flash',characters:answer.length});
  }
  result.checks.push(source+' actual model explanation and follow-up displayed against unchanged snapshot facts');
  await p.screenshot({path:'data/public_service/ui/coach-'+source+'.png',fullPage:true});await p.locator('#coach-close').click();
 };
 await converse('game');await p.evaluate(()=>sendCommand('close'));
 await go('/arena');await p.getByRole('button',{name:'真实牌桌',exact:true}).click();await p.waitForFunction(()=>T.sid&&T.detail);await converse('arena');
 assert.deepEqual(result.errors,[]);result.status='passed';
}catch(e){result.status='failed';result.error=e.stack;throw e;}finally{fs.writeFileSync('data/public_service/coach-ui.json',JSON.stringify(result,null,2));await browser.close();}}
main().catch(e=>{console.error(e.message);process.exitCode=1;});

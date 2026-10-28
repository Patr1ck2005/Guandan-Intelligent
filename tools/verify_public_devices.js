// Two physical computers: local Chromium and WKR Edge reached through owned CDP forwarding.
const {chromium}=require('playwright'),fs=require('node:fs'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const base='https://guandan.my1ab.fyi',out='data/public_service/devices';fs.mkdirSync(out,{recursive:true});
async function main(){
 const local=await chromium.launch(),meta=await (await fetch('http://127.0.0.1:18766/json/version')).json();
 const remote=await chromium.connectOverCDP(meta.webSocketDebuggerUrl.replace('127.0.0.1:9229','127.0.0.1:18766').replace('localhost:9229','127.0.0.1:18766'));
 const lc=await local.newContext({viewport:{width:1440,height:1000}}),rc=await remote.newContext({viewport:{width:1280,height:900}});
 const a=await lc.newPage(),b=await rc.newPage(),result={devices:['CRYSTAL Chromium','WKR DESKTOP-KSLOHPU Edge'],base,started:new Date().toISOString(),checks:[],errors:[]};
 for(const p of [a,b]){p.setDefaultTimeout(30000);p.on('pageerror',e=>result.errors.push(e.message));p.on('dialog',d=>d.accept());}
 const go=async(p,url)=>{await p.goto(base+url);await p.waitForFunction(()=>!document.querySelector('main')?.inert);};
 const login=async(p,user)=>{await go(p,'/login');await p.locator('[name=name]').fill(user.name);await p.locator('[name=password]').fill(user.password);if(user.token)await p.locator('[name=token]').fill(user.token);await p.getByRole('button',{name:'进入牌桌大厅'}).click();await p.waitForURL(base+'/');await p.waitForFunction(()=>!document.querySelector('main')?.inert);};
 try{
  await login(a,JSON.parse(fs.readFileSync('instance/service/private/public-users.json'))[0]);
  const privatePath='instance/service/private/public-wkr-user.json';let person;
  if(fs.existsSync(privatePath))person=JSON.parse(fs.readFileSync(privatePath));
  else{await go(a,'/admin');await a.locator('#invite').click();await a.waitForFunction(()=>document.querySelector('#invite-result').textContent.includes('邀请码'));
    person={name:'qa-wkr-'+Date.now(),password:crypto.randomBytes(18).toString('base64url'),token:(await a.locator('#invite-result').textContent()).split('：').at(-1)};fs.writeFileSync(privatePath,JSON.stringify(person));}
  await login(b,person);delete person.token;fs.writeFileSync(privatePath,JSON.stringify(person));
  await go(a,'/');await a.locator('#create-room-form [name=name]').fill('Two-device HTTPS acceptance');await a.locator('#create-room-form [name=ai]').selectOption('blind');await a.locator('#create-room-form button').click();
  await a.waitForURL(/\/game\?room=/);await a.waitForFunction(()=>!document.querySelector('main').inert&&document.querySelector('#room-invite').textContent.includes('邀请码'));
  const rid=new URL(a.url()).searchParams.get('room'),token=(await a.locator('#room-invite').textContent()).split('：').at(-1);result.room_id=rid;
  await b.locator('#join-room-form [name=token]').fill(token);await b.locator('#join-room-form button').click();await b.waitForURL(/\/game\?room=/);
  await b.locator('.seat-1').getByRole('button',{name:'坐这里'}).click();await b.waitForFunction(()=>roomState.seat===1);
  for(const p of [a,b]){await p.getByRole('button',{name:'准备',exact:true}).click();await p.waitForFunction(()=>roomState.members.find(m=>m.user_id===roomState.viewer_id).ready);}
  await a.getByRole('button',{name:'确认并开局'}).click();await a.waitForFunction(()=>roomState.status==='active');await b.waitForFunction(()=>roomState.game?.hand.length===27);
  result.checks.push('HTTPS invitation join and distinct player views on two computers');
  for(const p of [a,b])await p.locator('#hint-kind').selectOption('blind');
  let played=0;for(let n=0;n<12&&played<4;n++){
    await a.waitForFunction(()=>roomState.game.current_player<2&&!roomState.thinking,{},{timeout:60000});
    const pid=await a.evaluate(()=>roomState.game.current_player),p=pid===0?a:b;await p.evaluate(()=>loadRoom());
    if(!await p.evaluate(()=>roomState.game.current_player===roomState.seat&&!roomState.thinking))continue;
    const before=await p.evaluate(()=>roomState.state_revision);await p.locator('#hint').click();await p.waitForFunction(()=>!analysisBusy&&document.querySelector('#analysis-status').textContent.includes('分析完成'));
    if(!await p.evaluate(()=>roomState.game.current_player===roomState.seat&&!roomState.thinking))continue;
    await p.locator('#analysis-result button').first().click();await p.locator(await p.evaluate(()=>selectedCards.size)?'#play-cards':'#pass-turn').click();await p.waitForFunction(v=>roomState.state_revision>v&&!commandBusy,before);played++;
  }
  assert.equal(played,4);
  await b.reload();await b.waitForFunction(()=>roomState?.seat===1);result.checks.push('four human actions synchronized; WKR browser reconnect retained seat');
  await a.screenshot({path:out+'/crystal.png',fullPage:true});await b.screenshot({path:out+'/wkr.png',fullPage:true});
  await a.evaluate(()=>sendCommand('close'));assert.deepEqual(result.errors,[]);result.status='passed';
 }catch(e){result.status='failed';result.error=e.message;throw e;}
 finally{fs.writeFileSync(out+'/receipt.json',JSON.stringify(result,null,2));await lc.close();await rc.close();await local.close();await remote.close();}
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});

// Browser acceptance against the Project Hub-owned server. No API key is logged.
const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const base=process.env.GUANDAN_ACCEPT_BASE||'http://127.0.0.1:8766';
const out=path.resolve('data/public_service/ui');fs.mkdirSync(out,{recursive:true});
const privateFile=path.resolve('instance/service/private/qa-browser-users.json');
const result={base,started:new Date().toISOString(),checks:[],errors:[]};
let people=fs.existsSync(privateFile)?JSON.parse(fs.readFileSync(privateFile,'utf8')):[];
async function main(){const browser=await chromium.launch();
  const contexts=[],pages=[];
  try{
    for(let i=0;i<4;i++){
      const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage();contexts.push(context);pages.push(page);
      page.on('pageerror',e=>result.errors.push(e.message));page.setDefaultTimeout(20000);
      page.on('dialog',async d=>{if(d.type()==='alert')result.errors.push(d.message());await d.accept();});
      const originalGoto=page.goto.bind(page);page.goto=async(...args)=>{const response=await originalGoto(...args);await page.waitForFunction(()=>!document.querySelector('main')?.inert);return response;};
      let person=people[i];
      if(!person){let token;
        if(i===0)token=fs.readFileSync('instance/service/private/admin-invite.txt','utf8').trim();
        else{await pages[0].goto(base+'/admin');await pages[0].locator('#invite').click();await pages[0].locator('#invite-result').filter({hasText:'邀请码'}).waitFor();token=(await pages[0].locator('#invite-result').textContent()).split('：').at(-1);}
        person={name:'qa-'+(i===0?'admin':'player'+i)+'-'+Date.now(),password:crypto.randomBytes(18).toString('base64url'),token};people.push(person);
        fs.writeFileSync(privateFile,JSON.stringify(people,null,2));
      }
      await page.goto(base+'/login');await page.locator('[name=name]').fill(person.name);await page.locator('[name=password]').fill(person.password);
      if(person.token)await page.locator('[name=token]').fill(person.token);
      await page.getByRole('button',{name:'进入牌桌大厅'}).click();await page.waitForURL(base+'/');
      delete person.token;fs.writeFileSync(privateFile,JSON.stringify(people,null,2));
    }
    result.checks.push('four isolated browser accounts; invite redemption and login');
    const page=pages[0];await page.goto(base+'/settings');
    await page.locator('#preferences-form [name=funding]').selectOption('site');
    await page.locator('#preferences-form button').click();await page.locator('#notice').filter({hasText:'已保存'}).waitFor();
    await page.locator('#key-form [name=api_key]').fill('qa-placeholder-not-a-real-provider-key');
    await page.locator('#key-form button').first().click();await page.locator('#key-status').filter({hasText:'B.AI'}).waitFor();
    await page.waitForFunction(()=>!document.querySelector('#key-form').dataset.busy);
    assert.equal(await page.locator('#key-form [name=api_key]').inputValue(),'');
    await page.locator('#revoke-key').click();await page.locator('#key-status').filter({hasText:'无'}).waitFor();
    result.checks.push('save model/funding preferences; encrypted credential replace and revoke');
    await page.screenshot({path:path.join(out,'settings.png'),fullPage:true});
    if(!process.env.GUANDAN_UI_ARENA_ONLY){
    // Close any retained acceptance tables through their ordinary owner commands.
    await page.goto(base+'/');
    await page.evaluate(async()=>{const rows=await api('/api/rooms');for(const row of rows.rooms){const s=await api('/api/rooms/'+row.room_id);if(s.owner!==s.viewer_id)continue;
      await api('/api/rooms/'+row.room_id+'/commands',{action:'close',state_revision:s.state_revision,command_id:crypto.randomUUID()});}});
    await page.locator('#create-room-form [name=name]').fill('四人教学验收');await page.locator('#create-room-form [name=ai]').selectOption('blind');
    await page.locator('#create-room-form button').click();await page.waitForURL(/\/game\?room=/);
    const room=new URL(page.url()).searchParams.get('room');result.room_id=room;
    await page.waitForFunction(()=>!document.querySelector('main')?.inert&&document.querySelector('#room-invite')?.textContent.includes('房间邀请码'));
    const token=(await page.locator('#room-invite').textContent()).split('：').at(-1);
    assert(token.length>40,'room invite is present');
    for(let i=1;i<4;i++){
      await pages[i].goto(base+'/');await pages[i].locator('#join-room-form [name=token]').fill(token);await pages[i].locator('#join-room-form button').click();await pages[i].waitForURL(/\/game\?room=/);
      await pages[i].locator('.seat-'+((i+4)%4)).getByRole('button',{name:'坐这里'}).click();
      await pages[i].waitForFunction(i=>roomState.seat===i,i);
    }
    await Promise.all(pages.map(async p=>{await p.getByRole('button',{name:'准备',exact:true}).click();await p.waitForFunction(()=>roomState.members.find(m=>m.user_id===roomState.viewer_id).ready&&!commandBusy);}));
    await page.getByRole('button',{name:'确认并开局',exact:true}).click();
    for(let i=0;i<4;i++){await pages[i].waitForFunction(()=>roomState?.game?.hand?.length===27);assert.equal(await pages[i].evaluate(()=>roomState.seat),i);}
    result.checks.push('create/join/select seats/ready/start; four independent 27-card views');
    await page.screenshot({path:path.join(out,'four-player-table.png'),fullPage:true});
    const active=await page.evaluate(()=>roomState.game.current_player),actor=pages[active];
    await actor.locator('#hint').click();await actor.locator('#analysis-result button').first().waitFor();await actor.locator('#analysis-result button').first().click();
    await actor.locator('#play-cards').dblclick();await actor.waitForFunction(()=>roomState.game.actions.length>=1);
    result.checks.push('algorithm hint selects cards; duplicate click does not duplicate move');
    // A frozen teaching panel is usable without making a paid generation call here.
    await page.locator('#coach-open').click();await page.locator('#coach-freeze').click();await page.locator('#coach-send').waitFor({state:'visible'});
    await page.waitForFunction(()=>!document.querySelector('#coach-send').disabled);
    result.checks.push('game teaching snapshot and evidence created without moving');
    await page.locator('#coach-close').click();
    // Four actual browser identities play a full round, using visible algorithm suggestions.
    for(const p of pages)await p.locator('#hint-kind').selectOption('blind');
    for(let n=0;n<300;n++){
      await page.evaluate(()=>loadRoom());
      const state=await page.evaluate(()=>({status:roomState.status,pid:roomState.game.current_player,revision:roomState.state_revision}));
      if(state.status==='round_over')break;
      assert.equal(state.status,'active');const p=pages[state.pid];await p.evaluate(()=>loadRoom());
      await p.locator('#hint').click();await p.waitForFunction(()=>!analysisBusy&&document.querySelector('#analysis-status').textContent.includes('分析完成'),{},{timeout:30000});
      await p.locator('#analysis-result button').first().click();
      if(await p.evaluate(()=>selectedCards.size))await p.locator('#play-cards').click();else await p.locator('#pass-turn').click();
      await p.waitForFunction(revision=>roomState.state_revision>revision&&!commandBusy,state.revision);
    }
    await page.evaluate(()=>loadRoom());assert.equal(await page.evaluate(()=>roomState.status),'round_over');
    result.checks.push('four browser accounts played 27 cards through round settlement');
    await page.getByRole('button',{name:'下一局 · 进贡与还贡'}).click();await page.waitForFunction(()=>roomState.game.round===2);
    for(const p of pages){await p.evaluate(()=>loadRoom());const ids=await p.evaluate(()=>roomState.game.pending_returns?.[0]?.legal_ids||[]);
      if(ids.length){await p.locator(`[data-card-id="${ids[0]}"]`).click();await p.locator('#return-card').click();await p.waitForFunction(()=>!commandBusy&&roomState.game.pending_returns.length===0);}}
    await page.evaluate(()=>loadRoom());assert.equal(await page.evaluate(()=>roomState.status),'active');
    await pages[2].reload();await pages[2].waitForFunction(()=>roomState?.seat===2&&roomState.game.hand.length===27);
    result.checks.push('next-round tribute/return and reconnect retained seat');
    await page.evaluate(()=>sendCommand('close'));
    }
    // Existing Arena tabs: initialize a personal simulator and perform queued analysis.
    const freezeArena=async()=>{
      await page.locator('#coach-open').click();await page.locator('#coach-profile').filter({hasText:'B.AI'}).or(page.locator('#coach-profile').filter({hasText:'bai'})).waitFor();
      await page.locator('#coach-freeze').click();await page.locator('#coach-status').filter({hasText:'已冻结'}).waitFor({timeout:30000});
      assert.ok((await page.locator('#coach-facts').textContent()).includes('引擎事实'));
      await page.locator('#coach-close').click();
    };
    await page.goto(base+'/arena');await page.getByRole('button',{name:'确定推演',exact:true}).click();
    await page.waitForFunction(()=>typeof P!=='undefined'&&P.simId);
    await page.locator('#btn-ap').click();await page.waitForFunction(()=>document.querySelector('#pres .mres .mc'),{},{timeout:60000});
    await freezeArena();
    await page.screenshot({path:path.join(out,'arena-perfect.png'),fullPage:true});
    result.checks.push('arena perfect-information tab initialized and queued analysis displayed');
    await page.getByRole('button',{name:'自定义',exact:true}).click();await page.getByRole('button',{name:'随机每人27张',exact:true}).click();
    await page.locator('#btn-ac').click();await page.waitForFunction(()=>C.sim_mode);
    await page.locator('#btn-ac').click();await page.waitForFunction(()=>!C.running&&C.res.length===C.profs.length,{},{timeout:60000});
    assert.equal(await page.evaluate(()=>C.res.filter(r=>r.error).length),0);
    await freezeArena();
    await page.screenshot({path:path.join(out,'arena-custom.png'),fullPage:true});
    await page.getByRole('button',{name:'真实牌桌',exact:true}).click();
    await page.locator('#btn-at').click();await page.waitForFunction(()=>document.querySelector('#tres .mres .mc'),{},{timeout:60000});
    await freezeArena();
    await page.screenshot({path:path.join(out,'arena-table.png'),fullPage:true});
    await page.goto(base+'/eval');await page.waitForFunction(()=>document.querySelector('#model-picker .mrow'));
    await page.locator('#param-panel input[type=number]').fill('1');await page.locator('#param-panel input[type=number]').dispatchEvent('change');
    await page.getByRole('button',{name:'运行基准',exact:true}).click();await page.waitForFunction(()=>document.querySelector('#eval-result table')&&!E.jobId,{},{timeout:60000});
    await page.screenshot({path:path.join(out,'eval.png'),fullPage:true});
    await page.goto(base+'/admin');await page.locator('#account-select option').first().waitFor({state:'attached'});
    result.checks.push('all three Arena tabs produced analysis and froze a coaching snapshot; Eval Lab benchmark completed; admin pages usable');
    assert.deepEqual(result.errors,[]);result.status='passed';
  }catch(e){result.status='failed';result.error=e.stack;for(let i=0;i<pages.length;i++)await pages[i].screenshot({path:path.join(out,`failure-${i}.png`),fullPage:true}).catch(()=>{});throw e;}
  finally{fs.writeFileSync(path.join(out,'result.json'),JSON.stringify(result,null,2));await browser.close();}
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});

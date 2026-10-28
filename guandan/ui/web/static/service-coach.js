// A conversation owns a frozen player view; it never submits a game command.
(()=>{
  const style=document.createElement('link');style.rel='stylesheet';style.href='/static/service-coach.css';document.head.append(style);
  const launch=document.createElement('button');launch.className='coach-launch';launch.id='coach-open';launch.textContent='分析此局面 · 教练';document.body.append(launch);
  const panel=document.createElement('section');panel.className='coach-panel';panel.hidden=true;
  panel.innerHTML=`<div><button id="coach-close" style="float:right">关闭</button><h3>固定局面教练</h3></div>
    <p>冻结自己的玩家视角。追问一直讨论这张快照，不会替你落子。</p>
    <p id="coach-profile"></p><a href="/settings">更换个人模型与付费来源</a>
    <label id="coach-perspective-label">模拟器玩家视角 <select id="coach-perspective"><option value="0">P0</option><option value="1">P1</option><option value="2">P2</option><option value="3">P3</option></select></label>
    <button id="coach-freeze">冻结当前局面</button><button id="coach-cancel" hidden>取消任务</button>
    <p id="coach-status" role="status"></p><div id="coach-facts"></div><div id="coach-messages"></div>
    <form id="coach-form"><textarea id="coach-question" rows="3" maxlength="4000" placeholder="例如：为什么保留这组对子？" required></textarea><button id="coach-send" disabled>发送追问</button></form>`;
  document.body.append(panel);const el=id=>document.getElementById('coach-'+id);let frozen=null,choice=null,task=null,busy=false,frozenSource=null;
  const isArena=location.pathname==='/arena';el('perspective-label').hidden=!isArena;
  const write=(id,value)=>{el(id).textContent=value;};
  async function req(path,body){const response=await fetch(path,{method:body===undefined?'GET':'POST',headers:{'Content-Type':'application/json','X-CSRFToken':document.querySelector('meta[name="csrf-token"]').content},body:body===undefined?undefined:JSON.stringify(body)});
    const value=await response.json();if(!response.ok)throw new Error(value.error||'请求失败');return value;}
  async function awaitTask(value){if(!value.task_id||value.snapshot||value.answer)return value;
    task=value.task_id;el('cancel').hidden=false;
    for(;;){const t=await req('/api/tasks/'+task);write('status',t.status==='queued'?`排队等待 · ${t.queued_ms}ms`:'正在分析，请稍候…');
      if(t.status==='complete')return t.result;if(['failed','cancelled','interrupted'].includes(t.status))throw new Error(`任务 ${t.status}：${t.error||'已停止'}`);
      await new Promise(r=>setTimeout(r,700));}}
  function sourceKey(){if(!isArena)return typeof roomState==='undefined'?null:roomState?.room_id;
    const tab=document.querySelector('.arena-row.on')?.id;
    return JSON.stringify([tab,tab==='row-table'?T.sid:tab==='row-perfect'?P.simId:C.simId,Number(el('perspective').value)]);}
  async function source(){if(!isArena){if(typeof roomState==='undefined'||!roomState?.game)throw new Error('请先开局');return {source:'room',room_id:roomState.room_id};}
    const active=document.querySelector('.arena-row.on')?.id,state=active==='row-perfect'?P:active==='row-table'?T:C;
    if(active==='row-table'){
      if(!T.sid||!T.detail)throw new Error('请先选择牌桌场景');
      // This tab is read-only; create an owned simulator solely for this frozen conversation.
      const value=await req('/api/arena/sim/init',{scenario_id:T.sid});
      return {source:'arena',sim_id:value.sim_id,perspective:Number(el('perspective').value)};}
    if(!state?.simId)throw new Error('请先初始化当前页签的模拟局面');return {source:'arena',sim_id:state.simId,perspective:Number(el('perspective').value)};}
  function setBusy(on){busy=on;el('freeze').disabled=on;el('send').disabled=on||!frozen;el('cancel').hidden=!on||!task;}
  launch.onclick=async()=>{panel.hidden=false;try{const pref=await req('/api/preferences');choice=pref.selection;
    write('profile',choice?`${choice.profile} / ${choice.model} · ${choice.speed==='quick'?'low':'high'} / 8192 · ${choice.funding==='site'?'站点额度':'个人 Key'}`:'请先在个人设置中明确选择模型和付费来源。');}catch(e){write('status',e.message);}};
  el('close').onclick=()=>panel.hidden=true;
  el('cancel').onclick=async()=>{if(task)await req('/api/tasks/'+task+'/cancel',{});};
  el('freeze').onclick=async()=>{if(busy)return;setBusy(true);try{if(!choice)throw new Error('请先保存个人模型选择。');const key=sourceKey(),input=await source();
    const value=await awaitTask(await req('/api/coach/sessions',{...input,selection:choice}));frozen=value;
    frozenSource=key;
    write('status',`已冻结 P${value.snapshot.player_id} · 第 ${value.snapshot.round} 局 / 第 ${value.snapshot.trick} 墩`);
    const facts=el('facts');facts.replaceChildren();
    for(const [title,lines] of [
      ['引擎事实',[`你的手牌：${value.snapshot.hand.map(c=>c.display).join(' ')}`,`其他座位手牌数：${JSON.stringify(value.snapshot.other_hand_sizes)}`,`公开行动 ${value.snapshot.actions.length} 条`]],
      ['算法估计 · 胜率未知',value.evidence.map(c=>`#${c.id} ${c.combo_type} ${(c.cards||[]).join(' ')} · 分数 ${c.score??'未知'}`)]]){
      const detail=document.createElement('details'),summary=document.createElement('summary');summary.textContent=title;detail.append(summary);for(const line of lines){const p=document.createElement('p');p.textContent=line;detail.append(p);}facts.append(detail);}
    el('messages').replaceChildren();
  }catch(e){write('status',e.message);}finally{task=null;setBusy(false);}};
  el('form').onsubmit=async event=>{event.preventDefault();if(busy||!frozen)return;setBusy(true);const question=el('question').value;
    try{const answer=await awaitTask(await req('/api/coach/sessions/'+frozen.session_id+'/messages',{question}));
      const p=document.createElement('p');p.className='answer';p.textContent=`你：${question}\n\n模型生成解释：\n${answer.answer}\n\n引用候选：${(answer.candidate_ids||[]).map(i=>'#'+i).join('、')||'无'}\n${answer.model} · ${answer.elapsed_ms}ms · ${answer.usage?.total_tokens??'未知'} tokens · 费用未知`;
      el('messages').append(p);el('question').value='';write('status',answer.stale?'局面已变化，仍在讨论旧快照；可以重新冻结。':'可以继续追问这张快照。');
    }catch(e){write('status',e.message);}finally{task=null;setBusy(false);}};
  setInterval(async()=>{if(!frozen||busy||panel.hidden)return;try{const s=await req('/api/coach/sessions/'+frozen.session_id);if(s.stale||sourceKey()!==frozenSource)write('status','局面已变化，仍在讨论旧快照；可以重新冻结。');}catch(e){write('status',e.message);}},2500);
})();

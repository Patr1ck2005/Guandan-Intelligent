'use strict';
const $ = (id) => document.getElementById(id);
const text = (node, value) => {node.textContent = value; return node;};
const element = (tag, value, cls) => {const e=document.createElement(tag);if(value!=null)e.textContent=value;if(cls)e.className=cls;return e;};
let csrf = document.querySelector('meta[name="csrf-token"]').content;
let profiles = {}, selection = null;
function notice(value) {$('notice').textContent=value;}
async function api(path, body, method='POST') {
  const ctrl = new AbortController(), timer=setTimeout(()=>ctrl.abort(),15000);
  try {
    const response=await fetch(path,{method:body===undefined?'GET':method,signal:ctrl.signal,
      headers:{'Content-Type':'application/json','X-CSRFToken':csrf},body:body===undefined?undefined:JSON.stringify(body)});
    const value=await response.json();
    if(!response.ok){if(response.status===401 && location.pathname!='/login')location.assign('/login');const error=new Error(value.error||`请求失败 ${response.status}`);error.status=response.status;throw error;}
    if(value.csrf_token)csrf=value.csrf_token;
    return value;
  } catch(e){if(e.name==='AbortError')throw new Error('连接超时。动作结果可能已提交，请刷新局面后核对。');throw e;}
  finally{clearTimeout(timer);}
}
function bindForm(id, fn) {
  const form=$(id);if(!form)return;
  form.addEventListener('submit',async event=>{event.preventDefault();if(form.dataset.busy)return;
    form.dataset.busy='1';const buttons=[...form.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);
    try{await fn(Object.fromEntries(new FormData(form)),event.submitter);}
    catch(e){notice(e.message);}finally{delete form.dataset.busy;buttons.forEach(b=>b.disabled=false);}});
}
async function loadProfiles(){const p=await api('/api/llm/profiles');profiles=p.profiles;
  selection=(await api('/api/preferences')).selection;
  document.querySelectorAll('.model-fields').forEach(container=>modelFields(container,selection));}
function option(select,value,label){const o=element('option',label);o.value=value;select.append(o);}
function modelFields(container,initial){container.replaceChildren();
  const fields={};for(const [name,label] of [['profile','服务'],['model','模型'],['funding','付费来源'],['speed','推理档位']]){
    const l=element('label',label),s=element('select');s.name=name;l.append(s);container.append(l);fields[name]=s;}
  for(const [id,p] of Object.entries(profiles))option(fields.profile,id,p.label);
  const change=()=>{fields.model.replaceChildren();for(const m of profiles[fields.profile.value]?.models||[])option(fields.model,m,m);};
  fields.profile.onchange=change;if(initial)fields.profile.value=initial.profile;change();
  option(fields.funding,'','请选择');option(fields.funding,'site','站点额度 · 每天 20 次 / 全站 200 次');option(fields.funding,'personal','个人 API Key');
  fields.funding.required=true;option(fields.speed,'standard','标准 · high / 8192');option(fields.speed,'quick','快速试用 · low / 8192');
  if(initial){fields.model.value=initial.model;fields.funding.value=initial.funding;fields.speed.value=initial.speed||'standard';}}
function selected(data){return {profile:data.profile,model:data.model,funding:data.funding,speed:data.speed};}
async function settings(){await loadProfiles();const keyProfile=$('key-profile');for(const [id,p] of Object.entries(profiles))option(keyProfile,id,p.label);
  bindForm('preferences-form',async d=>{await api('/api/preferences',selected(d));notice('模型选择已保存。');});
  const refresh=async()=>{const keys=(await api('/api/credentials')).credentials;$('key-status').textContent='已保存：'+(keys.map(k=>profiles[k.profile]?.label||k.profile).join('、')||'无');};
  bindForm('key-form',async d=>{try{await api('/api/credentials/'+d.profile,{api_key:d.api_key},'PUT');await refresh();notice('个人 Key 已加密保存。');}finally{$('key-form').elements.api_key.value='';}});
  $('revoke-key').onclick=async()=>{try{await api('/api/credentials/'+keyProfile.value,{},'DELETE');await refresh();notice('个人 Key 已撤销。');}catch(e){notice(e.message);}};
  await refresh();const u=await api('/api/usage');$('usage').append(element('p',`${u.day} · 新加坡时间 · 站点可用 ${u.site_remaining} 次 · 费用未知`));
  const table=element('table');table.append(element('tr'));for(const s of ['模型','来源','状态','耗时','已知 tokens'])table.firstChild.append(element('th',s));
  for(const c of u.calls){const row=element('tr');for(const v of [c.model,c.source==='site'?'站点':'个人',c.status,c.ended?`${((c.ended-c.started)*1000).toFixed(0)}ms`:'未知',c.usage?.total_tokens??'未知'])row.append(element('td',v));table.append(row);}$('usage').append(table);}
async function admin(){
  async function refresh(){const users=(await api('/api/admin/users')).users;$('users').replaceChildren();$('account-select').replaceChildren();
    for(const u of users){$('users').append(element('p',`${u.name} · ${u.role} · ${u.active?'启用':'停用'}`));option($('account-select'),u.id,u.name);}}
  await refresh();$('invite').onclick=async()=>{try{const r=await api('/api/admin/invites',{});text($('invite-result'),'一次性邀请码（7 天内有效）：'+r.token);}catch(e){notice(e.message);}};
  bindForm('account-form',async(d,b)=>{const body=b.value==='reset'?{password:d.password}:{active:b.value==='enable'};await api('/api/admin/users/'+d.uid,body);$('account-form').elements.password.value='';await refresh();notice('账号已更新，旧登录会话已失效。');});
  $('profiles-json').value=JSON.stringify((await api('/api/admin/profiles')).profiles,null,2);
  bindForm('profiles-form',async d=>{const saved=await api('/api/admin/profiles',JSON.parse(d.profiles));$('profiles-json').value=JSON.stringify(saved.profiles,null,2);notice('服务白名单已保存。');});
}
async function initialize(){
  if($('logout'))$('logout').onclick=async()=>{await api('/api/logout',{});location.assign('/login');};
  bindForm('login-form',async d=>{await api(d.token?'/api/redeem':'/api/login',d);location.assign('/');});
  if(location.pathname==='/settings')await settings();
  if(location.pathname==='/admin')await admin();
  if(location.pathname==='/')await lobby();
  if(location.pathname==='/game')await tablePage();
}
async function lobby(){await loadProfiles();
  const form=$('create-room-form'),ai=form.elements.ai;
  const fundingFields=()=>{const box=form.querySelector('.model-fields');box.hidden=ai.value!=='llm';box.querySelectorAll('select').forEach(s=>s.disabled=box.hidden);};
  ai.addEventListener('change',fundingFields);fundingFields();
  bindForm('create-room-form',async d=>{const r=await api('/api/rooms',{name:d.name,mode:d.mode,ai:d.ai,selection:selected(d)});sessionStorage.setItem('room-invite:'+r.room_id,r.invite);location.assign('/game?room='+r.room_id);});
  bindForm('join-room-form',async d=>{const r=await api('/api/rooms/join',{token:d.token.trim()});location.assign('/game?room='+r.room_id);});
  const refresh=async()=>{const data=await api('/api/rooms');$('room-list').replaceChildren();
    for(const r of data.rooms){const row=element('p'),a=element('a',`${r.name} · ${r.players} 人 · ${statusName(r.status)}`);a.href='/game?room='+r.room_id;row.append(a);$('room-list').append(row);}
    if(!data.rooms.length)$('room-list').append(element('p','还没有牌桌。创建一桌，或向朋友索取房间邀请码。'));};
  await refresh();setInterval(()=>refresh().catch(e=>notice(e.message)),10000);}
function statusName(s){return {lobby:'等待准备',active:'对局中',tribute:'等待还贡',round_over:'本局结算',complete:'整场结束',paused:'暂停',closed:'已关闭'}[s]||s;}
let roomState=null,roomId=null,minRevision=0,commandBusy=false,analysisBusy=false,analysisRevision=null,selectedCards=new Set(),roomTimer=null;
function cardLabel(id){if(id%54===52)return '小王';if(id%54===53)return '大王';const n=id%54;return ['♣','♦','♥','♠'][Math.floor(n/13)]+['2','3','4','5','6','7','8','9','10','J','Q','K','A'][n%13];}
function cardOrder(id,level){const n=id%54;if(n>=52)return n-36;const rank=n%13+2;return rank===level?15:rank;}
function comboLabel(type){return {PASS:'过牌',SINGLE:'单张',PAIR:'对子',TRIPLE:'三条',TRIPLE_PAIR:'三带二',STRAIGHT:'顺子',CONSECUTIVE_PAIRS:'连对',CONSECUTIVE_TRIPLES:'钢板',NORMAL_BOMB:'炸弹',STRAIGHT_FLUSH:'同花顺',ROCKET:'天王炸'}[type]||type;}
async function loadRoom(){const expected=roomId;const value=await api('/api/rooms/'+expected);
  if(value.room_id!==roomId||value.room_id!==expected||value.state_revision<minRevision||value.state_revision<(roomState?.state_revision||0))return;
  roomState=value;minRevision=value.state_revision;renderTable();}
async function sendCommand(action,extra={}){if(commandBusy||!roomState)return;commandBusy=true;renderTable();
  try{const cid=crypto.randomUUID();let ack;
    const send=()=>api('/api/rooms/'+roomId+'/commands',{action,...extra,state_revision:roomState.state_revision,command_id:cid});
    for(let retry=0;;retry++){try{ack=await send();break;}catch(e){if(e.status!==409||!['seat','ready'].includes(action)||retry>=3)throw e;await new Promise(r=>setTimeout(r,100+Math.random()*200));await loadRoom();}}
    minRevision=Math.max(minRevision,ack.state_revision);selectedCards.clear();await loadRoom();}
  catch(e){notice(e.message);await loadRoom();}finally{commandBusy=false;renderTable();}}
async function taskResult(taskId,onStatus){
  for(;;){const task=await api('/api/tasks/'+taskId);if(onStatus)onStatus(task);
    if(task.status==='complete')return task.result;
    if(['failed','cancelled','interrupted'].includes(task.status))throw new Error(`任务${{failed:'失败',cancelled:'已取消',interrupted:'已中断'}[task.status]}：${task.error||'请重新发起'}`);
    await new Promise(resolve=>setTimeout(resolve,700));}}
async function tablePage(){roomId=new URLSearchParams(location.search).get('room');if(!roomId){location.replace('/');return;}
  $('table-app').innerHTML=`<div class="row"><h1 id="table-name"></h1><span id="table-status" class="badge"></span><a href="/">返回大厅</a></div>
    <p id="room-invite" class="wrap"></p><section id="table-controls" class="panel row"></section>
    <section class="felt"><div id="seats" class="seats"></div><div id="public-play"></div></section>
    <section class="panel hand-panel"><div class="row"><h2>我的手牌</h2><span id="turn-label"></span></div><div id="my-hand" class="hand"></div>
    <div class="row"><button id="play-cards">出牌</button><button id="pass-turn" class="quiet">过牌</button><button id="return-card">还贡</button>
    <select id="hint-kind" aria-label="提示算法"><option value="mc">MC-fast 提示</option><option value="blind">快速启发式提示</option></select><button id="hint" class="quiet">算法提示</button><button id="toggle-auto" class="quiet">开启托管</button></div></section>
    <section class="panel"><h2>局面分析</h2><div id="analysis-status"></div><button id="cancel-analysis" class="quiet" hidden>取消分析</button><div id="analysis-result"></div></section>
    <div class="columns"><section class="panel"><h2>公开行动与进贡</h2><div id="public-history" class="history"></div></section>
    <section class="panel"><h2>结算与 AI 调用</h2><div id="round-results"></div><div id="decision-metrics" class="history"></div></section></div>`;
  text($('room-invite'),sessionStorage.getItem('room-invite:'+roomId)?'房间邀请码：'+sessionStorage.getItem('room-invite:'+roomId):'固定对家：P0 ↔ P2，P1 ↔ P3。真人回合 120 秒；离线 30 秒后托管。');
  $('play-cards').onclick=()=>sendCommand('play',{card_ids:[...selectedCards]});$('pass-turn').onclick=()=>sendCommand('pass');
  $('return-card').onclick=()=>sendCommand('return',{card_id:[...selectedCards][0]});
  $('toggle-auto').onclick=()=>sendCommand('auto',{enabled:!roomState.members.find(m=>m.user_id===roomState.viewer_id)?.auto});
  $('hint').onclick=async()=>{let task=null;const revision=roomState.state_revision;
    if(analysisBusy)return;analysisBusy=true;$('hint').disabled=true;try{const r=await api('/api/rooms/'+roomId+'/analyze',{kind:$('hint-kind').value});task=r.task_id;$('cancel-analysis').hidden=false;
      $('cancel-analysis').onclick=()=>api('/api/tasks/'+task+'/cancel',{});
      const result=await taskResult(task,t=>text($('analysis-status'),t.status==='queued'?`等待计算 · ${t.queued_ms}ms`:'正在分析自己的玩家视角…'));
      analysisRevision=result.state_revision;
      if(roomState.state_revision!==revision){text($('analysis-status'),'局面已变化，这是旧局面的分析。');}else text($('analysis-status'),'分析完成；仅提供建议，请自行出牌。');
      $('analysis-result').replaceChildren();for(const c of result.candidates||[]){const b=element('button',`${comboLabel(c.combo_type)} ${(c.card_ids||[]).map(cardLabel).join(' ')} · 胜率 ${c.win_rate==null?'未知':(100*c.win_rate).toFixed(1)+'%'}`,'quiet');
        b.disabled=roomState.state_revision!==revision;b.onclick=()=>{selectedCards=new Set(c.card_ids||[]);renderTable();};$('analysis-result').append(b);}
    }catch(e){text($('analysis-status'),e.message);}finally{analysisBusy=false;$('cancel-analysis').hidden=true;renderTable();}};
  await api('/api/rooms/'+roomId+'/presence',{online:true});await loadRoom();
  let heartbeat=Date.now();async function poll(){try{if(Date.now()-heartbeat>10000){await api('/api/rooms/'+roomId+'/presence',{online:true});heartbeat=Date.now();}await loadRoom();}
    catch(e){notice('连接暂时中断：'+e.message+'；正在重试。');}roomTimer=setTimeout(poll,1000);}roomTimer=setTimeout(poll,1000);
  const script=document.createElement('script');script.src='/static/service-coach.js';document.body.append(script);
}
function renderTable(){if(!roomState)return;const r=roomState,g=r.game,own=r.members.find(m=>m.user_id===r.viewer_id),isOwner=r.owner===r.viewer_id;
  if(!analysisBusy&&analysisRevision!=null&&analysisRevision!==r.state_revision){text($('analysis-status'),'局面已变化，这是旧局面的分析。');$('analysis-result').querySelectorAll('button').forEach(b=>b.disabled=true);}
  text($('table-name'),r.name);text($('table-status'),statusName(r.status)+(r.thinking?' · AI 计算中':''));
  const controls=$('table-controls');controls.replaceChildren();const button=(label,action,extra={},disabled=false)=>{const b=element('button',label,'quiet');b.disabled=commandBusy||disabled;b.onclick=()=>sendCommand(action,extra);controls.append(b);};
  if(r.status==='lobby'){button(own.ready?'取消准备':'准备','ready',{enabled:!own.ready},r.seat==null);if(isOwner){
    const pay=r.ai==='llm'?`${r.selection.profile}/${r.selection.model} · ${r.selection.funding==='site'?'站点额度':'房主个人 Key'}`:'MC / 启发式不调用付费模型';
    controls.append(element('span',pay,'muted'));const b=element('button','确认并开局');b.disabled=commandBusy||!r.members.every(m=>m.ready&&m.seat!=null);
    b.onclick=()=>{if(r.ai==='llm'&&!confirm('房间 AI 将使用 '+pay+'。确认开局？'))return;sendCommand('start',{confirm_funding:true});};controls.append(b);}}
  if(r.status==='round_over'&&isOwner)button('下一局 · 进贡与还贡','next');
  if(r.status==='paused'){controls.append(element('span',r.pause_reason==='restart'?'服务已重启；已提交局面已恢复，未完成调用不会自动重试。':'所有真人离线，牌桌暂停。'));
    if(isOwner)button('恢复牌桌','resume');}
  if(isOwner&&r.status!=='closed'){const b=element('button','结束牌桌','quiet');b.onclick=()=>{if(confirm('结束这张牌桌？已保存的局面仍保留。'))sendCommand('close');};controls.append(b);}
  const seats=$('seats');seats.replaceChildren();const viewer=r.seat??0;
  for(let offset=0;offset<4;offset++){const pid=(viewer+offset)%4,m=r.members.find(m=>m.seat===pid),s=element('div',null,'seat seat-'+offset+(g?.current_player===pid?' current':''));
    s.append(element('strong',`P${pid} · ${m?m.name:'AI '+(r.ai==='llm'&&!r.llm_seats.includes(pid)?'mc':r.ai)}`),element('span',pid===viewer?'你的座位':offset===2?'对家':'对手','muted'));
    if(m)s.append(element('span',m.ready&&r.status==='lobby'?'已准备':m.auto?'托管':m.online?'在线':'离线 · 保留座位','badge'));
    if(g)s.append(element('p',`${pid===viewer?g.hand.length:g.other_hand_sizes[String(pid)]??0} 张`));
    if(r.status==='lobby'&&!m){const b=element('button','坐这里','quiet');b.onclick=()=>sendCommand('seat',{seat:pid});s.append(b);}seats.append(s);}
  const canAct=r.status==='active'&&!r.thinking&&g?.current_player===r.seat&&!commandBusy;
  const returning=g?.pending_returns?.length>0&&r.status==='tribute';
  text($('turn-label'),returning?'请选择一张合法手牌还贡':canAct?`轮到你 · 剩余 ${Math.max(0,Math.ceil(r.turn_deadline-Date.now()/1000))} 秒`:r.thinking?'AI 正在计算，局面可正常读取':g?`等待 P${g.current_player}`:'等待开局');
  const hand=$('my-hand');hand.replaceChildren();const valid=new Set((g?.hand||[]).map(c=>c.id));selectedCards=new Set([...selectedCards].filter(id=>valid.has(id)));
  for(const c of [...(g?.hand||[])].sort((a,b)=>cardOrder(a.id,g.level)-cardOrder(b.id,g.level)||a.id-b.id)){const b=element('button',cardLabel(c.id),'card'+(selectedCards.has(c.id)?' selected':'')+(/[♦♥]/.test(cardLabel(c.id))?' red':''));
    b.dataset.cardId=c.id;b.title=c.display;b.setAttribute('aria-pressed',selectedCards.has(c.id));b.disabled=(!canAct&&!returning)||commandBusy;
    if(returning&&!g.pending_returns[0].legal_ids.includes(c.id))b.disabled=true;
    b.onclick=()=>{if(selectedCards.has(c.id))selectedCards.delete(c.id);else selectedCards.add(c.id);renderTable();};hand.append(b);}
  $('play-cards').disabled=!canAct||!selectedCards.size;$('pass-turn').disabled=!canAct||!g.table.combo||g.table.last_player===r.seat;
  $('return-card').hidden=!returning;$('return-card').disabled=!returning||selectedCards.size!==1||commandBusy;
  $('hint').disabled=!g||!g.hand.length||commandBusy||analysisBusy;$('toggle-auto').disabled=!g||commandBusy;text($('toggle-auto'),own.auto?'接回下一次决策':'开启托管');
  const last=g?.actions?.at(-1);text($('public-play'),last?`P${last.player} ${last.type==='pass'?'过牌':last.cards.map(cardLabel).join(' ')}`:g?'本墩尚未出牌':'待开局');
  $('public-history').replaceChildren();for(const t of g?.tribute||[])$('public-history').append(element('p',`第 ${t.round} 局 ${t.anti_tribute?'抗贡':t.exchanges.map(e=>`P${e.payer} → P${e.receiver} 进贡 ${e.paid} / 还贡 ${e.returned||'待选择'}`).join('；')}`));
  for(const a of [...(g?.actions||[])].reverse())$('public-history').append(element('div',`第 ${a.trick} 墩 · P${a.player} ${a.type==='pass'?'过牌':a.cards.map(cardLabel).join(' ')}`));
  $('round-results').replaceChildren();if(g){$('round-results').append(element('p',`双方级别 ${g.levels.join(' / ')} · 第 ${g.round} 局 · 当前级牌 ${g.level}`));for(const result of g.results)$('round-results').append(element('p',`名次 ${result.positions.map(p=>'P'+p).join(' → ')} · 队伍 ${result.winning_team} 升 ${result.level_change} 级`));}
  $('decision-metrics').replaceChildren();for(const m of [...r.metrics].reverse())$('decision-metrics').append(element('p',`P${m.player_id} · ${m.model||m.source||'AI'} · ${m.decision_source||m.source||''} ${m.fallback?'回退':''} · ${m.elapsed_ms??'未知'}ms · ${m.usage_known===false?'未知':m.tokens??'未知'} tokens · ${m.error_category||'费用未知'}`));
}
document.querySelector('main').inert=true;
notice('正在加载页面…');
initialize().catch(e=>notice(e.message)).finally(()=>{document.querySelector('main').inert=false;if($('notice').textContent==='正在加载页面…')notice('');});

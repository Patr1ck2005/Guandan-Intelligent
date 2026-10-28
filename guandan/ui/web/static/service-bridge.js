// Adapt existing Arena/Eval pages to authenticated, owned, asynchronous APIs.
(()=>{
  window.GUANDAN_PUBLIC_SERVICE=true;
  const nativeFetch=window.fetch.bind(window), revisions=new Map();
  const csrf=()=>document.querySelector('meta[name="csrf-token"]')?.content;
  let pendingCount=0;
  function progress(message){const show=()=>{let e=document.getElementById('service-task-notice');if(!e){e=document.createElement('div');e.id='service-task-notice';e.style.cssText='position:fixed;top:8px;right:16px;z-index:1200;background:#18382b;color:#e7dfbd;padding:8px 16px;border:1px solid #6c8d75;border-radius:6px';document.body.append(e);}e.textContent=message;e.hidden=!message;};if(document.body)show();}
  window.fetch=async(input,options={})=>{
    const url=new URL(typeof input==='string'?input:input.url,location.href);
    if(url.origin!==location.origin)return nativeFetch(input,options);
    const opts={...options,headers:new Headers(options.headers||{})};
    if((opts.method||'GET').toUpperCase()!=='GET')opts.headers.set('X-CSRFToken',csrf());
    if(url.pathname==='/api/arena/sim/step'&&opts.body){const b=JSON.parse(opts.body);b.command_id=b.command_id||crypto.randomUUID();b.state_revision=b.state_revision??revisions.get(b.sim_id);opts.body=JSON.stringify(b);}
    let response=await nativeFetch(input,opts);
    if(response.status===401){location.assign('/login');throw new Error('会话已过期');}
    if(!response.headers.get('Content-Type')?.includes('application/json'))return response;
    let data=await response.clone().json();
    if(data.sim_id&&data.state_revision!=null)revisions.set(data.sim_id,Math.max(revisions.get(data.sim_id)||0,data.state_revision));
    if(response.status!==202||!data.task_id||url.pathname.startsWith('/api/coach/'))return response;
    const tid=data.task_id;pendingCount++;
    const cancel=()=>nativeFetch('/api/tasks/'+tid+'/cancel',{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:'{}'}).catch(()=>{});
    opts.signal?.addEventListener('abort',cancel,{once:true});
    try{for(;;){if(opts.signal?.aborted){await cancel();throw new DOMException('Cancelled','AbortError');}
      const polled=await nativeFetch('/api/tasks/'+tid,{signal:opts.signal});if(polled.status===401){location.assign('/login');throw new Error('会话已过期');}
      const task=await polled.json();progress(task.status==='queued'?`等待计算 · ${task.queued_ms}ms`:'分析中 · 可切换页签或取消');
      if(task.status==='complete'){
        const r=task.result;if(r.sim_id&&r.state_revision<revisions.get(r.sim_id))throw new Error('局面已更新，旧分析已丢弃');
        return new Response(JSON.stringify(r),{status:200,headers:{'Content-Type':'application/json'}});}
      if(['failed','cancelled','interrupted'].includes(task.status))return new Response(JSON.stringify({error:'任务'+task.status+'：'+(task.error||'')}),{status:task.status==='cancelled'?409:502,headers:{'Content-Type':'application/json'}});
      await new Promise(resolve=>setTimeout(resolve,700));}}
    finally{opts.signal?.removeEventListener('abort',cancel);pendingCount--;if(!pendingCount)progress('');}
  };
  document.addEventListener('DOMContentLoaded',()=>{const nav=document.createElement('div');nav.style.cssText='padding:8px 20px;background:#152b22;color:#cfdfd5;font:14px system-ui';
    nav.innerHTML='<a href="/" style="color:#d7c383">牌桌大厅</a> · <a href="/settings" style="color:#d7c383">个人模型与额度设置</a> · 私人模拟器，与真人牌桌相互独立';document.body.prepend(nav);});
})();

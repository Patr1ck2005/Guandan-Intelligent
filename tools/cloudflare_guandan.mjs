// This helper owns only the guandan hostname and its dedicated tunnel.
import fs from 'node:fs';
import {spawnSync} from 'node:child_process';
const hostname='guandan.my1ab.fyi',name='guandan-public-chengdu',action=process.argv[2];
const receipt='data/public_service/cloudflare.json';
let input='';for await(const part of process.stdin)input+=part;
const {token}=JSON.parse(input);input='';
async function api(method,path,body){
  const r=await fetch('https://api.cloudflare.com/client/v4'+path,{method,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(30000)});
  const j=await r.json();if(!r.ok||!j.success)throw new Error('Cloudflare '+r.status+' '+(j.errors||[]).map(e=>e.code).join(','));return j.result;
}
try{
  const zones=await api('GET','/zones?name=my1ab.fyi');if(zones.length!==1)throw new Error('Zone ambiguous');
  const zone=zones[0],account=zone.account.id;
  const dns=await api('GET',`/zones/${zone.id}/dns_records?name=${hostname}`);
  const tunnels=await api('GET',`/accounts/${account}/cfd_tunnel?is_deleted=false&name=${name}`);
  let tunnel=tunnels.find(t=>t.name===name);
  const previous=fs.existsSync(receipt)?JSON.parse(fs.readFileSync(receipt)):null;
  if(tunnel&&previous?.tunnel_id!==tunnel.id)throw new Error('Existing tunnel is not owned by this receipt; inspect before adoption');
  if(dns.length&&(!tunnel||dns.length!==1||dns[0].type!=='CNAME'||dns[0].content!==tunnel.id+'.cfargotunnel.com'))throw new Error('Hostname already occupied; nothing overwritten');
  if(action!=='inspect'){
    if(!tunnel){
      tunnel=await api('POST',`/accounts/${account}/cfd_tunnel`,{name,config_src:'cloudflare'});
      // Store identity immediately so an uncertain later outcome is reconcilable.
      fs.mkdirSync('data/public_service',{recursive:true});fs.writeFileSync(receipt,JSON.stringify({hostname,tunnel_id:tunnel.id,zone_id:zone.id,account_id:account},null,2));
    }
    if(action==='prepare'){
      await api('PUT',`/accounts/${account}/cfd_tunnel/${tunnel.id}/configurations`,{config:{ingress:[{hostname,service:'http://127.0.0.1:8766'},{service:'http_status:404'}]}});
      const connector=await api('GET',`/accounts/${account}/cfd_tunnel/${tunnel.id}/token`);
      const r=spawnSync('ssh',['-i',String.raw`C:\Users\35311\.ssh\aliyun_chengdu_ed25519`,'-o',String.raw`UserKnownHostsFile=C:\Users\35311\.ssh\known_hosts_aliyun_chengdu`,'-o','BatchMode=yes','root@8.137.49.1','umask 077; cat > /etc/guandan/tunnel.token; chown root:guandan /etc/guandan/tunnel.token; chmod 640 /etc/guandan/tunnel.token'],{input:connector+'\n',windowsHide:true,timeout:30000});
      if(r.status!==0)throw new Error('Connector credential upload failed');
    }
    if(action==='publish'&&!dns.length)await api('POST',`/zones/${zone.id}/dns_records`,{type:'CNAME',name:hostname,content:tunnel.id+'.cfargotunnel.com',proxied:true,ttl:1,comment:'Guandan dedicated invitation service'});
  }
  console.log(JSON.stringify({hostname,occupied:dns.length>0,tunnel_id:tunnel?.id||null,action}));
}catch(e){console.error(e.message.replaceAll(token,'[redacted]'));process.exitCode=1;}

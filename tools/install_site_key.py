"""Install the explicitly selected site credential through a private SSH pipe."""
import os
import re
import shlex
import subprocess

key=os.environ.get('BAI_API_KEY','')
if not re.fullmatch(r'[A-Za-z0-9_.:/+=-]{8,4096}',key):raise SystemExit('BAI_API_KEY missing or invalid')
script="""import os,sys
from pathlib import Path
p=Path('/etc/guandan/service.env')
lines=[s for s in p.read_text().splitlines() if not s.startswith('BAI_API_KEY=')]
key=sys.stdin.read().strip()
assert key and '\\n' not in key
q=p.with_suffix('.pending')
q.write_text('\\n'.join(lines+['BAI_API_KEY='+key])+'\\n')
q.chmod(0o600)
os.replace(q,p)
"""
args=['ssh','-i',r'C:\Users\35311\.ssh\aliyun_chengdu_ed25519','-o',r'UserKnownHostsFile=C:\Users\35311\.ssh\known_hosts_aliyun_chengdu','-o','BatchMode=yes','root@8.137.49.1','python3 -c '+shlex.quote(script)]
result=subprocess.run(args,input=key.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,
                      creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
if result.returncode:raise SystemExit('Site key pipe failed; no secret output emitted')
print('Site environment updated privately; restart needed to adopt it.')

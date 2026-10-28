"""Package exactly one clean Git revision; ignored credentials never enter archive."""
import io
import hashlib
import json
import subprocess
import tarfile
import re
from pathlib import Path

root=Path(__file__).resolve().parents[1]
def git(*args):return subprocess.check_output(['git',*args],cwd=root)
if git('status','--porcelain').strip():raise SystemExit('Commit all intended sources first; dirty release refused')
revision=git('rev-parse','HEAD').decode().strip()
# git archive honors core.autocrlf on Windows; Linux shell sources require LF.
archive=git('-c','core.autocrlf=false','archive','--format=tar',revision)
out=root/'data/public_service/releases';out.mkdir(parents=True,exist_ok=True)
target=out/(revision[:12]+'.tar.gz')
with tarfile.open(fileobj=io.BytesIO(archive)) as original,tarfile.open(target,'w:gz') as output:
    for item in original:
        # Research artifacts stay in Git, but do not belong in the server release.
        if item.name=='data' or item.name.startswith('data/'):
            continue
        if item.isfile():
            if item.name=='.env' or item.name.startswith(('instance/','data/')):raise SystemExit('Private data in tracked source')
            output.addfile(item,original.extractfile(item))
        else:output.addfile(item)
    rules=re.search(r'CURRENT_RULES_VERSION = "([^"]+)"',git('show',revision+':guandan/eval/store.py').decode()).group(1)
    schema=int(re.search(r'SCHEMA_VERSION = (\d+)',git('show',revision+':guandan/service/migrations.py').decode())[1])
    api='1.0.0' if b'install_v1(app)' in git('show',revision+':guandan/service/web.py') else 'legacy'
    manifest=dict(commit=revision,rules_version=rules,schema=schema,snapshot_version=1,api_version=api,
                  dependency_lock_sha256=hashlib.sha256(git('show',revision+':deploy/requirements.lock')).hexdigest())
    payload=json.dumps(manifest,indent=2).encode();item=tarfile.TarInfo('RELEASE.json');item.size=len(payload);output.addfile(item,io.BytesIO(payload))
print(json.dumps(dict(path=str(target),sha256=hashlib.sha256(target.read_bytes()).hexdigest(),**manifest)))

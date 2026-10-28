"""Package exactly one clean Git revision; ignored credentials never enter archive."""
import io
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path

root=Path(__file__).resolve().parents[1]
def git(*args):return subprocess.check_output(['git',*args],cwd=root)
if git('status','--porcelain').strip():raise SystemExit('Commit all intended sources first; dirty release refused')
revision=git('rev-parse','HEAD').decode().strip()
archive=git('archive','--format=tar',revision)
out=root/'data/public_service/releases';out.mkdir(parents=True,exist_ok=True)
target=out/(revision[:12]+'.tar.gz')
with tarfile.open(fileobj=io.BytesIO(archive)) as original,tarfile.open(target,'w:gz') as output:
    for item in original:
        if item.isfile():
            if item.name=='.env' or item.name.startswith(('instance/','data/')):raise SystemExit('Private data in tracked source')
            output.addfile(item,original.extractfile(item))
        else:output.addfile(item)
    manifest=dict(commit=revision,schema=1,dependency_lock_sha256=hashlib.sha256((root/'deploy/requirements.lock').read_bytes()).hexdigest())
    payload=json.dumps(manifest,indent=2).encode();item=tarfile.TarInfo('RELEASE.json');item.size=len(payload);output.addfile(item,io.BytesIO(payload))
print(json.dumps(dict(path=str(target),sha256=hashlib.sha256(target.read_bytes()).hexdigest(),**manifest)))

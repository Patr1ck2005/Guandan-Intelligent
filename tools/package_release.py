"""Package a clean Git revision with an optional bundle built from that revision."""
import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def add_bytes(archive, name, content):
    member = tarfile.TarInfo(name)
    member.mode = 0o644
    member.size = len(content)
    archive.addfile(member, io.BytesIO(content))


def build_frontend(source, stage):
    npm = shutil.which('npm.cmd') or shutil.which('npm')
    if not npm:
        raise SystemExit('Node and npm are required to build the product release.')
    for entry in source.getmembers():
        if entry.isfile() and entry.name.startswith(('frontend/', 'contracts/')):
            target = stage / entry.name
            if not target.resolve().is_relative_to(stage.resolve()):
                raise SystemExit('Unsafe path in Git archive')
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(entry) as src, target.open('wb') as dst:
                shutil.copyfileobj(src, dst)
    subprocess.run([npm, 'ci', '--no-audit', '--no-fund'], cwd=stage/'frontend', check=True)
    subprocess.run([npm, 'run', 'build'], cwd=stage/'frontend', check=True)
    dist = stage/'frontend/dist'
    if not (dist/'index.html').is_file():
        raise SystemExit('Frontend build did not produce index.html')
    return {p.relative_to(stage).as_posix(): p.read_bytes() for p in sorted(dist.rglob('*')) if p.is_file()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--product', action='store_true', help='Build the locked product frontend into the release.')
    args = parser.parse_args()
    if git('status', '--porcelain').strip():
        raise SystemExit('Commit all intended sources first; dirty release refused')
    revision = git('rev-parse', 'HEAD').decode().strip()
    archive = git('-c', 'core.autocrlf=false', 'archive', '--format=tar', revision)
    rules = re.search(r'CURRENT_RULES_VERSION = "([^"]+)"', git('show', revision+':guandan/eval/store.py').decode())[1]
    schema = int(re.search(r'SCHEMA_VERSION = (\d+)', git('show', revision+':guandan/service/migrations.py').decode())[1])
    api = json.loads(git('show', revision+':contracts/openapi.json'))['info']['version']
    manifest = dict(commit=revision,rules_version=rules,schema=schema,snapshot_version=1,api_version=api,
                    dependency_lock_sha256=digest(git('show', revision+':deploy/requirements.lock')))
    out = ROOT/'data/public_service/releases'
    out.mkdir(parents=True,exist_ok=True)
    target = out/(revision[:12]+('-product' if args.product else '')+'.tar.gz')
    with tempfile.TemporaryDirectory(prefix='guandan-package-') as temporary, \
            tarfile.open(fileobj=io.BytesIO(archive), mode='r:') as source:
        stage = Path(temporary)
        assets = build_frontend(source, stage) if args.product else {}
        if assets:
            manifest['frontend_lock_sha256'] = digest(git('show', revision+':frontend/package-lock.json'))
            manifest['frontend_assets'] = {path:digest(content) for path,content in assets.items()}
        pending = out/(target.name+'.tmp')
        try:
            with tarfile.open(pending, 'w:gz') as output:
                for entry in source.getmembers():
                    if entry.name in ('data','node_modules','frontend') or entry.name.startswith(('data/','node_modules/','frontend/')):
                        continue
                    if entry.name=='.env' or entry.name.startswith('instance/'):
                        raise SystemExit('Private data in tracked source')
                    output.addfile(entry, source.extractfile(entry) if entry.isfile() else None)
                for path, content in assets.items():
                    add_bytes(output, path, content)
                add_bytes(output, 'RELEASE.json', json.dumps(manifest,indent=2).encode())
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)
    print(json.dumps(dict(path=str(target),sha256=digest(target.read_bytes()),**manifest)))


if __name__=='__main__':
    main()

"""Use Project Hub's supervisor for an isolated product preview on port 8766."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('start','open','stop','restart','status'))
    parser.add_argument('--hub',type=Path,default=ROOT.parent/'project-hub')
    parser.add_argument('--data',type=Path,default=Path('instance/product-review'))
    parser.add_argument('--legacy',action='store_true',help='Serve the legacy UI on the same schema for rollback checks.')
    args = parser.parse_args()
    if not (args.hub/'web_services.py').is_file():
        raise SystemExit('Set --hub to the existing Project Hub checkout.')
    sys.path.insert(0,str(args.hub.resolve()))
    from web_services import WebServices, write_json
    from tools.prepare_frontend_dev import prepare
    import webbrowser

    data = (ROOT/args.data).resolve()
    if data.parent != ROOT/'instance' or not data.name.startswith('product-'):
        raise SystemExit('Choose a separate instance/product-* data directory.')
    registry = ROOT/'instance/product-preview-registry.json'
    entry = ROOT/'instance/product-preview-entry.json'
    project = dict(id='guandan-product-preview', path=str(ROOT),
                   web=dict(mode='managed',config=entry.relative_to(ROOT).as_posix(),label='掼蛋新版预览'))
    services = WebServices(registry,ROOT/'instance/product-preview-hub',
                           opener=lambda url: webbrowser.open(url))
    if args.action in ('start','open','restart'):
        if not (ROOT/'frontend/dist/index.html').is_file() and not args.legacy:
            raise SystemExit('Run npm --prefix frontend run build first.')
        if not data.exists():
            prepare(data)
        if not (data/'private/development-accounts.json').is_file():
            raise SystemExit('Preview data must come from prepare_frontend_dev.py.')
        launch = json.loads((ROOT/'PROJECT_WEB.json').read_text(encoding='utf-8'))
        launch['required_paths'] = ['guandan/service/web.py']
        launch['prepare'] = []
        launch['processes'][0]['argv'][0] = '{python}'
        env = launch['processes'][0]['env']
        env.update(GUANDAN_SERVICE_DIR=str(data), GUANDAN_EVAL_DB=str(data/'history.sqlite'),
                   GUANDAN_SCENARIO_BANK=str(data/'scenarios.json'), GUANDAN_LLM_CACHE=str(data/'cache.json'),
                   GUANDAN_LOG_DIR=str(data/'logs'), GUANDAN_WEB_UI='legacy' if args.legacy else 'product',
                   GUANDAN_HTTPS='0', GUANDAN_FRONTEND_DEV_BAI_KEY='', GUANDAN_FRONTEND_DEV_DEEPSEEK_KEY='')
        launch['checks'] = [dict(url='http://127.0.0.1:8766/login',
                                contains='掼蛋' if args.legacy else '/product-assets/')]
        write_json(registry,dict(projects=[project]))
        write_json(entry,launch)
    elif not entry.exists():
        print(json.dumps(dict(state='stopped',url='http://127.0.0.1:8766/')))
        return
    action = 'start' if args.action=='open' else args.action
    value = services.status(project) if action=='status' else services.action(project,action)
    deadline = time.monotonic()+90
    while value['state'] in ('starting','stopping') and time.monotonic()<deadline:
        time.sleep(.25)
        value=services.status(project)
    if args.action=='open' and value['state']=='running':
        value=services.action(project,'open')
    print(json.dumps(value,ensure_ascii=False))
    if value['state'] in ('error','conflict','external','unknown','starting','stopping'):
        raise SystemExit(1)


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()

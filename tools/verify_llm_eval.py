"""One paid Eval Lab job with an isolated database (does not touch history)."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--paid", action="store_true", required=True)
parser.add_argument("--output", required=True)
args = parser.parse_args()
tmp = Path(tempfile.mkdtemp(prefix="guandan-llm-eval-"))
os.environ['GUANDAN_EVAL_DB'] = str(tmp / 'eval.sqlite')
os.environ['GUANDAN_SCENARIO_BANK'] = str(tmp / 'scenarios.json')
os.environ['GUANDAN_LOG_DIR'] = str(tmp / 'logs')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guandan.ui.web.app import app
from guandan.eval.store import get_run

c = app.test_client()
profile = {'id':'llm', 'label':'B.AI runtime acceptance', 'provider':'bai', 'use_cache':False}
response = c.post('/api/eval/benchmark', json={'models':[profile], 'max_scenarios':1})
assert response.status_code == 200
jid = response.json['job_id']
deadline = time.monotonic() + 90
while True:
    status = c.get('/api/eval/jobs/'+jid).json
    if status['status'] not in ('running','stalled') or time.monotonic() >= deadline:
        break
    time.sleep(.5)
record = get_run(status.get('run_id')) if status.get('run_id') else None
result = {'status':status, 'persisted':record, 'isolated_database':str(tmp/'eval.sqlite')}
path = Path(args.output); path.parent.mkdir(parents=True,exist_ok=True)
path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'status':status['status'],'summary':(status.get('result') or {}).get('summary'), 'persisted':bool(record)}))
assert status['status'] == 'done' and record is not None
assert status['result']['summary'][0]['llm_counts']['llm'] == 1

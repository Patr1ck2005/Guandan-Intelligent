"""Copy research history and resolve historical rules before leaving the Git checkout."""
import collections
import json
from pathlib import Path
import sqlite3
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from guandan.eval.store import rules_era,CURRENT_RULES_VERSION
from guandan.ai.llm.config import public_config
out=ROOT/'data/public_service/import';out.mkdir(parents=True,exist_ok=True)
target=out/'history.sqlite'
if (out/'receipt.json').exists():raise SystemExit('A verified export already exists; use that copy')
with sqlite3.connect('file:'+str(ROOT/'data/eval_history.db')+'?mode=ro',uri=True) as source,sqlite3.connect(target) as dest:
    source.backup(dest);dest.row_factory=sqlite3.Row;counts=collections.Counter()
    for row in dest.execute('SELECT id,git_commit,params_json FROM runs').fetchall():
        params=json.loads(row['params_json']);era=rules_era(row['git_commit'],params.get('rules_version'));counts[era]+=1
        if not params.get('rules_version'):
            params['rules_version']=CURRENT_RULES_VERSION if era=='current' else era
            params['rules_classification_source']='recorded Git ancestry resolved at local export'
            dest.execute('UPDATE runs SET params_json=? WHERE id=?',(json.dumps(params,ensure_ascii=False),row['id']))
    dest.commit()
config=public_config(json.loads((ROOT/'config.json').read_text(encoding='utf-8')))
(out/'defaults.json').write_text(json.dumps(config,ensure_ascii=False),encoding='utf-8')
(out/'receipt.json').write_text(json.dumps(dict(rules_counts=counts,original_unchanged=True),indent=2))
print(json.dumps(dict(rules_counts=counts,rows=sum(counts.values()))))

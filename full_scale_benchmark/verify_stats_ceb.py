"""Verify local STATS-CEB inputs against the saved official Git tree."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
tree = json.loads((HERE/'stats_ceb_upstream_tree.json').read_text())
entries = {entry['path']: entry for entry in tree['tree']}
paths = sorted(p for p in entries if p.startswith('datasets/stats_simplified/'))
paths.append('workloads/stats_CEB/stats_CEB.sql')
verified = []
for remote in paths:
    local = (ROOT/'real_ce_benchmark/data'/Path(remote).name if remote.startswith('datasets/')
             else ROOT/'real_ce_benchmark/stats_CEB.sql')
    data = local.read_bytes()
    blob = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
    if blob != entries[remote]['sha']:
        raise ValueError(f'Official Git blob differs: {local}')
    verified.append(dict(path=str(local.relative_to(ROOT)), upstream_path=remote,
                         git_blob_sha1=blob, sha256=hashlib.sha256(data).hexdigest()))
workload = (ROOT/'real_ce_benchmark/stats_CEB.sql').read_text().splitlines()
saved = json.loads((ROOT/'real_ce_benchmark/results.json').read_text())['rows']
if len(workload) != 146 or len(saved) != 146:
    raise ValueError('Expected all 146 official queries')
for index, (line, row) in enumerate(zip(workload, saved)):
    truth, sql = line.split('||', 1)
    if sql.strip() != row['sql'].strip() or int(truth) != row['truth']:
        raise ValueError(f'Query or true count differs at index {index}')
report = dict(upstream_tree=tree['sha'], files=verified, queries_verified=146,
              notes='All eight CSVs, schema and original workload match official Git blobs '
                    'byte for byte. Saved SQL and truth labels match all 146 original workload lines.')
(HERE/'stats_ceb_verification.json').write_text(json.dumps(report, indent=2) + '\n')
print('Verified eight tables, schema, all 146 queries and their truth labels.')

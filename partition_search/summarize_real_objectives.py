import json
from pathlib import Path
import sys
sys.path=[p for p in sys.path if p!=str(Path(__file__).resolve().parent)]
import select
import numpy as np

root=Path(__file__).resolve().parent/'real_objectives'
lines=[];summary=[]
for dataset in ('stats','imdb_1pct','tpch_0.1'):
    data=json.loads((root/(dataset+'.json')).read_text())
    lines.append(f"{dataset}: {data['query_count']} queries; {sum(data['table_rows'].values())} source rows; load {data['load_seconds']:.3f}s")
    lines.append('K | method | sampled median/p95 | full median/p95 | partition sec | sample+assign sec | sampled payload MiB | selected')
    for k in (32,64):
        for method in ('frequency','spectral','entropy','agm','hybrid'):
            configs=[c for c in data['configs'] if c['K']==k and c['method']==method]
            samples=[c for c in configs if c['budget'] is not None]
            full=next(c for c in configs if c['budget'] is None)
            q=[r['qerror'] for c in samples for r in c['rows']]
            f=[r['qerror'] for r in full['rows']]
            timing=np.median([c['sample_seconds']+c['assignment_seconds'] for c in samples])
            s=dict(dataset=dataset,K=k,method=method,median=float(np.median(q)),p95=float(np.quantile(q,.95)),
                   full_median=float(np.median(f)),full_p95=float(np.quantile(f,.95)),partition_seconds=full['partition_seconds'],
                   sample_assignment_seconds=float(timing),payload_bytes=samples[0]['payload_bytes'],selected=full['selected'],
                   sample_seed_metrics=[dict(seed=c['seed'],median=float(np.median([r['qerror'] for r in c['rows']])),p95=float(np.quantile([r['qerror'] for r in c['rows']],.95))) for c in samples],
                   false_zeros=sum(r['truth']>0 and r['estimate']==0 for c in samples for r in c['rows']))
            summary.append(s)
            lines.append(f"{k} | {method} | {s['median']:.4f}/{s['p95']:.4f} | {s['full_median']:.4f}/{s['full_p95']:.4f} | {s['partition_seconds']:.3f} | {timing:.4f} | {s['payload_bytes']/2**20:.3f} | {s['selected']}")
    lines.append('')
(root/'summary.json').write_text(json.dumps(summary,indent=2))
(root/'report.txt').write_text('\n'.join(lines))
print('\n'.join(lines))

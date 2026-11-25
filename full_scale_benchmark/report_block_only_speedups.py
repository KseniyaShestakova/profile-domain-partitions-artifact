"""Descriptive paired E2E ratios for the block-only comparison's saved runs."""
import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path
import numpy as np
from write_paper_results import DATASETS, NAMES, executions


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True)
    args=parser.parse_args();root=Path(args.input).resolve()
    sources=json.loads((root/'table_sources.json').read_text())
    lines=['# Paired E2E speed-ups: baseline / block-only C++','',
           'Each query uses the median of its recorded successful execution repetitions. Pair only queries for which all configured repetitions succeeded in both runs; verify SQL and truth. Geometric mean, median and P95 summarize per-query baseline/ours ratios, not ratios of aggregate times. Values above one favor ours.',
           'These are descriptive cross-run ratios: ours was rerun with block-only sampling; baseline times are historical. † marks older adapted implementations. Repetition counts, timeouts and timing environments can differ. Small differences do not establish a repeatable advantage. Missing/failed queries are excluded, not assigned zero time. PRICE accuracy-only and unavailable methods have no ratios.', '']
    result=[]
    for ds,title,total in DATASETS:
        selected=[s for s in sources if s['dataset']==ds]
        ref=next(s for s in selected if s['method']=='ours')
        ours=json.loads(Path(ref['source']).read_text())
        assert hashlib.sha256(Path(ref['source']).read_bytes()).hexdigest()==ref['sha256']
        ot=executions(ours);orows={r['index']:r for r in ours['rows']}
        lines+=['## '+title.replace('\\%','%'),'',
                '| Baseline | Matched queries | G-mean | Median | P95 |',
                '|---|---:|---:|---:|---:|']
        for s in selected:
            method=s['method']
            if method=='ours' or s['track'] in ('unavailable','accuracy_only_cached_pg'):continue
            path=Path(s['source']);assert hashlib.sha256(path.read_bytes()).hexdigest()==s['sha256']
            d=json.loads(path.read_text());bt=executions(d);brows={r['index']:r for r in d['rows']}
            ids=sorted(ot.keys() & bt.keys())
            if not ids:continue
            for i in ids:
                assert (orows[i]['sql'],orows[i]['truth'])==(brows[i]['sql'],brows[i]['truth']),(ds,method,i)
            ratios=[bt[i]/ot[i] for i in ids]
            assert all(math.isfinite(v) and v>0 for v in ratios)
            values=[math.exp(statistics.mean(map(math.log,ratios))),float(np.median(ratios)),float(np.quantile(ratios,.95))]
            name=NAMES[method]
            if s['track']=='older_adapted_fallback':name=('DeepDB' if method=='deepdb' else name)+'†'
            lines+=['| '+' | '.join([name,f'{len(ids)}/{total}',*[f'{v:.3f}' for v in values]])+' |']
            result.append(dict(dataset=ds,method=method,track=s['track'],matched=len(ids),total=total,
                               geometric_mean=values[0],median=values[1],p95=values[2],
                               baseline_source=s,ours_source=ref,
                               baseline_execution_repeats=d['configuration']['execution_repeats'],
                               ours_execution_repeats=ours['configuration']['execution_repeats'],
                               pairs=[dict(index=i,ours_seconds=ot[i],baseline_seconds=bt[i],speedup=bt[i]/ot[i]) for i in ids]))
        lines+=['']
    (root/'e2e_speedups.md').write_text('\n'.join(lines)+'\n')
    (root/'e2e_speedups.json').write_text(json.dumps(result,indent=2)+'\n')
    print('\n'.join(lines))


if __name__=='__main__':main()

"""Use fresh block-only C++ runs and the manuscript's explicit baseline sources."""
import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path
from write_paper_results import DATASETS, METHODS, NAMES, executions
from report_sampling_ablation import partition_hash

ROOT=Path(__file__).resolve().parents[1]
RESULTS=ROOT/'full_scale_benchmark/results'


def fmt(value):
    if value is None:return '—'
    return f'{value:,.3f}'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True)
    args=parser.parse_args();root=Path(args.input).resolve()
    selected=json.loads((RESULTS/'paper_table_sources.json').read_text())['records']
    sources={(r['dataset'],r['method']):r for r in selected}
    lines=['# Block-only C++ versus baselines','',
           'Ours: degree-preserving spectral, K64, 8192 rows/table, block-only square-root stratified sampling, seed 17. No training predicates enter sampling.',
           'Fresh serial runs for ours; baselines reuse the explicitly selected manuscript evidence. † denotes an earlier adapted implementation; its errors/timings cover its supported subset. CE/E2E coverage is shown separately. Historical timing cohorts and repetition counts differ, so small latency differences are not established speedups.',
           'CE is median estimation latency; E2E is mean successful-query planning + execution through the shared optimizer and DuckDB. New ours runs use three CE calls and one E2E repetition with a 60-second execution timeout. State is serialized bytes, not resident RAM or an equal-budget comparison.',
           'Ours preprocessing includes one full adapter build (no extra warmed build). Baseline preprocessing boundaries remain as recorded: BayesCard * excludes unknown published planner-metadata construction cost; some original model-build timings overlapped other setup. PRICE original rows are accuracy-only with cached PostgreSQL inputs. Unknown values are not zero.', '']
    output=[]
    for ds,title,total in DATASETS:
        ours_path=root/ds/'ours/result.json';ours=json.loads(ours_path.read_text())
        assert ours['status'] in ('complete','partial_execution_failures'),(ds,ours['status'])
        assert ours['summary']['succeeded']==total
        previous_path=RESULTS/'sampling_ablation_20261106/degree_preserved/17/block'/ds/'ours/result.json'
        previous=json.loads(previous_path.read_text())
        assert ours['workload_sha256']==previous['workload_sha256']
        assert partition_hash(ours_path.parent/'synopsis.bin')==partition_hash(previous_path.parent/'synopsis.bin')
        assert all(math.isclose(a['estimate'],b['estimate'],rel_tol=1e-12,abs_tol=1e-9) for a,b in zip(ours['rows'],previous['rows']))
        lines+=['## '+title.replace('\\%','%'),'',
                '| Method | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |',
                '|---|---:|---:|---:|---:|---:|---:|---:|']
        for method in METHODS:
            source=sources.get((ds,method))
            if method=='deepdb_interpreted' and source is None:continue
            label=NAMES[method];vals=[None]*6;coverage='—/—';track='unavailable'
            path=None;digest=None
            if method=='ours':
                path=ours_path;d=ours;label='Ours (block-only)';track='fresh_block_only'
            elif source:
                path=ROOT/source['source'];digest=hashlib.sha256(path.read_bytes()).hexdigest()
                assert digest==source['sha256'],path
                track=source['track'];d=json.loads(path.read_text())
            if path:
                digest=digest or hashlib.sha256(path.read_bytes()).hexdigest()
                if track=='accuracy_only_cached_pg':
                    p=d['datasets']['imdb' if ds=='imdb_full' else ds]
                    q=p['qerror_quantiles_common_clamp_one']
                    vals=[None,None,None,q['0.5'],q['0.95'],None];coverage=str(p['queries'])+'/—'
                else:
                    assert [(r['index'],r['sql'],r['truth']) for r in d['rows']]==[(r['index'],r['sql'],r['truth']) for r in ours['rows']],(ds,method,'workload mismatch')
                    m=d['metrics'];s=d['summary'];e=executions(d)
                    prep=m.get('adapter_build_wall_seconds') if method=='ours' else m.get('preprocessing_seconds')
                    if method=='duckdb':prep=None
                    state=m.get('serialized_state_bytes')
                    vals=[s['median_estimation_ms'],prep,state/2**20 if state is not None else None,
                          s['median_qerror'],s['p95_qerror'],statistics.mean(e.values())*1000 if e else None]
                    coverage=f"{s['succeeded']}/{len(e)}"
                    if track=='older_adapted_fallback':label=('DeepDB' if method=='deepdb' else label)+'†'
            cells=list(map(fmt,vals))
            if method=='bayescard' and track=='validated' and vals[1] is not None:cells[1]+='*'
            lines+=['| '+' | '.join([label,*cells,coverage])+' |']
            output.append(dict(dataset=ds,method=method,track=track,source=str(path) if path else None,
                               sha256=digest,metrics=vals,coverage=coverage))
        lines+=['',f'Coverage denominator: {total} queries. Means over different successful subsets are not directly comparable.','']
    (root/'report.md').write_text('\n'.join(lines)+'\n')
    (root/'table_sources.json').write_text(json.dumps(output,indent=2)+'\n')
    print('Validated fresh block-only estimates against sampling ablation, partitions, baseline source hashes and workloads.')


if __name__=='__main__':main()

"""Full-query-set five metrics, budget flags, and matched E2E ratios."""
import argparse,hashlib,json,math,statistics,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from write_paper_results import executions,NAMES
from report_sampling_ablation import distribution
import numpy as np
from repro_paths import location, artifact_path, configure
configure()
ROOT=Path(__file__).resolve().parents[2]
DATASETS=[('stats','STATS-CEB',146),('imdb_1pct','IMDb 1%',70),('financial','Financial',106),('tpch_0.01','TPC-H SF 0.01',53),('tpch_0.1','TPC-H SF 0.1',53),('tpcds','TPC-DS SF 1',120)]
LABELS=dict(NAMES,block='Ours: block-only',conditional_budget='Ours: capped conditional',conditional_unlimited='Ours: uncapped conditional')
LABELS['deepdb']='DeepDB'


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,required=True);a=p.parse_args();root=a.input.resolve()
    prior=json.loads((location('block_reference')/'table_sources.json').read_text())
    results={};lines=['# Conditional counts across datasets: complete query sets','',
        'All queries in each existing workload are included; there is no training/held-out restriction. Ours always uses C++ Eigen, degree-preserving spectral K64, seed17 and the same 8192-row/table block-only fallback samples. Shared partitions and fallback samples are independently verified unchanged.',
        'Capped conditional counts use the preceding block-only synopsis size as a hard byte ceiling. A deterministic data-only allocation orders table summaries by bytes per represented row. It retains a complete joint summary if it fits, otherwise a small exact marginal-only summary for attributes with at most 256 distinct values if that fits. Cross-attribute conjunctions never multiply marginal selectivities; they fall back to samples when joint counts are absent. No query predicates, labels, or errors enter allocation. The retained schema projection remains the existing benchmark projection.',
        'Uncapped conditional counts retain all joint summaries supported by the current backend. The backend currently supports integral retained attributes and a single join-key role per table. Other tables/predicates/scopes use the same sample. Removing the byte cap does not remove these schema limitations.',
        'Memory means actual serialized inference-state bytes (MiB=2^20 bytes), including fallback samples, maps, count tables and indexes; it is not peak process RSS. Both conditional variants use the same packed format, bit-packed validity masks, and only the key assignments needed by fallback samples. Full distinct-key block sizes remain unchanged. Baselines keep the previously validated or explicitly adapted configurations as requested, and over-budget models are marked rather than retuned.',
        'CE is median per-query inference latency including serialization, parsing, plan preparation and evaluation. Prep is full adapter construction after shared data loading for ours, and the previously documented build scope for baselines. E2E includes common external optimizer planning plus DuckDB execution; it is averaged over queries with all scheduled repetitions successful. Coverage is shown against the full workload. Speed-ups pair identical successful queries and summarize baseline / conditional time, not ratios of aggregate means.',
        'Capped versus block-only timings are freshly interleaved, three repetitions each. Uncapped runs are subsequent fresh three-repetition measurements. Baseline timings are historical; small cross-cohort differences are descriptive. Original/adapted baseline preprocessing boundaries are not identical, and BayesCard may omit published planner-metadata construction. † marks earlier adaptations retained to fill original-pipeline gaps. — means unavailable/unmeasured, not zero.', '']
    sources=[]
    def fmt(x):return '—' if x is None else (f'{x:,.3f}' if abs(x)<100000 else f'{x:.3g}')
    for ds,title,n in DATASETS:
        records={};metas={};budget=None
        for mode,folder in [('block','evaluation'),('conditional_budget','evaluation'),('conditional_unlimited','uncapped_evaluation')]:
            path=root/folder/ds/mode/'result.json';d=json.loads(path.read_text());assert len(d['rows'])==n and d['stage']=='finished',path
            records[mode]=d;metas[mode]=dict(dataset=ds,method=mode,source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),track='fresh')
            budget=d.get('comparison_budget_bytes',d.get('memory_cap_bytes'))
        reference={r['index']:r for r in records['block']['rows']}
        for meta in prior:
            if meta['dataset']!=ds or meta['method']=='ours':continue
            method=meta['method'];metas[method]=meta
            if meta['source']:
                path=artifact_path(meta['source']);assert hashlib.sha256(path.read_bytes()).hexdigest()==meta['sha256'];records[method]=json.loads(path.read_text())
        measured=[];coverage=[]
        for method,meta in metas.items():
            row=dict(method=method,track=meta['track'],ce_ms=None,preprocessing_seconds=None,state_bytes=None,state_mib=None,q50=None,q95=None,e2e_ms=None,ce_coverage=None,e2e_coverage=None,budget_status='Unknown')
            if method in records:
                d=records[method];special=meta['track']=='accuracy_only_cached_pg'
                observations=d['datasets']['stats' if ds=='stats' else 'imdb']['rows'] if special else d['rows']
                good=[r for r in observations if r.get('estimate') is not None]
                for r in good:
                    assert r['truth']==reference[r['index']]['truth'],(ds,method,r['index'],'truth')
                    if special:assert r['sql_equivalence_verified']
                    else:assert r['sql']==reference[r['index']]['sql'],(ds,method,r['index'],'SQL')
                dist=distribution(good) if good else None
                row.update(ce_coverage=len(good),accuracy=dist)
                if dist:row.update(q50=dist['p50'],q95=dist['p95'])
                if not special:
                    m=d['metrics'];times=executions(d)
                    prep=m.get('adapter_build_wall_seconds') if method in ('block','conditional_budget','conditional_unlimited') else meta['metrics'][1]
                    size=m.get('serialized_state_bytes')
                    row.update(ce_ms=statistics.median(r['estimation_seconds'] for r in good)*1000 if good else None,
                               preprocessing_seconds=prep,state_bytes=size,state_mib=size/2**20 if size is not None else None,
                               e2e_ms=statistics.mean(times.values())*1000 if times else None,e2e_coverage=len(times),
                               native_preprocessing_seconds=m.get('preprocessing_seconds'),runtime_encoded_cache_bytes=m.get('runtime_encoded_cache_bytes'),budget_status='Unknown' if size is None else ('Within' if size<=budget else 'OVER'))
                    if method in ('block','conditional_budget'):assert size<=budget
                    if method.startswith('conditional'):
                        c=[r['conditional_coverage'] for r in good]
                        coverage.append(dict(method=method,queries_any=sum(x['summary_atoms']>0 for x in c),queries_all=sum(x['summary_atoms']==x['total_atoms'] for x in c),summary_atoms=sum(x['summary_atoms'] for x in c),total_atoms=sum(x['total_atoms'] for x in c),tables=m['conditional_summary_metadata']))
            measured.append(row);sources.append(meta)
        lines += [f'## {title}: all {n} queries; cap {budget/2**20:.3f} MiB','',
            '| Method | CE ms | Prep s | State MiB | Cap | q50 | q95 | Mean E2E ms | CE / E2E queries |',
            '|---|---:|---:|---:|---|---:|---:|---:|---:|']
        for row in measured:
            method=row['method'];name=LABELS[method]+(' †' if row['track']=='older_adapted_fallback' else '')
            cov=lambda v:'—' if v is None else str(v)
            lines.append('| '+' | '.join([name,fmt(row['ce_ms']),fmt(row['preprocessing_seconds']),fmt(row['state_mib']),row['budget_status'],fmt(row['q50']),fmt(row['q95']),fmt(row['e2e_ms']),cov(row['ce_coverage'])+' / '+cov(row['e2e_coverage'])])+' |')
        speedsets={}
        for target in ('conditional_budget','conditional_unlimited'):
            tt=executions(records[target]);speeds=[]
            lines += ['',f'### E2E speed-ups over {LABELS[target]}','','| Comparator | Matched / full | Geometric mean | Median | P95 |','|---|---:|---:|---:|---:|']
            for method,d in records.items():
                if method==target or metas[method]['track']=='accuracy_only_cached_pg':continue
                times=executions(d);ids=sorted(times.keys()&tt.keys())
                if not ids:continue
                ratios=[times[i]/tt[i] for i in ids]
                s=dict(method=method,matched=len(ids),geometric_mean=math.exp(statistics.mean(map(math.log,ratios))),median=float(np.median(ratios)),p95=float(np.quantile(ratios,.95)),pairs=[dict(index=i,speedup=times[i]/tt[i]) for i in ids]);speeds.append(s)
                lines.append('| '+' | '.join([LABELS[method],f'{len(ids)}/{n}',*[fmt(s[k])+'×' for k in ('geometric_mean','median','p95')]])+' |')
            speedsets[target]=speeds
        lines += ['', '### Actual conditional-summary usage', '', '| Variant | Queries using any summary | Queries entirely served by summaries | Exact-summary factors / all factors | Retained joint tables | Marginal-only tables |','|---|---:|---:|---:|---|---|']
        for c in coverage:
            meta=c['tables'];marginal=meta.get('marginal_only',[]);joint=[t for t in meta['retained'] if t not in marginal]
            lines.append('| '+' | '.join([LABELS[c['method']],f"{c['queries_any']}/{n}",f"{c['queries_all']}/{n}",f"{c['summary_atoms']}/{c['total_atoms']}",', '.join(joint) or '—',', '.join(marginal) or '—'])+' |')
        lines += ['', 'Query coverage includes sample fallback. Summary-factor counts above include filtered and unfiltered atoms; they are not a claim that every predicate was served by exact counts.', '', '### Our accuracy distributions', '', '| Variant | Mean q-error | Geometric mean | Median | P95 | False zeros |','|---|---:|---:|---:|---:|---:|']
        for row in measured[:3]:
            q=row['accuracy'];lines.append('| '+' | '.join([LABELS[row['method']],*[fmt(q[k]) for k in ('mean','geometric_mean','p50','p95')],str(q['false_zeros'])])+' |')
        lines += ['', '### Synopsis storage and additional encoded cache', '', '| Variant | Serialized synopsis MiB | Additional C++ encoded-column cache MiB |', '|---|---:|---:|']
        for row in measured[:3]:
            cache=row.get('runtime_encoded_cache_bytes')
            lines.append('| '+' | '.join([LABELS[row['method']],fmt(row['state_mib']),fmt(cache/2**20 if cache is not None else None)])+' |')
        results[ds]=dict(title=title,queries=n,budget_bytes=budget,metrics=measured,summary_coverage=coverage,speedups=speedsets)
    lines += ['', '## Validation and limits', '',
        'For every dataset and conditional variant, retained joint counts and marginal counts are checked against full-data DuckDB GROUP BY results. Independent NumPy hybrid inference is checked on every distinct connected query/subquery, with provider-coverage agreement checked against C++. Packed persistence, bit masks, integer comparisons, NULLs, marginal-only fallback, and exact byte accounting have C++ tests.',
        'The same source rows, samples, weights, partitions and full-domain block sizes are used in our variants. The memory cap changes which summaries are retained, not the samples or the partition fit. Exact local counts do not guarantee uniformly better final q-error because block-level join approximation remains. The allocator is a fixed data-only heuristic, not an optimal synopsis allocator.',
        'The current summary backend does not cover multi-role tables or non-integral attributes. These are material coverage limits on Financial and TPC-H, where many estimates remain sample-based. The no-cap experiment retains all supported joint tables; it is not an exact full-database estimator. TPC-H/TPC-DS workloads here are the existing filtered COUNT-join sets, not their complete analytical query suites.']
    (root/'report.md').write_text('\n'.join(lines)+'\n');(root/'comparison.json').write_text(json.dumps(dict(results=results,sources=sources),indent=2)+'\n');print('\n'.join(lines))

if __name__=='__main__':main()

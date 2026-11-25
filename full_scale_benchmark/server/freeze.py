"""Explicitly freeze the clean-paper cohort. Never called implicitly by run/resume."""
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(8 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def relative(path):
    path = str(path)
    marker = '/cardinality_experiments_preview/'
    return path.split(marker, 1)[-1] if marker in path else path


def portable(value):
    if isinstance(value, dict):
        return {relative(k): portable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [portable(v) for v in value]
    return relative(value) if isinstance(value, str) else value


def main():
    target = HERE / 'manifest.json'
    if target.exists():
        raise SystemExit('Refusing to overwrite frozen manifest; archive explicitly first')
    selection = json.loads((ROOT/'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    datasets = {}; jobs = []; files = set()
    patterns = {
        'stats': ['real_ce_benchmark/data/*.csv', 'real_ce_benchmark/data/stats.sql', 'real_ce_benchmark/results.json', 'real_ce_benchmark/archived/stats_CEB_sub_queries.sql'],
        'imdb_1pct': ['multidataset_study/baseline_data/imdb_1pct/*', 'multidataset_study/imdb_1pct_results.json'],
        'tpch_0.01': ['multidataset_study/baseline_data/tpch_0.01/*', 'multidataset_study/tpch_0.01_results.json'],
        'tpch_0.1': ['multidataset_study/baseline_data/tpch_0.1/*', 'multidataset_study/tpch_0.1_results.json'],
        'financial': ['financial_study/data/*.asc', 'financial_study/data/berka.zip', 'financial_study/queries.json', 'financial_study/partitions.npz'],
        'tpcds': ['tpcds_study/data/tpcds_sf1.duckdb', 'tpcds_study/data/tpcds.duckdb_extension.gz', 'tpcds_study/queries.json', 'tpcds_study/partitions.npz'],
        'imdb_full': ['imdb_full_study/data/imdb_full.duckdb', 'imdb_full_study/queries.json', 'imdb_full_study/source_manifest.json', 'imdb_full_study/keys.npy', 'imdb_full_study/*_64_labels.npy', 'full_scale_benchmark/reproduction/data/imdb/*.csv'],
    }
    for d, entry in selection.items():
        dsfiles = set()
        for pattern in patterns[d]:
            matches = [p for p in ROOT.glob(pattern) if p.is_file()]
            if not matches:
                raise FileNotFoundError(pattern)
            dsfiles.update(matches)
        dsfiles.update(ROOT.glob(f'partition_search/spectral_adjustments/{d}_maps.npz'))
        files.update(dsfiles)
        ref = json.loads((ROOT/relative(entry['sources']['block']['source'])).read_text())
        queries = [{k: r[k] for k in ('index', 'sql', 'truth')} for r in ref['rows']]
        assert len(queries) == ref['total_query_count']
        datasets[d] = dict(query_count=len(queries), queries=queries,
            query_sha256=hashlib.sha256(json.dumps(queries, sort_keys=True).encode()).hexdigest(),
            data_files=sorted(str(p.relative_to(ROOT)) for p in dsfiles),
            version='Preserved snapshot identified by SHA-256, not a regenerated scale-equivalent dataset',
            wa_training_indices=list(range(0,len(queries),2)), evaluation_indices=list(range(len(queries))),
            held_out_indices=list(range(1,len(queries),2)))
        for method, meta in entry['sources'].items():
            # These are the rows actually printed in profile_partitions_clean.pdf.
            if method in ('flat','sumrdf') or (method=='deepdb' and d not in ('stats','imdb_full')):
                continue
            if not meta.get('source'): continue
            source = ROOT/relative(meta['source']); assert sha(source)==meta['sha256']
            record = json.loads(source.read_text()); conf = record.get('configuration',{}).copy()
            base = record; seen=set()
            while base.get('preprocessing_source_result'):
                p=ROOT/relative(base['preprocessing_source_result'])
                if p in seen: raise ValueError('Cyclic build provenance')
                seen.add(p);files.add(p);base=json.loads(p.read_text())
                conf=dict(base.get('configuration',{}),**conf)
            metrics=record.get('metrics',{})
            for key in ('partition_strategy','sampling_strategy','rows_per_table','synopsis_budget_bytes'):
                if key in metrics and metrics[key] is not None: conf[key]=metrics[key]
            if method in ('block','workload_block','conditional'):
                conf.setdefault('partition_strategy','degree_preserved');conf.setdefault('rows_per_table',8192)
                conf.setdefault('sampling_strategy',{'block':'block','workload_block':'workload_block','conditional':'conditional_budget'}[method])
            conf.setdefault('seed',17);conf.setdefault('repeats',3);conf.setdefault('execution_repeats',3)
            conf.setdefault('query_timeout',300 if method=='price' else 60)
            files.add(source)
            jobs.append(dict(id=d+'__'+method,suite='main',dataset=d,method=method,
                reference_result=str(source.relative_to(ROOT)),reference_sha256=sha(source),
                track=meta.get('track','validated_cpp'), configuration=portable(conf), paper_metrics=entry['metrics'].get(method,{}),
                reference_metrics=portable(metrics), preprocessing_metric_field=('adapter_build_wall_seconds' if metrics.get('preprocessing_seconds')!=entry['metrics'].get(method,{}).get('preprocessing_seconds') else 'preprocessing_seconds'), preprocessing_limit_seconds=14400, job_limit_seconds=43200,
                expected_reference_ce=sum(r.get('estimate') is not None for r in record['rows']),
                expected_reference_e2e=sum(any(e.get('status')=='ok' for e in r.get('end_to_end',[])) for r in record['rows'])))
        for strategy in ('frequency','spectral','degree_preserved','heavy','rank32'):
            jobs.append(dict(id=d+'__partition_'+strategy,suite='partition_ablation',dataset=d,method='ours',preprocessing_metric_field='adapter_build_wall_seconds',
                configuration=dict(seed=17,repeats=3,execution_repeats=1,query_timeout=60,
                    partition_strategy=strategy,sampling_strategy='workload_block',rows_per_table=8192),
                preprocessing_limit_seconds=14400,job_limit_seconds=43200))
    for d in datasets:
        job=dict(id=d+'__tkhist',suite='tkhist',dataset=d,method='tkhist',
            configuration=dict(seed=17,repeats=3,execution_repeats=3,query_timeout=60,grid=200,topk=10,dominant_items=4000),
            reference_metrics={},preprocessing_metric_field='preprocessing_seconds',
            preprocessing_limit_seconds=14400,job_limit_seconds=43200)
        reference=ROOT/'full_scale_benchmark/results/tkhist_authorpaths_20261123'/d/'tkhist/result.json'
        if reference.exists():
            record=json.loads(reference.read_text())
            if record.get('status')!='complete':raise ValueError('Incomplete TKHist reference: '+d)
            if [{k:r[k] for k in ('index','sql','truth')} for r in record['rows']]!=datasets[d]['queries']:
                raise ValueError('TKHist reference workload differs: '+d)
            job.update(reference_result=str(reference.relative_to(ROOT)),reference_sha256=sha(reference),
                reference_metrics=record['metrics'],expected_reference_ce=record['coverage']['ce'],
                expected_reference_e2e=record['coverage']['e2e'])
            files.add(reference)
        jobs.append(job)
    # Runtime inputs used by upstream pipelines, including fixed column metadata.
    for pattern in ['full_scale_benchmark/vendor/PRICE/results/model_params.pth',
        'full_scale_benchmark/reproduction/metadata/**/*.pkl',
        'full_scale_benchmark/vendor/LpBound/data/datasets/stats/**/*',
        'full_scale_benchmark/results/bayescard_stats_original_20261110/source/**/*.py',
        'full_scale_benchmark/results/price_original_checkpoint_20261105/**/*.pkl']:
        files.update(p for p in ROOT.glob(pattern) if p.is_file())
    for job in jobs:
        for key in ('column_metadata_source',):
            p=job.get('reference_metrics',{}).get(key)
            if p and (ROOT/p).is_file():files.add(ROOT/p)
    inputs=[dict(path=str(p.relative_to(ROOT)),bytes=p.stat().st_size,sha256=sha(p)) for p in sorted(files)]
    pins=json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())
    pins['BayesCard_stats']=dict(pins['BayesCard'],commit='9a0b6abf3041cd43dc7db22353993287344496f3')
    pins['TKHist']=dict(path='full_scale_benchmark/vendor/TKHist',url='https://github.com/qingzma/dhist.git',commit='db211d21b252d163cabeb8aea65cb3380969a093',local_changes='None in upstream; supplied-schema transport, bridge cardinality metadata and explicit coverage guards')
    manifest=dict(schema_version=1,paper=dict(path='output/pdf/profile_partitions_clean.pdf',sha256=sha(ROOT/'output/pdf/profile_partitions_clean.pdf')),
        suites=dict(main='Tables 2, 3 and 5: fresh preprocessing plus online CE/E2E',partition_ablation='Table 4 only; no historical budget/seed sweeps',tkhist='Seven-dataset TKHist supplied-schema extension, 200 grid edges, top-k 10'),
        exclusions=['FLAT','SumRDF','certificate experiments','historical exploratory sampling/budget sweeps','PRICE pretraining (published checkpoint)'],
        protocol=dict(numerical_threads=1,duckdb_threads=1,duckdb_memory_limit='8GB',
            cache_policy='One untimed CE warmup per query; repeated warm-process CE; E2E as implemented by optimizer.py, no explicit cold-cache eviction',
            schedule='Serial jobs in frozen order, no overlapping builds; a new cohort, not a reconstruction of historical interleaving',
            sampling='Seed 17; K <= 64; 8192 rows/table unless row configuration overrides it',
            wa='Even-indexed query conjunctions, deduplicated, at most 24 per table. Evaluate all queries, including training queries.',
            cc='Exact retained conditional counts plus residual samples; no query filters for summary construction',
            resource_limits='4h preprocessing/individual preparation stage; 12h total job; terminate process group, retain partial evidence'),
        metrics=dict(inference='Median repetitions per successful query; report across-query mean/median. Includes query serialization, preparation and estimator call; no cached answers.',
            preprocessing='Fresh estimator-specific preparation/training/serialization per recorded metric; also report outer process wall time separately. Never import historical build times.',
            synopsis='Serialized inference state bytes, including required metadata; exclude training-only files. DuckDB isolated synopsis bytes unavailable. Peak RSS is a separate diagnostic.',
            e2e='Shared external left-deep optimizer plus DuckDB execution; no join reorder. Median repetitions per query, then across-query summaries.',
            qerror='max(max(estimate,1)/max(truth,1), max(truth,1)/max(estimate,1)); only successful finite estimates',
            coverage='CE successful/full workload and E2E successful/full workload; keep unsupported/errors/timeouts distinct',
            speedup='Comparator per-query median E2E / CC per-query median E2E on identical successful SQL/truth pairs; geometric mean, median, p95',
            price_censoring='Retain 300-second timeout substitutions separately as lower-bound aggregates; never count a censored query as successful'),
        baseline_pins=pins,database_source_pins=dict(postgres=dict(path='full_scale_benchmark/vendor/PilotScopePostgreSQL',url='https://github.com/alibaba/pilotscope.git',commit='3f119f5cf76f1121a434d658a87633c1b9eacc06')),datasets=datasets,jobs=jobs,inputs=inputs)
    manifest['supplementary_papers']=[dict(path=p,sha256=sha(ROOT/p)) for p in
        ('output/pdf/block_point_estimation.pdf','output/pdf/vldb_paper/main.pdf')]
    target.write_text(json.dumps(manifest,indent=2)+'\n')
    print(f'Frozen {len(jobs)} jobs, {len(inputs)} inputs, {sum(x["bytes"] for x in inputs)/2**30:.2f} GiB')

if __name__=='__main__': main()

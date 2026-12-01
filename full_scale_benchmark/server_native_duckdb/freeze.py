"""Author a new immutable package, without modifying older reproduction locks."""
import argparse
import copy
import json
from pathlib import Path
import shutil
import sys

from protocol import ROOT, HERE, REAL_DATASETS, methods, save, sha


def source_files():
    sys.path.insert(0, str(ROOT / 'full_scale_benchmark/server'))
    from bundle import code_files
    files = set(code_files())
    # The common historical packager included only Python/shell tool files.
    # Native targets also require these C++ entry points and local headers.
    for pattern in ('*.cpp', '*.hpp', '*.h'):
        files.update((ROOT / 'cpp/tools').glob(pattern))
    for folder in ['full_scale_benchmark/native_duckdb', 'full_scale_benchmark/server_native_duckdb',
                   'skew2_study', 'synthetic_filter_shift', 'reusable_ce']:
        files.update(p for p in (ROOT / folder).iterdir() if p.suffix in ('.py', '.sh', '.md', '.cpp', '.hpp', '.patch'))
    files.update((ROOT / 'cpp/dependencies/eigen-3.4.0/unsupported').rglob('*.h'))
    return {p for p in files if p.is_file() and p.name != 'manifest.json'}


def freeze(duckdb_source):
    target = HERE / 'manifest.json'
    if target.exists():
        raise FileExistsError('Refusing to replace an existing native package manifest')
    if sha(duckdb_source) != '29931ac91cf9077292773099a900c67be6d13b933978e176249b6e5b75b0b958':
        raise ValueError('DuckDB source archive differs from the validated v1.4.5 source')
    old = json.loads((ROOT / 'full_scale_benchmark/server/manifest.json').read_text())
    selected = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    jobs = []
    datasets = {d: old['datasets'][d] for d in REAL_DATASETS}
    by_key = {(j['dataset'], j['method']): j for j in old['jobs'] if j['suite'] in ('main', 'tkhist')}
    direct = {'conditional', 'serial_voptimal', 'tkhist', 'postgres', 'postgres19', 'price', 'wanderjoin',
              'factorjoin_stats100', 'factorjoin_job_sampling'}
    files = source_files()
    files.add(ROOT / 'full_scale_benchmark/server/manifest.json')
    # Preserve all common-loader dependencies; no old model/environment is copied.
    files.update(ROOT / row['path'] for row in old['inputs'])
    files.add(ROOT / 'imdb_full_study/larger_results.json')
    files.add(ROOT / 'output/pdf/profile_partitions_clean.pdf')
    files.add(ROOT / 'output/pdf/profile_partitions_clean_source/README.md')
    files.update((ROOT / 'output/pdf/profile_partitions_clean_source').glob('*.tex'))
    for dataset in REAL_DATASETS:
        for method in methods(dataset):
            lookup = 'deepdb_interpreted' if method == 'deepdb_python' else method
            reference = by_key.get((dataset, lookup))
            if reference:
                job = copy.deepcopy(reference)
            else:
                job = dict(dataset=dataset, method=method, configuration=dict(seed=17), reference_metrics={})
            job.update(id=dataset + '__' + method, method=method, suite='native_pkfk',
                       job_limit_seconds=43200, direct=method in direct or (dataset == 'financial' and method == 'deepdb'))
            job['configuration'].update(seed=17, repeats=3, execution_repeats=3, query_timeout=60)
            if method in ('postgres', 'postgres19'):
                version = '19.0' if method == 'postgres19' else '16.15'
                job['display_name'] = 'PostgreSQL ' + version
                job['configuration']['postgres_version'] = version
            if dataset == 'financial' and method == 'factorjoin':
                job['direct'] = True
                job['configuration'].update(factorjoin_bucket_method='greedy', factorjoin_bins=200,
                                            factorjoin_dimensions=2)
                job['historical_naive_reference_metrics'] = job.pop('reference_metrics', {})
                job['historical_naive_paper_metrics'] = job.pop('paper_metrics', {})
                job['reference_metrics'] = {}
                job['reference_note'] = 'User-requested greedy200 replaces historical naive200; reference result is provenance only, not numerical parity target'
            if method == 'serial_voptimal':
                source = ROOT / f'full_scale_benchmark/results/serial_voptimal_baseline_20261124/{dataset}/ours/result.json'
                conf = json.loads(source.read_text())['configuration']
                files.add(source)
                job['configuration'].update({k: v for k, v in conf.items() if k in
                    ('partition_strategy', 'sampling_strategy', 'rows_per_table', 'synopsis_budget_bytes')})
            if method == 'conditional':
                job['configuration'].setdefault('sampling_strategy', 'conditional_budget')
            if method in ('conditional', 'serial_voptimal'):
                job['configuration'].setdefault('rows_per_table', 8192)
            jobs.append(job)
    package = ROOT / 'datasets/SKEW-2'
    skew_manifest = json.loads((package / 'manifest.json').read_text())
    case = next(c for c in skew_manifest['cases'] if c['id'] == 'seed17_rho0.95_beta0.5')
    datasets['skew'] = dict(case=case['id'], query_count=64,
        queries=[dict(index=i, sql=r['sql'], truth=r['truth']) for i, r in enumerate(case['rows'])],
        version='Fixed paper SKEW-2: seed17/rho0.95/beta0.5; three 61,095-row tables')
    files.add(package / 'manifest.json')
    files.add(package / 'README.md')
    files.update(package / meta['path'] for meta in case['tables'].values())
    transport_audit = ROOT / 'output/server/skew_rdc_bridge_validation.json'
    if transport_audit.exists():
        files.add(transport_audit)
    skew_reference = ROOT / 'skew2_study/results_20261126' / case['id']
    for method in methods('skew'):
        config = dict(seed=17, repeats=3, execution_repeats=3, query_timeout=60)
        if method in ('postgres', 'postgres19'):
            config['postgres_version'] = '19.0' if method == 'postgres19' else '16.15'
        if method == 'deepdb':
            config.update(deepdb_ensemble_strategy='rdc', deepdb_inference='interpreted',
                          deepdb_schema_transport='lossless_unique_keydict',
                          deepdb_rdc_dictionary_compatibility='zero_only_attribute_free_pairs')
        if method in ('conditional', 'serial_voptimal'):
            config.update(partition_strategy='serial_voptimal' if method == 'serial_voptimal' else 'degree_preserved',
                          sampling_strategy='conditional_budget', rows_per_table=8192,
                          synopsis_budget_bytes=885573)
        jobs.append(dict(id='skew__' + method, dataset='skew', method=method, direct=True,
                         suite='native_pkfk', configuration=config, reference_metrics={}, job_limit_seconds=43200))
        if method in ('postgres', 'postgres19'):
            jobs[-1]['display_name'] = 'PostgreSQL ' + config['postgres_version']
    archive = HERE / 'sources/duckdb-v1.4.5.tar.gz'
    archive.parent.mkdir(exist_ok=True)
    shutil.copyfile(duckdb_source, archive)
    files.add(archive)
    # Include baseline pin/compatibility metadata and exact published weights.
    files.update((ROOT / 'full_scale_benchmark/server/locks').glob('*'))
    files = sorted(p for p in files if p.is_file())
    integration = [ROOT / 'full_scale_benchmark/native_optimizer.py',
                   *[p for p in (ROOT / 'full_scale_benchmark/native_duckdb').iterdir()
                     if p.is_file() and p.suffix in ('.py', '.cpp', '.hpp', '.patch')]]
    manifest = dict(schema_version=1,
        target=dict(instance='r7a.8xlarge', region='eu-north-1', os='Ubuntu 22.04/24.04 x86_64'),
        paper=dict(path='output/pdf/profile_partitions_clean.pdf', sha256=sha(ROOT / 'output/pdf/profile_partitions_clean.pdf')),
        scope='Paper data/configurations with requested Financial FactorJoin greedy200 replacement and additional SKEW interpreted RDC row; native injected DuckDB execution is a new timing cohort, not numerical reproduction of old forced-order E2E',
        protocol=dict(optimizer='native_duckdb_injection', duckdb_version='v1.4.5',
            threads=1, exclusive_machine=True, index_mode='pk_fk', execution_repeats=3,
            untimed_warmups=1, query_timeout_seconds=120, memory_limit='8GB',
            fresh_models=True, price_pretraining='Published fixed checkpoint; pretraining not reproduced',
            online='Fresh all-connected-subplan CE/transport, native prepare and execution; no answer caching',
            aggregation='Median of three successful timed repetitions per query, then workload statistics; failures explicit'),
        exclusions=['block', 'workload_block', 'FLAT', 'SumRDF', 'optimized FactorJoin supplement',
                    'partition ablations', 'sampling sweeps', 'other 23 SKEW configurations', 'PRICE pretraining'],
        skew_applicability='Adds interpreted DeepDB RDC as a separate row from the historical relationship ensemble. Estimator-only unique dictionary bridge is audited for all connected subplans; attribute-free dictionary RDC pairs receive explicitly recorded zero scores. Original r/s/t executor gets nonunique ART indexes; no artificial PK/FK.',
        integration_sources=[dict(path=str(p.relative_to(ROOT)), sha256=sha(p)) for p in sorted(integration)],
        duckdb_source=dict(path=str(archive.relative_to(ROOT)), sha256=sha(archive),
            upstream='https://github.com/duckdb/duckdb/archive/refs/tags/v1.4.5.tar.gz'),
        standalone_postgres=dict(version='16.15',
            source='https://ftp.postgresql.org/pub/source/v16.15/postgresql-16.15.tar.bz2',
            official_checksum='https://ftp.postgresql.org/pub/source/v16.15/postgresql-16.15.tar.bz2.sha256',
            provenance='Setup downloads the version-pinned source and official checksum over HTTPS, verifies it, and retains both with the build metadata. PRICE separately retains pinned PilotScope 13.1.'),
        additional_standalone_postgres=dict(version='19.0',
            source='https://ftp.postgresql.org/pub/source/v19.0/postgresql-19.0.tar.bz2',
            official_checksum='https://ftp.postgresql.org/pub/source/v19.0/postgresql-19.0.tar.bz2.sha256',
            provenance='Separate user-requested estimator runs with private 19.0 clusters and fresh target-100 statistics; all execution remains in DuckDB.'),
        datasets=datasets, jobs=jobs,
        files=[dict(path=str(p.relative_to(ROOT)), sha256=sha(p), bytes=p.stat().st_size) for p in files])
    save(target, manifest)
    print('Frozen', len(jobs), 'jobs;', len(files), 'files;', round(sum(p.stat().st_size for p in files) / 2**30, 3), 'GiB')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duckdb-source', type=Path, required=True)
    freeze(parser.parse_args().duckdb_source)

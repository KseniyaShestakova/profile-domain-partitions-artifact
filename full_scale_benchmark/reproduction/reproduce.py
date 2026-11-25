"""Portable entry point: inspect evidence, export rerun commands, regenerate tables.

No benchmark runs unless `rerun` is explicitly selected. Use a fresh output root.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import statistics
import subprocess
import sys
from repro_paths import ROOT, artifact_path, configure, executable, location, settings, portable_path

REP = ROOT / 'full_scale_benchmark/reproduction'
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(2**20), b''):
            h.update(chunk)
    return h.hexdigest()


def selections():
    return json.loads(location('selected_sources').read_text())


def command_for(dataset, method, meta, record, output):
    py = executable('python')
    target = str(output / (dataset + '_' + method))
    conf = dict(record.get('configuration', {}))
    base = record
    visited = set()
    while base.get('preprocessing_source_result'):
        source = artifact_path(base['preprocessing_source_result'])
        if str(source) in visited:
            raise ValueError('Cyclic preprocessing provenance')
        visited.add(str(source))
        base = json.loads(source.read_text())
        conf = dict(base.get('configuration', {}), **conf)
    repetitions = str(conf.get('execution_repeats', 3))
    if meta.get('track') in ('original_schema_transfer','original_relationship_transfer'):
        if method == 'price':
            command = [py, str(REP/'run_price_shared_duckdb.py'), '--datasets', dataset, '--output', target, '--query-timeout', '300']
            metadata = [artifact_path(p) for p in record['metrics'].get('state_files',{}) if Path(p).name=='abbrev_col_type.pkl']
            if metadata:
                command += ['--column-metadata',str(metadata[0])]
            return command
        if method == 'lpbound':
            command=[py,str(REP/'lpbound_transfer.py'),dataset,'--output',target]
            if record['metrics'].get('numeric_encoding'):
                command+=['--numeric-encoding',record['metrics']['numeric_encoding']]
            return command
        worker_method = 'deepdb' if method == 'deepdb_relationship' else method
        if worker_method not in ('factorjoin','bayescard','deepdb'):
            raise ValueError(('No original-transfer recipe',dataset,method))
        environment = []
        if method == 'factorjoin':
            import re
            policy = re.match(r'(fixed_start_key|greedy|naive)(\d+)',record['metrics']['config'])
            if not policy: raise ValueError('Missing original FactorJoin bin configuration')
            environment += ['ORIGINAL_FACTORJOIN_BUCKET='+policy[1], 'ORIGINAL_FACTORJOIN_BINS='+policy[2]]
        if method == 'bayescard' and record['metrics'].get('attribute_type_policy'):
            environment += ['ORIGINAL_BAYESCARD_EXPLICIT_TPCH_TYPES=1']
        command = [py,str(REP/'original_transfer.py'),dataset,worker_method,'--output',target]
        return ['env',*environment,*command] if environment else command
    if meta.get('track') == 'original_shared_duckdb':
        return [py, str(REP/'run_price_shared_duckdb.py'), '--datasets', dataset, '--output', target, '--query-timeout', '300']
    if method == 'wanderjoin':
        return [py, str(REP/'xdb_common.py'), dataset, '--output', target, '--budget-ms', '100', '--execution-repeats', repetitions]
    if dataset in ('stats', 'imdb_full') and method in ('factorjoin','bayescard','deepdb','deepdb_interpreted','lpbound') and meta.get('track') != 'older_adapted_fallback':
        training = record.get('metrics', {}).get('source_training_manifest') or record.get('metrics', {}).get('source_training_result')
        if training:
            artifact = artifact_path(training).parent
        elif dataset == 'stats':
            # STATS notebook/RDC results are nested under artifact/final/stats/method.
            artifact = artifact_path(meta['source']).parents[3]
        else:
            raise ValueError(('Missing training provenance', dataset, method))
        script = ('lpbound_common' if method == 'lpbound' else method.replace('_interpreted','') + '_' + ('imdb' if dataset=='imdb_full' else 'stats')) + '.py'
        command = [py, str(REP/script), '--artifact', str(artifact), '--output', target, '--execution-repeats', repetitions]
        if method == 'deepdb_interpreted': command += ['--interpreted']
        if method == 'bayescard' and dataset == 'stats': command += ['--isolated-table-sets']
        if method == 'lpbound': command += ['--dataset', dataset]
        return command
    command = [py, str(ROOT/'full_scale_benchmark/run_one.py'), dataset, 'ours' if method in ('block','workload_block','conditional') else method, '--output', target]
    flags = ('repeats','execution_repeats','query_timeout','seed','walks','training_rows','partition_strategy','preprocess_repeats','sampling_strategy','rows_per_table','synopsis_budget_bytes')
    if method in ('block','workload_block','conditional'):
        conf.setdefault('sampling_strategy', {'block':'block','workload_block':'workload_block','conditional':'conditional_budget'}[method])
    for key in flags:
        if key in conf:
            command += ['--'+key.replace('_','-'), str(conf[key])]
    return command


def catalog(output):
    rows = []
    for dataset, entry in selections().items():
        for method, meta in entry['sources'].items():
            if not meta.get('source'): continue
            path = artifact_path(meta['source'])
            assert digest(path) == meta['sha256'], path
            record = json.loads(path.read_text())
            command = command_for(dataset, method, meta, record, output)
            rows.append(dict(dataset=dataset, method=method, track=meta.get('track','unspecified'),
                source=portable_path(path), sha256=meta['sha256'], metrics=entry['metrics'][method],
                recorded_configuration=record.get('configuration',{}), rerun_argv=command,
                rerun_shell=shlex.join(command),
                scope='Standalone online remeasurement; original interleaving and fresh training use the cohort recipes in REPRODUCING.md. Build costs remain attributed when a trained artifact is loaded.'))
    return dict(config=str(configure()), source_selection_sha256=digest(location('selected_sources')), rows=rows)


def main():
    configure()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config', help='Reproduction JSON; also accepted by the updated worker/report entry points')
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('snapshot', help='Save a portable hash inventory of all selected and additional reported evidence')
    sub.add_parser('audit', help='Check current source hashes, query identity and PDF validation hash; read only')
    sub.add_parser('doctor', help='Check configured executables and baseline/data prerequisites; read only')
    q = sub.add_parser('configure', help='Set explicit values in the selected reproduction config')
    q.add_argument('--set', action='append', required=True, metavar='SECTION.KEY=VALUE')
    sub.add_parser('init-price-pg', help='Initialize a new isolated cluster using the configured PostgreSQL tools')
    q = sub.add_parser('new-config', help='Copy the current selection and LaTeX into an isolated report workspace')
    q.add_argument('--output', type=Path, required=True)
    q.add_argument('--save', type=Path, required=True)
    q = sub.add_parser('promote', help='Select one validated new result in the configured override file')
    q.add_argument('--dataset', required=True)
    q.add_argument('--method', required=True)
    q.add_argument('--result', type=Path, required=True)
    for name in ('plan', 'rerun'):
        q = sub.add_parser(name)
        q.add_argument('--output', type=Path, required=True, help='Fresh measurement root (plan does not create it)')
        q.add_argument('--dataset', action='append')
        q.add_argument('--method', action='append')
        if name == 'plan': q.add_argument('--save', type=Path)
    sub.add_parser('tables', help='Regenerate selected LaTeX/JSON comparisons without experiments')
    sub.add_parser('validate', help='Numerical/PDF checks and page rendering; requires pypdf and pdftoppm')
    q = sub.add_parser('check-report', help='Regenerate and validate the full report in an isolated workspace under the machine lock')
    q.add_argument('--output',type=Path,required=True)
    q.add_argument('--resume',action='store_true')
    args = p.parse_args()
    if args.action == 'check-report':
        command=[executable('python'),str(REP/'benchmark_exclusive.py'),executable('python'),str(REP/'check_report_regeneration.py'),'--output',str(args.output)]
        if args.resume:command+=['--resume']
        subprocess.run(command,cwd=ROOT,check=True)
        return
    if args.action == 'configure':
        conf = settings()
        for assignment in args.set:
            key, value = assignment.split('=',1)
            section, item = key.split('.',1)
            if section not in conf or item not in conf[section]: p.error('Unknown config key: '+key)
            try: value = json.loads(value)
            except json.JSONDecodeError: pass
            conf[section][item] = value
        configure().write_text(json.dumps(conf,indent=2)+'\n')
        return
    if args.action == 'init-price-pg':
        cluster = location('pg_data')
        if cluster.exists(): p.error('Refusing to overwrite an existing cluster directory')
        initdb = artifact_path(settings()['tools']['pg_bin'])/'initdb'
        subprocess.run([executable('python'),str(REP/'benchmark_exclusive.py'),str(initdb),'-D',str(cluster),'-A','trust'],cwd=ROOT,check=True)
        return
    if args.action == 'new-config':
        if args.output.exists() or args.save.exists(): p.error('Choose new report/config paths')
        conf = settings()
        output = args.output.resolve()
        output.mkdir(parents=True)
        paper = output/'paper'
        paper.mkdir()
        for file in location('paper_output').glob('*.tex'):
            shutil.copy2(file,paper/file.name)
        for key, filename in [('overrides','overrides.json'),('selected_sources','selected_sources.json')]:
            shutil.copy2(location(key), output/filename)
            conf['paths'][key] = portable_path(output/filename)
        conf['paths'].update(results=portable_path(output),paper_output=portable_path(paper),
            cc_comparison=portable_path(output/'cc_baseline_comparison.json'),qa_output=portable_path(output/'qa'))
        args.save.parent.mkdir(parents=True,exist_ok=True)
        args.save.write_text(json.dumps(conf,indent=2)+'\n')
        print(args.save); return
    if args.action == 'promote':
        from write_paper_results import executions
        record = json.loads(args.result.read_text())
        old = selections()[args.dataset]['sources'][args.method]
        reference = json.loads(artifact_path(selections()[args.dataset]['sources']['conditional']['source']).read_text())
        ref = {r['index']:(r['sql'],r['truth']) for r in reference['rows']}
        assert record['dataset']==args.dataset
        expected_method = 'ours' if args.method in ('block','workload_block','conditional') else ('deepdb' if args.method=='deepdb_relationship' else args.method.replace('_interpreted',''))
        assert record['method']==expected_method, 'Result method does not match the selected row'
        if args.method=='price' and old.get('track')=='original_shared_duckdb':
            assert record.get('track')=='original_shared_duckdb', 'Do not relabel adapted PRICE as the original pipeline'
        assert all(ref[r['index']]==(r['sql'],r['truth']) for r in record['rows'])
        allowed_statuses=('complete','partial_query_failures','partial_execution_failures')
        if args.method=='price':allowed_statuses+=('partial_failures',)
        assert record['status'] in allowed_statuses
        good = [r for r in record['rows'] if r.get('estimate') is not None]
        assert good
        import numpy as np
        times = executions(record)
        costs = record['metrics']
        prep = costs.get('adapter_build_wall_seconds') if args.method in ('block','workload_block','conditional') else costs.get('preprocessing_seconds')
        state = costs.get('serialized_state_bytes')
        metrics = dict(method=args.method,ce_ms=1000*statistics.median(r['estimation_seconds'] for r in good),
            preprocessing_seconds=prep,state_mib=None if state is None else state/2**20,
            q50=float(np.quantile([r['qerror'] for r in good],.5)),q95=float(np.quantile([r['qerror'] for r in good],.95)),
            e2e_ms=None if not times else 1000*statistics.mean(times.values()),ce_coverage=len(good),e2e_coverage=len(times))
        meta = dict(old,source=portable_path(args.result.resolve()),sha256=digest(args.result))
        overrides = json.loads(location('overrides').read_text())
        overrides.setdefault(args.dataset,{})[args.method] = dict(source=meta,metrics=metrics)
        location('overrides').write_text(json.dumps(overrides,indent=2)+'\n')
        print('Selected',args.dataset,args.method,'in',location('overrides')); return
    if args.action == 'doctor':
        checks = {}
        for key in settings()['tools']:
            if key.endswith('_bin'):
                checks[key] = str(artifact_path(settings()['tools'][key]))
                checks[key + '_pg_ctl_present'] = (Path(checks[key])/'pg_ctl').is_file()
            else:
                try: checks[key] = executable(key)
                except FileNotFoundError as error: checks[key] = str(error)
        checks['data_contract'] = 'See setup/data inventory in REPRODUCING.md; source data are not replaced by downloads automatically.'
        print(json.dumps(checks,indent=2)); return
    if args.action == 'snapshot':
        paths = {artifact_path(m['source']) for d in selections().values() for m in d['sources'].values() if m.get('source')}
        for pattern in settings()['additional_evidence']:
            matches = list(ROOT.glob(pattern))
            if not matches: raise FileNotFoundError(pattern)
            paths.update(matches)
        inventory = dict(selection_sha256=digest(location('selected_sources')),
                         files={portable_path(p):digest(p) for p in sorted(paths)})
        location('evidence_lock').write_text(json.dumps(inventory,indent=2)+'\n')
        print('Inventoried',len(paths),'reported evidence files'); return
    if args.action == 'audit':
        records = catalog(ROOT/'unused_plan_output')
        for dataset, entry in selections().items():
            reference = json.loads(artifact_path(entry['sources']['conditional']['source']).read_text())
            reference = {r['index']:(r['sql'],r['truth']) for r in reference['rows']}
            for method, meta in entry['sources'].items():
                if not meta.get('source'): continue
                original = json.loads(artifact_path(meta['source']).read_text())
                assert all(reference[r['index']] == (r['sql'],r['truth']) for r in original['rows']), (dataset,method)
        inventory = json.loads(location('evidence_lock').read_text())
        assert digest(location('selected_sources')) == inventory['selection_sha256'], 'Source selection changed; validate the new report before creating its new inventory'
        for name, expected in inventory['files'].items():
            assert digest(artifact_path(name)) == expected, name
        validation = json.loads((location('results')/'cc_writeup_validation.json').read_text())
        assert digest(location('paper_output')/'block_point_estimation.pdf') == validation['pdf_sha256']
        print(json.dumps(dict(status='passed',selected_sources=len(records['rows']),additional_inventory_files=len(inventory['files']),datasets=len(selections()),pdf_matches_validation=True),indent=2)); return
    if args.action in ('plan','rerun'):
        result = catalog(args.output.resolve())
        result['rows'] = [r for r in result['rows'] if (not args.dataset or r['dataset'] in args.dataset) and (not args.method or r['method'] in args.method)]
        if not result['rows']: p.error('No selected rows match the filters')
        if args.action == 'plan':
            text = json.dumps(result,indent=2)+'\n'
            if args.save: args.save.write_text(text)
            else: print(text)
            return
        if args.output.exists(): p.error('Rerun requires a new output directory')
        args.output.mkdir(parents=True)
        (args.output/'rerun_plan.json').write_text(json.dumps(result,indent=2)+'\n')
        for row in result['rows']:
            # The outer lock covers every worker, including setup/model loading.
            subprocess.run([executable('python'),str(REP/'benchmark_exclusive.py'),*row['rerun_argv']],cwd=ROOT,check=True)
        return
    script = 'write_conditional_paper.py' if args.action=='tables' else 'verify_cc_writeup.py'
    python = executable('python' if args.action=='tables' else 'pdf_python')
    subprocess.run([python,str(REP/'benchmark_exclusive.py'),python,str(REP/script)],cwd=ROOT,check=True)


if __name__ == '__main__':
    main()

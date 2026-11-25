"""Rebuild PRICE statistics with original scripts and published column metadata.

Currently STATS-CEB only. The common database is converted to PRICE's published
numeric timestamp convention; no cardinality labels are used to build statistics.
This measures database statistics construction, not neural pretraining or PG ANALYZE.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback

from repro_paths import ROOT, executable, configure
configure()
SOURCE = ROOT / 'full_scale_benchmark/vendor/PRICE'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--statistics-python', type=Path)
    parser.add_argument('--wait-for', type=Path, help='Wait for this serial jobs.json to reach complete')
    args = parser.parse_args()
    args.statistics_python = args.statistics_python or Path(executable('statistics_python'))
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    path = out / 'manifest.json'
    manifest = {'status': 'waiting', 'dataset': 'STATS-CEB', 'stages': [],
                'scope': __doc__, 'pretraining_seconds': None, 'postgres_statistics_seconds': None}
    def record_failure(kind, error, trace):
        manifest.update(status='failed', error=''.join(traceback.format_exception(kind, error, trace)))
        path.write_text(json.dumps(manifest, indent=2))
        sys.__excepthook__(kind, error, trace)
    sys.excepthook = record_failure
    path.write_text(json.dumps(manifest, indent=2))
    while args.wait_for:
        try:
            if json.loads(args.wait_for.read_text())['status'] == 'complete':
                break
        except json.JSONDecodeError:
            pass
        time.sleep(2)
    manifest['status'] = 'preparing'
    pin = json.loads((ROOT / 'full_scale_benchmark/sources.json').read_text())['PRICE']
    actual = subprocess.check_output(['git', '-C', str(SOURCE), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != pin['commit']:
        raise RuntimeError('Source pin mismatch')
    manifest['source'] = pin
    source = out / 'source'
    source.mkdir()
    archive = out / 'source.tar'
    with archive.open('wb') as stream:
        subprocess.run(['git', '-C', str(SOURCE), 'archive', 'HEAD'], stdout=stream, check=True)
    subprocess.run(['tar', '-xf', str(archive), '-C', str(source)], check=True)
    sys.path.insert(0, str(ROOT / 'full_scale_benchmark'))
    from common import full
    start = time.perf_counter()
    tables, *_ = full.bench.study.load('stats')
    data = source / 'datas/datasets/stats'
    data.mkdir(parents=True)
    ddl = []
    for name, frame in tables.items():
        frame = frame.copy()
        frame.columns = [c.lower() for c in frame.columns]
        for column in frame:
            if column in ('creationdate', 'date'):
                frame[column] = frame[column] / 1e6 - 28800
        frame.to_csv(data / (name.lower() + '.csv'), sep='|', index=False, na_rep='NULL')
        ddl.append('create table ' + name.lower() + ' (\n' + ',\n'.join(c + ' double precision' for c in frame.columns) + '\n);')
        ddl.append("\\copy " + name.lower() + " from '" + name.lower() + ".csv' with (format csv, delimiter '|', header true, null 'NULL');")
    (data / 'postgres_create_stats.sql').write_text('\n'.join(ddl) + '\n')
    manifest['input_conversion_seconds'] = time.perf_counter() - start
    manifest['timestamp_encoding'] = 'UTC microseconds / 1e6 minus 28800 seconds, as verified against published full-query predicates'
    metadata = source / 'datas/statistics/test/stats/abbrev_col_type.pkl'
    manifest['column_metadata_sha256'] = hashlib.sha256(metadata.read_bytes()).hexdigest()
    for stage in ('histogram', 'summary', 'fanout', 'size'):
        command = [str(args.statistics_python.absolute()), str(source / ('utils/statistics/gen_' + stage + '.py')), '--db', 'stats', '--usage', 'test']
        if stage != 'size':
            command += ['--bs', '40']
        start = time.perf_counter()
        with (out / (stage + '.log')).open('w') as log:
            run = subprocess.run(command, cwd=source, stdout=log, stderr=subprocess.STDOUT)
        manifest['stages'].append({'name': stage, 'command': command, 'exit_code': run.returncode, 'wall_seconds': time.perf_counter()-start})
        manifest['status'] = 'building' if run.returncode == 0 else 'failed'
        path.write_text(json.dumps(manifest, indent=2))
        if run.returncode:
            raise RuntimeError('Original PRICE stage failed: ' + stage)
    stats = source / 'datas/statistics/test/stats'
    manifest['database_statistics_seconds'] = sum(s['wall_seconds'] for s in manifest['stages'])
    # Upstream generators prefix filenames with gen_; inference filenames do
    # not. Count one set of generated artifacts plus column metadata, not the
    # published originals retained in this isolated source export.
    generated = [*stats.glob('gen_*.pkl'), metadata]
    manifest['statistics_bytes'] = sum(p.stat().st_size for p in generated)
    manifest['statistics_sha256'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in stats.glob('*.pkl')}
    manifest['status'] = 'complete'
    path.write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()

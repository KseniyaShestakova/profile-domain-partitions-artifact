"""Portable, standard-library-only protocol and evidence checks."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
REAL_DATASETS = ('stats', 'financial', 'imdb_full')
BASE_METHODS = ('conditional', 'serial_voptimal', 'factorjoin', 'tkhist',
                'bayescard', 'duckdb', 'postgres', 'postgres19', 'deepdb',
                'deepdb_relationship', 'price', 'wanderjoin', 'lpbound')
SKEW_METHODS = ('conditional', 'serial_voptimal', 'factorjoin', 'tkhist',
                'bayescard', 'duckdb', 'postgres', 'postgres19', 'deepdb', 'deepdb_relationship',
                'price', 'wanderjoin', 'lpbound')
PREPARATION_SCRIPTS = {
    'lpbound_stats.py', 'prepare_lpbound_imdb.py', 'export_source.py',
    'deepdb_stats_compat.py', 'deepdb_codegen.py', 'apply_compatibility.py',
    'run_original.py', 'prepare_factorjoin_imdb.py', 'bayescard_stats_build.py',
    'deepdb_stats_build.py',
}


def methods(dataset):
    if dataset == 'skew':
        return SKEW_METHODS
    return BASE_METHODS + (('factorjoin_stats100',) if dataset == 'stats' else
                           ('deepdb_python', 'factorjoin_job_sampling') if dataset == 'imdb_full' else ())


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(8 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    tmp.replace(path)


def audit(manifest):
    bad = [r['path'] for r in manifest['files']
           if not (ROOT / r['path']).is_file() or sha(ROOT / r['path']) != r['sha256']]
    if bad:
        raise ValueError('Package integrity failure: ' + str(bad))


def validate_result(record, expected, limit=0):
    """Fail closed on workload, warmup, truth, optimizer and repetition drift."""
    from timeout_retry import validate_retry_merge
    validate_retry_merge(record)
    from completion_resume import validate
    validate(record)
    wanted = expected[:limit] if limit else expected
    rows = record['rows']
    if [{k: r[k] for k in ('index', 'sql', 'truth')} for r in rows] != wanted:
        raise ValueError('Result workload differs from frozen SQL/truth')
    issues = []
    for row in rows:
        if row.get('ce_error'):
            issues.append((row['index'], 'standalone_ce_failure'))
        warmups = row.get('warmups', [])
        samples = row.get('end_to_end', [])
        if len(warmups) != 1 or len(samples) != 3:
            issues.append((row['index'], 'warmup_or_repetition_coverage'))
        for sample in warmups + samples:
            if sample.get('status') != 'ok':
                issues.append((row['index'], 'failed_attempt'))
                continue
            if not sample.get('truth_verified') or sample['result_count'] != row['truth']:
                raise ValueError('Unverified/wrong answer')
            engine = sample['native_engine']
            if engine['threads'] != 1 or engine['disabled_optimizers'] != '':
                raise ValueError('Changed native execution protocol')
            treatment = engine['index_treatment']
            if treatment['mode'] != 'pk_fk' or not treatment['catalog_verified']:
                raise ValueError('Unverified index treatment')
            if sample['optimizer'] not in ('native_duckdb_injected', 'native_duckdb_control'):
                raise ValueError('Wrong optimizer')
            if record['method'] == 'duckdb':
                if sample['optimizer'] != 'native_duckdb_control' or sample['injected_estimates']:
                    raise ValueError('Native control consumed external estimates')
            elif not sample['injected_estimates']:
                raise ValueError('External estimator silently used native estimates')
    return issues

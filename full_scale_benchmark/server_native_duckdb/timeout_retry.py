"""Select timeout retries while preserving immutable earlier query evidence."""
import copy
import json
from pathlib import Path

from protocol import sha


def timeout_indices(record):
    indices = []
    for row in record['rows']:
        samples = row.get('warmups', []) + row.get('end_to_end', [])
        if any(s.get('status') != 'ok' and (
                s.get('timed_out') or 'INTERRUPT Error: Interrupted' in s.get('error', '')
                or 'TimeoutError:' in s.get('error', '')) for s in samples):
            indices.append(row['index'])
    return indices


def load_retry(spec_path, identities, job):
    spec = json.loads(Path(spec_path).read_text())
    source = Path(spec['source'])
    if sha(source) != spec['source_sha256']:
        raise ValueError('Retry source changed')
    record = json.loads(source.read_text())
    if (record['dataset'], record['method']) != (job['dataset'], job['method']):
        raise ValueError('Retry source method/dataset differs')
    if [{k: r[k] for k in ('index', 'sql', 'truth')} for r in record['rows']] != identities:
        raise ValueError('Retry source workload differs')
    if spec['indices'] != timeout_indices(record) or not spec['indices']:
        raise ValueError('Retry selection differs from recorded timeouts')
    return spec, {r['index']: copy.deepcopy(r) for r in record['rows']}


def validate_retry_merge(record):
    spec = record.get('timeout_retry')
    if not spec:
        return
    source = Path(spec['source'])
    if sha(source) != spec['source_sha256']:
        raise ValueError('Original timeout evidence changed')
    old = {r['index']: r for r in json.loads(source.read_text())['rows']}
    if len(old) != len(record['rows']):
        raise ValueError('Retry changed workload coverage')
    for row in record['rows']:
        if row['index'] not in spec['indices']:
            if row != old[row['index']]:
                raise ValueError('Retry changed an unselected query')
        else:
            if row.get('supersedes') != dict(source=spec['source'], source_sha256=spec['source_sha256'], index=row['index']):
                raise ValueError('Missing retry lineage')
            if row.get('query_timeout_seconds') != spec['timeout_seconds']:
                raise ValueError('Retry used the wrong timeout')

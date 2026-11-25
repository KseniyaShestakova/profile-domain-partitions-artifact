"""Reporting contract for original PRICE runs: no timeout retries or exclusions."""
import math
import statistics

TIMEOUT_SECONDS = 300


def query_times(record):
    values = {}
    for row in record['rows']:
        samples = row.get('end_to_end', [])
        if any(x.get('status') == 'timeout' and x.get('censored') for x in samples):
            assert samples[-1]['status'] == 'timeout' and samples[-1]['timeout_seconds'] == TIMEOUT_SECONDS
            assert all(x['status'] == 'ok' for x in samples[:-1])
            values[row['index']] = float(TIMEOUT_SECONDS)
        elif len(samples) == record['configuration']['execution_repeats'] and all(x['status'] == 'ok' for x in samples):
            values[row['index']] = statistics.median(x['total_seconds'] for x in samples)
    return values


def latency_quantiles(times, censored):
    assert times
    ordered = sorted(times.items(), key=lambda x: (x[1], x[0]))
    result = {}
    for label, p in [('p50', .5), ('p95', .95), ('p99', .99), ('max', 1.)]:
        i, seconds = ordered[max(0, math.ceil(p * len(times)) - 1)]
        result[label] = dict(index=i, seconds=seconds, censored=i in censored,
                            display='> 5min' if i in censored else f'{seconds:.6f}')
    return result

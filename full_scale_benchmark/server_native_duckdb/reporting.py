"""Explicit user-selected 120-second censoring; never alter raw attempts."""
import statistics

CAP_SECONDS=120.0
CAPPED_FIELDS=('execution_seconds','total_seconds')


def is_timeout(sample):
    return sample.get('status')!='ok' and (sample.get('timed_out') or
        'INTERRUPT Error: Interrupted' in sample.get('error','') or
        'TimeoutError:' in sample.get('error',''))


def phase_median(row,field):
    samples=row.get('end_to_end',[])
    if len(samples)!=3 or len(row.get('warmups',[]))!=1:
        return None
    if any(s.get('status')!='ok' and not is_timeout(s) for s in row['warmups']):
        return None
    values=[]
    for sample in samples:
        if sample.get('status')=='ok' and field in sample:
            values.append(sample[field])
        elif is_timeout(sample) and field in CAPPED_FIELDS:
            values.append(CAP_SECONDS)
        else:
            return None
    return statistics.median(values)


def timing_rows(data):
    return {r['index']:r for r in data['rows'] if phase_median(r,'total_seconds') is not None}


def censored(row):
    return any(is_timeout(s) for s in row.get('end_to_end',[]))


POLICY='Each timed-out timed repetition contributes 120 seconds to execution and total E2E; medians of three repetitions are then aggregated. These are capped values, not measured completion times. Warmups excluded. Other failures are not imputed. Missing timeout phase components are unavailable.'

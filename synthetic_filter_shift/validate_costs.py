"""Audit saved latency observations, numerical parity, policies and byte counts."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import costs
import baselines
import numpy as np
from common import query_text,qerror
from run import generate,workload


def audit(args):
    output=Path(args.output).resolve();reference=json.loads(Path(args.reference).read_text())
    expected={(i,m) for i in range(len(reference['runs'])) for m in costs.METHODS}
    paths=sorted(output.glob('case*/*/result.json'))
    seen=set();observations=0;native_checks=0;frontend_checks=0;errors={};state_bytes={}
    for path in paths:
        record=json.loads(path.read_text());method=record['method'];i=record['case']
        assert (i,method) not in seen;seen.add((i,method))
        assert record['status'] in ('complete','partial'),(path,record['status'])
        assert record['driver_sha256']==baselines.digest(costs.__file__)
        assert record['baseline_driver_sha256']==baselines.digest(baselines.__file__)
        assert record['reference_sha256']==baselines.digest(args.reference)
        assert record['input_and_frontend_parity']
        assert record['repeats']==3
        case=reference['runs'][i]
        assert (record['seed'],record['strength'])==(case['seed'],case['strength'])
        tables=generate(case['seed'],case['strength'],reference['configuration']['keys'])
        for table,frame in tables.items():
            assert hashlib.sha256(frame.to_numpy(dtype='<i8').tobytes()).hexdigest()==case['table_sha256'][table]
        expected_queries=[q for _,q in workload()]
        for old,q in zip(case['rows'],expected_queries):
            assert query_text(costs.compile_sql(old['sql']))==query_text(q)
            frontend_checks+=1
        budgets=[1,10,100] if method=='wanderjoin' else [None]
        assert len(record['rows'])==48*len(budgets)
        assert {(r['query'],r['budget_ms']) for r in record['rows']}=={(q,b) for q in range(48) for b in budgets}
        for row in record['rows']:
            old=case['rows'][row['query']]
            assert (row['truth'],row['sql'],row['family'])==(old['truth'],old['sql'],old['family'])
            if row['error']:
                assert method in ('price','sumrdf'),(path,row['query'],row['error'])
                errors[method]=errors.get(method,0)+1
                continue
            assert len(row['observations'])==3
            for observation in row['observations']:
                start=observation['frontend_seconds'];ir=observation['ir_to_estimate_seconds'];total=observation['sql_to_estimate_seconds']
                assert start>0 and ir>0 and total>0
                assert math.isclose(start+ir,total,rel_tol=1e-12,abs_tol=1e-12)
                assert math.isfinite(observation['estimate']) and observation['estimate']>=0
                assert math.isclose(qerror(observation['estimate'],old['truth']),observation['qerror'],rel_tol=1e-12)
                observations+=1
                if method.startswith('spectral_'):
                    np.testing.assert_allclose(observation['estimate'],old['estimates'][method],rtol=1e-9,atol=1e-6)
                    native_checks+=1
            median=float(np.median([o['estimate'] for o in row['observations']]))
            assert median==row['ensemble_estimate']
            assert row['ensemble_qerror']==qerror(median,old['truth'])
            assert math.isclose(row['ensemble_sql_seconds'],sum(o['sql_to_estimate_seconds'] for o in row['observations']))
        metrics=record['metrics'];size=metrics.get('serialized_state_bytes')
        if method=='duckdb':assert size is None
        else:assert size>0
        if method.startswith('spectral_'):
            files=metrics['state_files'];actual=0
            for name,meta in files.items():
                file=Path(name);assert file.stat().st_size==meta['bytes'];assert baselines.digest(file)==meta['sha256'];actual+=meta['bytes']
            assert actual==size
        if method=='wanderjoin':
            assert 0<metrics['index_bytes']<size
            assert 'heap' in metrics['state_size_kind']
        if method=='tkhist':assert (path.parent/'inference_state.pkl').stat().st_size==size
        state_bytes.setdefault(method,[]).append(size)
        print('Validated',i,method,flush=True)
    assert seen==expected,(len(seen),len(expected),sorted(expected-seen))
    assert errors=={'price':24,'sumrdf':192} or errors=={'sumrdf':192,'price':24},errors
    summary=json.loads((output/'comparison.json').read_text())['rows']
    for item in summary:
        assert item['failed']==item['queries']-item['succeeded']
        if item['strength']=='all':
            assert item['models']==12
            assert item['queries']==576
    result=dict(status='passed',models=len(seen),timed_observations=observations,
        native_frozen_prediction_checks=native_checks,frontend_roundtrip_checks=frontend_checks,
        query_failures=errors,reference_sha256=baselines.digest(args.reference),
        measurement_driver_sha256=baselines.digest(costs.__file__),
        limitations='Serialized state, not RSS. XDB includes source heaps/indexes. DuckDB isolated stats unavailable. PRICE PG runtime/catalog overhead not isolated.')
    baselines.save(output/'validation.json',result)
    print('PASSED',json.dumps(result))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default=str(HERE/'costs_20261124_v2'))
    parser.add_argument('--reference',default=str(HERE/'results_20261124/results.json'))
    audit(parser.parse_args())

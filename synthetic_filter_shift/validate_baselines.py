"""Independent persisted-result audit, including lossless PK-bridge SQL truth."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from run import generate
from common import qerror
import duckdb
import numpy as np
import pandas as pd
import sqlglot
from sqlglot import exp


def grouped_sql(statement):
    """Execute actual transported SQL with local GROUP BY before bag joins.

    This independent SQL rewrite avoids materializing the large result while
    preserving every transported predicate and equality. Only the one-domain
    equijoin shape of this workload is accepted.
    """
    tree=sqlglot.parse_one(statement)
    tables=list(tree.find_all(exp.Table))
    aliases={t.alias_or_name:t.name for t in tables}
    filters={a:[] for a in aliases};keys={a:set() for a in aliases};joins=[]
    def flatten(node):
        if isinstance(node,exp.And):return flatten(node.this)+flatten(node.expression)
        return [node]
    for condition in flatten(tree.args['where'].this):
        columns=list(condition.find_all(exp.Column))
        used={c.table for c in columns}
        assert used <= set(aliases)
        if len(used)==1:
            filters[next(iter(used))].append(condition.sql())
        else:
            assert len(used)==2 and isinstance(condition,exp.EQ)
            assert isinstance(condition.this,exp.Column) and isinstance(condition.expression,exp.Column)
            joins.append(condition.sql())
            for column in columns:keys[column.table].add(column.name)
    sources=[]
    for alias,table in aliases.items():
        assert len(keys[alias])==1
        key=next(iter(keys[alias]))
        where=' AND '.join(filters[alias]) or 'TRUE'
        sources.append(f'(SELECT {alias}.{key}, COUNT(*) AS __n FROM {table} AS {alias} WHERE {where} GROUP BY {alias}.{key}) AS {alias}')
    return 'SELECT COALESCE(SUM('+ '*'.join(a+'.__n' for a in aliases)+'),0) FROM '+', '.join(sources)+' WHERE '+' AND '.join(joins)


def validate(args):
    output=Path(args.output).resolve()
    reference_path=Path(args.reference).resolve()
    reference=json.loads(reference_path.read_text())
    reference_sha=hashlib.sha256(reference_path.read_bytes()).hexdigest()
    assert reference['generator_sha256']==hashlib.sha256((HERE/'run.py').read_bytes()).hexdigest()
    driver_sha=hashlib.sha256((HERE/'baselines.py').read_bytes()).hexdigest()
    cases={(c['seed'],c['strength']):c for c in reference['runs']}
    selected={}
    for path in sorted(output.glob('case*/*/attempt*/result.json')):
        record=json.loads(path.read_text())
        selected[record['seed'],record['strength'],record['method']]=(path,record)
    db=duckdb.connect();db.execute('SET threads=1')
    audit=dict(status='passed',reference_sha256=reference_sha,records=[],
               scope='Frozen identities, regenerated data, q-errors/repetitions, source manifests, and exact transported learned-baseline SQL truth')
    for (seed,strength,method),(path,record) in selected.items():
        case=cases[seed,strength]
        assert record['reference_sha256']==reference_sha,path
        assert record['driver_sha256']==driver_sha,path
        assert record['input_hash_parity'],path
        assert record['status'] in ('complete','partial'),(path,record['status'])
        assert len(record['rows'])==48,path
        assert len({r['query'] for r in record['rows']})==48,path
        item=dict(method=method,seed=seed,strength=strength,successful=0,errors=0,bridge_sql_checks=0)
        if method in ('factorjoin','bayescard','deepdb'):
            tables=generate(seed,strength,reference['configuration']['keys'])
            tables['keydict']=pd.DataFrame({'k':np.arange(reference['configuration']['keys'])})
            transport=json.loads((path.parent/'transport.json').read_text())
            for name,frame in tables.items():
                db.register(transport['tables'][name],frame.rename(columns=transport['columns'][name]))
            assert (path.parent/'source_provenance.json').is_file()
            provenance=json.loads((path.parent/'source_provenance.json').read_text())
            for name,expected in provenance['files'].items():
                assert hashlib.sha256((path.parent/'source'/name).read_bytes()).hexdigest()==expected
        for row in record['rows']:
            old=case['rows'][row['query']]
            assert (row['sql'],row['truth'],row['family'])==(old['sql'],old['truth'],old['family'])
            if row['estimate'] is None:
                assert row['error']
                item['errors']+=1
                continue
            value=row['estimate']
            assert math.isfinite(value) and value>=0
            assert len(row['estimates'])==record['repeats']
            assert value==float(np.median(row['estimates']))
            assert math.isclose(row['qerror'],qerror(value,row['truth']),rel_tol=1e-12)
            item['successful']+=1
            if method in ('factorjoin','bayescard','deepdb'):
                truth=int(db.execute(grouped_sql(row['transport_sql'])).fetchone()[0])
                assert truth==old['truth'],(path,row['query'],truth,old['truth'])
                item['bridge_sql_checks']+=1
        audit['records'].append(item)
        print('Validated',seed,strength,method,flush=True)
    assert len(selected)==len(cases)*9,(len(selected),len(cases)*9)
    audit['successful_predictions']=sum(r['successful'] for r in audit['records'])
    audit['failed_or_unsupported_queries']=sum(r['errors'] for r in audit['records'])
    audit['bridge_sql_checks']=sum(r['bridge_sql_checks'] for r in audit['records'])
    (output/'validation.json').write_text(json.dumps(audit,indent=2)+'\n')
    print('PASSED',audit['successful_predictions'],'predictions;',audit['bridge_sql_checks'],'bridge SQL checks')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',default=str(HERE/'results_20261124/results.json'))
    parser.add_argument('--output',default=str(HERE/'baselines_20261124'))
    validate(parser.parse_args())

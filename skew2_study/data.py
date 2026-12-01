"""SKEW-2: independent degree ranks, unequal ranges, and independent row gates.

Standalone generator: NumPy is required; DuckDB independently verifies truths.
No estimator or benchmark-specific native library is imported here.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys
import numpy as np

SEEDS=[17,29,43]
RHOS=[0,.5,.95,1]
BETAS=[.5,.25]
KEYS=2048
FAMILIES=['aligned','disjoint','range','different_range']
RANGE_STARTS=[(0,1,2),(1,2,3),(2,3,4),(3,4,5),(2,1,0),(3,2,1),(0,3,5),(5,2,0)]
OPS={'=':np.equal,'>=':np.greater_equal,'<':np.less}


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    temp=Path(str(path)+'.tmp');temp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');temp.replace(path)
def csv_file(path,header,rows):
    with Path(path).open('w',newline='') as stream:
        w=csv.writer(stream,lineterminator='\n');w.writerow(header);w.writerows(rows)


def arrays(seed,rho,beta,keys=KEYS):
    # Separate reproducible streams ensure frequency ranks and row noise are
    # fixed across rho/beta treatments. Active sets are nested across beta.
    def rng(component,table=0):return np.random.default_rng(np.random.SeedSequence([seed,component,table]))
    base=24+np.floor(256/np.arange(1,keys+1)**.6).astype(np.int64)
    hidden=rng(0).permutation(np.arange(keys)%8)
    result={};degrees={}
    for i,table in enumerate(('r','s','t')):
        degree=rng(1,i).permutation(base);ids=np.repeat(np.arange(keys),degree)
        noise=rng(2,i).integers(0,8,len(ids));dependent=rng(3,i).random(len(ids))<rho
        cohort=np.where(dependent,hidden[ids],noise)
        active=(rng(4,i).random(len(ids))<beta).astype(np.int64)
        result[table]=np.column_stack((ids,cohort,active)).astype('<i8');degrees[table]=degree
    return result,degrees


def queries():
    result=[]
    for arity in (2,3):
        for group in range(8):
            for family in FAMILIES:
                atoms=[]
                for i,table in enumerate(('r','s','t')[:arity]):
                    if family in ('aligned','disjoint'):
                        value=group if family=='aligned' else (group+i)%8
                        preds=[dict(column='cohort',operator='=',value=value)]
                    else:
                        start=group if family=='range' else RANGE_STARTS[group][i]
                        end=min(group+2,8) if family=='range' else start+3
                        preds=[dict(column='cohort',operator='>=',value=start),dict(column='cohort',operator='<',value=end)]
                    preds.append(dict(column='active',operator='=',value=1))
                    atoms.append(dict(table=table,join_column='k',predicates=preds))
                q=dict(query_id=f'q{len(result)+1:03d}',query=len(result),family=family,group=group,join_tables=arity,atoms=atoms)
                q['sql']=sql(q);result.append(q)
    assert len(result)==64 and len({q['sql'] for q in result})==64
    return result


def sql(q):
    sources=[];conditions=[]
    for i,atom in enumerate(q['atoms']):
        sources.append(f'"{atom["table"]}" AS a{i}')
        if i:conditions.append(f'a{i}."k"=a0."k"')
        conditions.extend(f'a{i}."{p["column"]}" {p["operator"]} {float(p["value"])!r}' for p in atom['predicates'])
    return 'SELECT COUNT(*) FROM '+', '.join(sources)+' WHERE '+' AND '.join(conditions)


def ir(q):
    return ([(a['table'],['k'],[0],[(p['column'],OPS[p['operator']],p['value']) for p in a['predicates']])
             for a in q['atoms']],['key'],[len(q['atoms'])])


def factor(array,predicates):
    cols={'k':0,'cohort':1,'active':2};mask=np.ones(len(array),dtype=bool)
    for p in predicates:mask &= OPS[p['operator']](array[:,cols[p['column']]],p['value'])
    return np.bincount(array[mask,0],minlength=KEYS).astype(np.int64)


def grouped_sql(q):
    sources=[];terms=[]
    for atom in q['atoms']:
        table=atom['table'];where=' AND '.join(f'"{p["column"]}" {p["operator"]} {p["value"]}' for p in atom['predicates'])
        sources.append(f'(SELECT k,COUNT(*) n FROM "{table}" WHERE {where} GROUP BY k) AS {table}')
        terms.append(f'CAST({table}.n AS HUGEINT)')
    return 'SELECT COALESCE(SUM('+'*'.join(terms)+'),0) FROM '+sources[0]+''.join(' JOIN '+s+' USING(k)' for s in sources[1:])


def build(output):
    import duckdb
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    qs=queries();save(output/'workload.json',dict(dataset='SKEW-2',queries=qs))
    (output/'queries.sql').write_text('\n\n'.join(f'-- {q["query_id"]} {q["family"]}, {q["join_tables"]} tables\n{q["sql"]};' for q in qs)+'\n')
    schema='\n'.join(f'CREATE TABLE {t} (k BIGINT, cohort BIGINT, active BIGINT);' for t in ('r','s','t'))+'\n'
    (output/'schema.sql').write_text(schema)
    cases=[];instances=[]
    for seed in SEEDS:
        for rho in RHOS:
            for beta in BETAS:
                name=f'seed{seed}_rho{rho:g}_beta{beta:g}';directory=output/'variants'/name;directory.mkdir(parents=True)
                tables,degrees=arrays(seed,rho,beta);meta={}
                for table,a in tables.items():
                    assert len(a)==61095
                    path=directory/f'{table}.csv';csv_file(path,['k','cohort','active'],a)
                    meta[table]=dict(path=str(path.relative_to(output)),rows=len(a),columns=3,bytes=path.stat().st_size,
                        array_sha256=hashlib.sha256(a.tobytes()).hexdigest(),empirical_active_fraction=float(a[:,2].mean()))
                diagnostics=dict(degree_pearson=np.corrcoef(np.stack(list(degrees.values()))).tolist(),
                    identical_degree_multisets=all(np.array_equal(np.sort(v),np.sort(degrees['r'])) for v in degrees.values()),
                    equal_key_degrees_rs=int(np.sum(degrees['r']==degrees['s'])))
                rows=[]
                with duckdb.connect() as db:
                    db.execute('SET threads=1')
                    for table,m in meta.items():
                        path=str(output/m['path']).replace("'","''")
                        db.execute(f"CREATE TABLE {table} AS SELECT * FROM read_csv_auto('{path}',header=true)")
                    for q in qs:
                        fs=[factor(tables[a['table']],a['predicates']) for a in q['atoms']]
                        truth=int(np.prod(np.stack(fs),axis=0).sum())
                        assert truth==int(db.execute(grouped_sql(q)).fetchone()[0]),(name,q['query_id'])
                        row=dict(query=q['query'],query_id=q['query_id'],family=q['family'],join_tables=q['join_tables'],sql=q['sql'],truth=truth,
                            selectivities=[float(f.sum()/len(tables[a['table']])) for f,a in zip(fs,q['atoms'])])
                        rows.append(row);instances.append([name,seed,rho,beta,q['query_id'],q['family'],q['join_tables'],truth,q['sql']])
                csv_file(directory/'truth.csv',['query_id','truth'],[(r['query_id'],r['truth']) for r in rows])
                (directory/'load.sql').write_text(schema+'\n'+''.join(f"COPY {t} FROM '{m['path']}' (FORMAT CSV,HEADER TRUE);\n" for t,m in meta.items()))
                case=dict(case=len(cases),id=name,seed=seed,rho=rho,beta=beta,tables=meta,rows=rows,diagnostics=diagnostics,
                    zero_truth_queries=sum(r['truth']==0 for r in rows))
                cases.append(case);print('DATA',name,'zeros',case['zero_truth_queries'],flush=True)
    csv_file(output/'query_instances.csv',['configuration','seed','rho','beta','query_id','family','join_tables','truth','sql'],instances)
    save(output/'manifest.json',dict(name='SKEW-2',version='1.0',logical_tables=['r','s','t'],columns=['k','cohort','active'],
        seeds=SEEDS,correlations=RHOS,betas=BETAS,keys=KEYS,cohorts=8,rows_per_table=61095,
        configurations=24,table_files=72,distinct_queries=64,query_instances=1536,
        zero_truth_queries=sum(c['zero_truth_queries'] for c in cases),different_range_starts=RANGE_STARTS,
        generator_sha256=sha(__file__),numpy=np.__version__,duckdb=duckdb.__version__,cases=cases,
        validation=dict(status='passed',independent_grouped_sql_truth_checks=1536)))
    # A standalone copy has only NumPy/DuckDB dependencies and can regenerate
    # the canonical data; it deliberately contains no estimator imports.
    (output/'generate.py').write_bytes(Path(__file__).read_bytes())
    (output/'requirements.txt').write_text(f'numpy=={np.__version__}\nduckdb=={duckdb.__version__}\n')
    (output/'README.md').write_text('''# SKEW-2

Three tables r, s, t, each with 61,095 rows and columns k, cohort, active.
The 2,048 keys have the same frequency multiset in every table, but each
table assigns that multiset to keys with an independent random permutation.
Base degrees are 24 + floor(256/(rank+1)^0.6). There are no missing keys.

Hidden key cohorts (eight balanced groups) are shared across tables. A row
uses its key's cohort with probability rho, otherwise a uniform random cohort.
The independent active attribute is Bernoulli(beta). All queries filter active=1.
Separate RNG streams keep degree assignments/noise fixed across rho/beta;
active sets at beta=0.25 are subsets of those at beta=0.5.

There are 24 configurations: seeds 17/29/43, rho 0/0.5/0.95/1, beta 0.5/0.25.
Each contains three full tables (183,285 rows); all configurations total
72 CSVs and 4,398,840 rows. Run each configuration in a separate empty database.

There are 64 distinct COUNT equijoin queries, reused in each configuration:
16 aligned equalities, 16 different-cohort equalities, 16 aligned ranges,
and 16 different ranges. Each family has eight two-table and eight three-table
queries. This gives 1,536 query instances. Different ranges all have width three;
start triples are (0,1,2), (1,2,3), (2,3,4), (3,4,5), (2,1,0), (3,2,1),
(0,3,5), (5,2,0). Two-table queries use the first two starts. The first six
patterns have partial overlap and the last two have no common cohort at rho=1.
Aligned ranges retain the SKEW-1 width-two convention (width one at the endpoint).
All bounds are within 0..8; there is no out-of-domain clipping in the new family.

variants/<configuration>/ has r.csv, s.csv, t.csv, truth.csv and load.sql.
queries.sql and workload.json specify all 64 statements. query_instances.csv
contains all SQL/truth pairs. manifest.json records data hashes, realized
selectivities, frequency diagnostics, and zero-answer counts. All 1,536 truths
were checked independently by exact SQL joins of grouped key counts.

From this package root, load a fresh DuckDB database, for example:

    duckdb skew2.duckdb < variants/seed17_rho0.95_beta0.5/load.sql

Regenerate to a fresh path with:

    python generate.py --output /tmp/SKEW-2-rebuilt

Generation needs NumPy and DuckDB (versions in requirements.txt). The auxiliary
unique-key dictionary used by some learned baseline adapters is not a fourth
logical dataset table. No estimator output is used to generate data or queries.
''')
    files=[p for p in sorted(output.rglob('*')) if p.is_file()]
    (output/'SHA256SUMS').write_text(''.join(f'{sha(p)}  {p.relative_to(output)}\n' for p in files))
    print('Saved',output,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',default=str(Path(__file__).resolve().parents[1]/'datasets/SKEW-2'))
    a=p.parse_args();build(a.output)

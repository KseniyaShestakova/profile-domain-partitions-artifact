"""Export the frozen synthetic benchmark as the standalone SKEW-1 dataset."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import platform
import shutil
import sys
import zipfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from run import generate,workload
from common import sql,OPS
import numpy as np
import duckdb


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write_json(path,value):path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
def write_csv(path,header,rows):
    with path.open('w',newline='') as stream:
        writer=csv.writer(stream,lineterminator='\n');writer.writerow(header);writer.writerows(rows)


GENERATOR=r'''"""Regenerate SKEW-1 into a new directory, reproducing the canonical CSVs."""
import argparse,csv,hashlib,json,shutil
from pathlib import Path
import numpy as np

def arrays(seed,strength,keys):
    rng=np.random.default_rng(seed)
    degree=24+np.floor(256/np.arange(1,keys+1)**.6).astype(int)
    cohort=rng.permutation(np.arange(keys)%8)
    ids=np.repeat(np.arange(keys),degree)
    result={}
    for table in ('r','s','t'):
        noise=rng.integers(0,8,len(ids))
        dependent=rng.random(len(ids))<strength
        attr=np.where(dependent,cohort[ids],noise)
        result[table]=np.column_stack((ids,attr)).astype('<i8')
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();source=Path(__file__).resolve().parent;target=args.output.resolve()
    if target==source or source in target.parents:parser.error('Output must be outside the source package')
    if target.exists():parser.error('Output already exists; use a fresh directory')
    manifest=json.loads((source/'manifest.json').read_text())
    shutil.copytree(source,target,ignore=shutil.ignore_patterns('r.csv','s.csv','t.csv','__pycache__','*.pyc'))
    for variant in manifest['variants']:
        for table,array in arrays(variant['seed'],variant['dependence'],manifest['join_keys']).items():
            expected=variant['tables'][table]
            assert hashlib.sha256(array.tobytes()).hexdigest()==expected['canonical_array_sha256']
            path=target/expected['path']
            with path.open('w',newline='') as stream:
                writer=csv.writer(stream,lineterminator='\n');writer.writerow(['k','cohort']);writer.writerows(array)
    for name,meta in manifest['files'].items():
        path=target/name
        assert path.stat().st_size==meta['bytes'],name
        assert hashlib.sha256(path.read_bytes()).hexdigest()==meta['sha256'],name
    print('Regenerated all 36 canonical CSV tables:',target)

if __name__=='__main__':main()
'''


VALIDATOR=r'''"""Validate SKEW-1 checksums, table structure and exact grouped-join answers."""
import argparse,csv,hashlib,json
from pathlib import Path
import numpy as np

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skip-truth',action='store_true',help='Skip SQL truth checks; still verify files and tables')
    parser.add_argument('--output',type=Path,help='Optional JSON audit outside the dataset directory')
    args=parser.parse_args();root=Path(__file__).resolve().parent
    manifest=json.loads((root/'manifest.json').read_text())
    for line in (root/'SHA256SUMS').read_text().splitlines():
        expected,name=line.split('  ',1)
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==expected,name
    for name,meta in manifest['files'].items():
        assert (root/name).stat().st_size==meta['bytes'],name
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==meta['sha256'],name
    if not args.skip_truth:import duckdb
    queries=json.loads((root/'workload.json').read_text())['queries']
    keys=manifest['join_keys'];degree=24+np.floor(256/np.arange(1,keys+1)**.6).astype(int)
    checked_tables=0;checked_answers=0;total_rows=0;zeros=0
    for variant in manifest['variants']:
        for table,meta in variant['tables'].items():
            data=np.loadtxt(root/meta['path'],delimiter=',',skiprows=1,dtype='<i8',ndmin=2)
            assert data.shape==(meta['rows'],2)
            assert hashlib.sha256(data.tobytes()).hexdigest()==meta['canonical_array_sha256']
            assert (data[:,0]>=0).all() and (data[:,0]<keys).all()
            assert (data[:,1]>=0).all() and (data[:,1]<8).all()
            np.testing.assert_array_equal(np.bincount(data[:,0],minlength=keys),degree)
            checked_tables+=1;total_rows+=len(data)
        truth={r['query_id']:int(r['truth']) for r in csv.DictReader((root/variant['truth_path']).open())}
        assert len(truth)==48
        if not args.skip_truth:
            with duckdb.connect() as db:
                db.execute('SET threads=1')
                for table,meta in variant['tables'].items():
                    path=str(root/meta['path']).replace("'","''")
                    db.execute(f"CREATE TABLE {table} AS SELECT CAST(k AS BIGINT) k, CAST(cohort AS BIGINT) cohort FROM read_csv_auto('{path}', header=true)")
                for query in queries:
                    grouped=[];terms=[]
                    for atom in query['atoms']:
                        table=atom['table'];assert table in ('r','s','t')
                        predicates=[]
                        for p in atom['predicates']:
                            assert p['column']=='cohort' and p['operator'] in ('=','>=','<')
                            predicates.append(f"cohort {p['operator']} {int(p['value'])}")
                        grouped.append(f"(SELECT k, COUNT(*) n FROM {table} WHERE {' AND '.join(predicates)} GROUP BY k) AS {table}")
                        terms.append(f'CAST({table}.n AS HUGEINT)')
                    statement='SELECT COALESCE(SUM('+'*'.join(terms)+'),0) FROM '+grouped[0]
                    statement+=''.join(' JOIN '+g+' USING(k)' for g in grouped[1:])
                    actual=int(db.execute(statement).fetchone()[0])
                    assert actual==truth[query['query_id']],(variant['id'],query['query_id'],actual,truth[query['query_id']])
                    checked_answers+=1;zeros+=actual==0
    assert checked_tables==36 and total_rows==2199420
    if not args.skip_truth:assert checked_answers==576 and zeros==48
    audit=dict(status='passed',dataset='SKEW-1',variants=12,tables=checked_tables,physical_rows=total_rows,
        exact_sql_answer_checks=checked_answers,zero_answers=zeros if checked_answers else None,
        manifest_sha256=hashlib.sha256((root/'manifest.json').read_bytes()).hexdigest())
    if args.output:
        target=args.output.resolve()
        if target==root or root in target.parents:parser.error('Write the audit outside the canonical dataset directory')
        target.write_text(json.dumps(audit,indent=2)+'\n')
    print(json.dumps(audit,indent=2))

if __name__=='__main__':main()
'''


def export(args):
    reference_path=HERE/'results_20261124/results.json';reference=json.loads(reference_path.read_text())
    destination=Path(args.output).resolve();destination.mkdir(parents=True,exist_ok=False)
    queries=[]
    for i,(family,q) in enumerate(workload()):
        atoms=[dict(table=t,join_column='k',predicates=[dict(column=c,operator=OPS[op],value=int(v)) for c,op,v in predicates])
               for t,_,_,predicates in q[0]]
        queries.append(dict(query_id=f'q{i+1:03d}',original_index=i,family=family,join_tables=len(atoms),sql=sql(q),atoms=atoms))
    write_json(destination/'workload.json',dict(dataset='SKEW-1',queries=queries))
    (destination/'queries.sql').write_text('\n\n'.join(f'-- {q["query_id"]}: {q["family"]}, {q["join_tables"]} tables\n{q["sql"]};' for q in queries)+'\n')
    schema='\n'.join(f'CREATE TABLE {t} (k BIGINT, cohort BIGINT);' for t in ('r','s','t'))+'\n'
    (destination/'schema.sql').write_text(schema)
    variants=[];all_queries=[]
    for case in reference['runs']:
        identifier=f'seed{case["seed"]}_rho{case["strength"]:g}'
        directory=destination/'variants'/identifier;directory.mkdir(parents=True)
        tables=generate(case['seed'],case['strength'],reference['configuration']['keys']);metadata={}
        for name,frame in tables.items():
            array=frame.to_numpy(dtype='<i8');array_sha=hashlib.sha256(array.tobytes()).hexdigest()
            assert array_sha==case['table_sha256'][name]
            path=directory/(name+'.csv');write_csv(path,['k','cohort'],array)
            metadata[name]=dict(path=str(path.relative_to(destination)),rows=len(frame),columns=2,
                distinct_join_keys=int(frame.k.nunique()),bytes=path.stat().st_size,canonical_array_sha256=array_sha)
        truth=[]
        for query,old in zip(queries,case['rows']):
            assert query['sql']==old['sql']
            truth.append([query['query_id'],old['truth']])
            all_queries.append([identifier,case['seed'],case['strength'],query['query_id'],query['family'],query['join_tables'],old['truth'],query['sql']])
        write_csv(directory/'truth.csv',['query_id','truth'],truth)
        load=schema+'\n'+''.join(f"COPY {name} FROM '{meta['path']}' (FORMAT CSV, HEADER TRUE);\n" for name,meta in metadata.items())
        (directory/'load.sql').write_text(load)
        variants.append(dict(id=identifier,seed=case['seed'],dependence=case['strength'],tables=metadata,
            total_rows=sum(m['rows'] for m in metadata.values()),queries=48,truth_path=str((directory/'truth.csv').relative_to(destination)),
            load_path=str((directory/'load.sql').relative_to(destination))))
    write_csv(destination/'query_instances.csv',['variant','seed','dependence','query_id','family','join_tables','truth','sql'],all_queries)
    (destination/'generate.py').write_text(GENERATOR)
    (destination/'validate.py').write_text(VALIDATOR)
    (destination/'requirements.txt').write_text(f'numpy=={np.__version__}\nduckdb=={duckdb.__version__}\n')
    (destination/'README.md').write_text('''# SKEW-1

SKEW-1 is the saved synthetic filter-induced join-key frequency-shift benchmark.
The CSV tables and SQL/truth pairs are exactly those used by the preceding
Frequency/Spectral/Serial V-optimal Block/CC and external-baseline experiments.

## Size and workload

| Logical table | Rows per database instance | Columns | Distinct join keys |
|---|---:|---:|---:|
| r | 61,095 | 2 | 2,048 |
| s | 61,095 | 2 | 2,048 |
| t | 61,095 | 2 | 2,048 |

Every table has integer columns `k` (repeated join key, 0–2047) and `cohort`
(numeric filter attribute, 0–7). There is no primary-key constraint on `k`.
Each database instance contains 183,285 rows across three tables.

The complete benchmark contains **12 database instances**: seeds 17, 29, 43,
crossed with dependence strengths 0, 0.5, 0.95, 1. All have the sizes above.
This package therefore stores **36 table CSVs and 2,199,420 physical rows**.
These are three logical tables repeated across 12 controlled variants, rather
than a single database with 36 relations.

There are **48 distinct SQL statements**, evaluated against every instance:
**576 query instances** in total. Each instance has 24 two-table and 24
three-table joins, and 16 queries from each family: aligned equalities,
disjoint equalities, and ranges. All joins use `k`. The same 48 statements
are reused across variants; they are not 576 distinct SQL strings.
There are 48 empty answers, all from disjoint queries at dependence 1.

## Files and loading

- `variants/seed17_rho0.95/r.csv` (and `s.csv`, `t.csv`): example table files.
  The other 11 directories use the same layout.
- `queries.sql`: the 48 statements, with stable q001–q048 identifiers.
- `workload.json`: SQL plus explicit atoms/predicates for independent checking.
- `variants/<variant>/truth.csv`: 48 exact cardinalities for that database.
- `query_instances.csv`: all 576 SQL/truth pairs with seed/strength/family.
- `variants/<variant>/load.sql`: DuckDB loading script, for an empty database.
- `manifest.json`: per-variant rows, sizes, paths, array hashes and file hashes.
- `SHA256SUMS`: checksums including the manifest.

Run from the **package root**, using a fresh DuckDB database for each variant:

```sh
duckdb skew1_seed17_rho095.duckdb < variants/seed17_rho0.95/load.sql
```

Queries containing `COUNT(*)` can have large intermediate joins. The validator
independently pushes exact grouped key counts below joins to check all answers
without materializing those intermediate rows. No samples or estimator model
files replace the full CSV tables.

## Generation

Key k appears `24 + floor(256 / (k+1)^0.6)` times in each table. These base
frequencies are identical in all tables and every variant. Keys are randomly
assigned to eight balanced hidden cohorts. Each row's observable cohort equals
its key's hidden cohort with probability rho, and is otherwise uniform on 0–7.
The hidden cohort assignment is shared across tables; row noise is independent.
Noise is drawn before the dependence mask, preserving the original RNG order.

Filtering on cohort g retains a key-k row with probability
`rho * indicator(hidden_cohort(k) == g) + (1-rho)/8`. At rho=0.95, matching
and nonmatching keys have survival probabilities 0.95625 and 0.00625 (153×).
Equality-filter selectivity is roughly 1/8 while normalized key frequencies
change substantially. At rho=0 there is no systematic correlation, although
finite per-key row counts produce realized noise. Range predicates select
adjacent cohort codes. This is a controlled favorable construction for
attribute-profile partitioning, not a general workload-superiority claim.

An auxiliary unique-key dictionary was supplied to some learned baseline
adapters as a lossless schema bridge. It is not a fourth logical SKEW-1 table
and is not required to execute the canonical queries.

## Verify or regenerate

The exported CSVs are canonical. Dependency versions are recorded in
`requirements.txt` and provenance. `generate.py` reproduces the exact data in
a fresh directory and checks canonical hashes; it needs NumPy. The full
validator additionally needs DuckDB.

```sh
python -m pip install -r requirements.txt
python validate.py
python generate.py --output /tmp/SKEW-1-rebuilt
python /tmp/SKEW-1-rebuilt/validate.py
```

Use `validate.py --skip-truth` for hashes/table checks only. The full validator
checks all 36 table hashes and per-key degrees, and all 576 SQL-grouped truths.
Generation and validation do not invoke estimator training or inference.
''')
    write_json(destination/'provenance.json',dict(dataset='SKEW-1',release='1.0',release_date='2026-11-26',
        source_reference=str(reference_path.relative_to(HERE.parent)),source_reference_sha256=sha(reference_path),
        original_generator='synthetic_filter_shift/run.py',original_generator_sha256=reference['generator_sha256'],
        exporter_sha256=sha(__file__),python=sys.version,numpy=np.__version__,duckdb=duckdb.__version__,platform=platform.platform(),
        identity='Every exported array hash and SQL/truth pair matches the frozen experiment reference.'))
    files={str(p.relative_to(destination)):dict(bytes=p.stat().st_size,sha256=sha(p)) for p in sorted(destination.rglob('*')) if p.is_file()}
    manifest=dict(name='SKEW-1',version='1.0',logical_tables=['r','s','t'],columns=dict(k='BIGINT',cohort='BIGINT'),
        join_keys=2048,filter_values=8,rows_per_table_per_variant=61095,rows_per_variant=183285,
        database_variants=12,physical_table_files=36,total_physical_rows=2199420,
        distinct_sql_statements=48,query_instances=576,zero_answer_instances=48,
        seeds=reference['configuration']['seeds'],dependence_levels=reference['configuration']['strengths'],
        variants=variants,files=files)
    write_json(destination/'manifest.json',manifest)
    (destination/'SHA256SUMS').write_text(''.join(f'{sha(p)}  {p.relative_to(destination)}\n' for p in sorted(destination.rglob('*')) if p.is_file()))
    archive=destination.with_suffix('.zip')
    assert not archive.exists()
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as bundle:
        for path in sorted(destination.rglob('*')):
            if path.is_file():bundle.write(path,arcname=str(Path(destination.name)/path.relative_to(destination)))
    Path(str(archive)+'.sha256').write_text(f'{sha(archive)}  {archive.name}\n')
    print('Saved',destination);print('Archive',archive,'bytes',archive.stat().st_size)
    print('CSV bytes per table',variants[0]['tables']['r']['bytes'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default=str(HERE.parent/'datasets/SKEW-1'))
    export(parser.parse_args())

"""Export the fixed seed17/rho0.95/beta0.5 configuration as SKEW.

Only copies and hashes existing evidence; does not run estimators or SQL.
"""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):path.write_text(json.dumps(value,indent=2)+'\n')


def main():
    source=ROOT/'datasets/SKEW-2';destination=ROOT/'datasets/SKEW'
    manifest=json.loads((source/'manifest.json').read_text())
    case=next(c for c in manifest['cases'] if (c['seed'],c['rho'],c['beta'])==(17,.95,.5))
    assert not destination.exists(),'Preserve an existing SKEW package; do not overwrite'
    destination.mkdir()
    tables={}
    for t,meta in case['tables'].items():
        original=source/meta['path'];target=destination/(t+'.csv');shutil.copy2(original,target)
        assert sha(original)==sha(target)
        with target.open() as f:
            reader=csv.reader(f);assert next(reader)==['k','cohort','active']
            assert sum(1 for _ in reader)==61095
        tables[t]=dict(meta,path=target.name,csv_sha256=sha(target))
    variant=source/'variants'/case['id']
    for name,original in [('truth.csv',variant/'truth.csv'),('schema.sql',source/'schema.sql'),
                          ('queries.sql',source/'queries.sql'),('source_generator.py',source/'generate.py'),
                          ('requirements.txt',source/'requirements.txt')]:
        shutil.copy2(original,destination/name)
    workload=json.loads((source/'workload.json').read_text());workload['dataset']='SKEW'
    save(destination/'workload.json',workload)
    assert len(workload['queries'])==len(case['rows'])==64
    with (destination/'truth.csv').open() as f:
        assert [(r['query_id'],int(r['truth'])) for r in csv.DictReader(f)]==[(r['query_id'],r['truth']) for r in case['rows']]
    with (destination/'query_instances.csv').open('w',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['dataset','seed','rho','beta','query_id','family','join_tables','truth','sql'])
        w.writerows(['SKEW',17,.95,.5,r['query_id'],r['family'],r['join_tables'],r['truth'],r['sql']] for r in case['rows'])
    (destination/'load.sql').write_text((source/'schema.sql').read_text()+'\n'+''.join(
        f"COPY {t} FROM '{t}.csv' (FORMAT CSV,HEADER TRUE);\n" for t in tables))
    save(destination/'manifest.json',dict(name='SKEW',version='1.0',seed=17,rho=.95,beta=.5,
        logical_tables=['r','s','t'],columns=['k','cohort','active'],keys=2048,cohorts=8,
        rows_per_table=61095,physical_rows=183285,queries=64,zero_truth_queries=case['zero_truth_queries'],
        tables=tables,rows=case['rows'],diagnostics=case['diagnostics'],
        provenance=dict(dataset='SKEW-2',configuration=case['id'],case=case['case'],
                        manifest_sha256=sha(source/'manifest.json'),generator_sha256=sha(source/'generate.py'),
                        query_sql_sha256=sha(source/'queries.sql'),truth_csv_sha256=sha(variant/'truth.csv')),
        validation=dict(status='passed',tables_byte_identical_to_source=True,rows_checked=183285,
                        queries_and_truths_identical_to_source=True,
                        exact_truth_validation='Inherited from independently SQL-validated SKEW-2 canonical data; no estimator rerun')))
    (destination/'generate.py').write_text('''"""Regenerate the fixed SKEW table CSVs and exact answers to a fresh directory."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import numpy as np
from source_generator import arrays, queries, factor

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False)
manifest=json.loads((Path(__file__).parent/'manifest.json').read_text())
tables,_=arrays(17,.95,.5)
def write(path,header,rows):
    with path.open('w',newline='') as f:
        w=csv.writer(f,lineterminator='\\n');w.writerow(header);w.writerows(rows)
for t,values in tables.items():
    path=a.output/(t+'.csv');write(path,['k','cohort','active'],values)
    assert hashlib.sha256(path.read_bytes()).hexdigest()==manifest['tables'][t]['csv_sha256']
rows=[]
for q,old in zip(queries(),manifest['rows']):
    factors=[factor(tables[atom['table']],atom['predicates']) for atom in q['atoms']]
    truth=int(np.prod(np.stack(factors),axis=0).sum());assert truth==old['truth']
    rows.append([q['query_id'],truth])
write(a.output/'truth.csv',['query_id','truth'],rows)
assert hashlib.sha256((a.output/'truth.csv').read_bytes()).hexdigest()==manifest['provenance']['truth_csv_sha256']
print('Regenerated SKEW: three byte-identical tables and all 64 exact answers')
''')
    (destination/'README.md').write_text('''# SKEW

SKEW is the fixed **seed=17, rho=0.95, beta=0.5** configuration of SKEW-2.
The original SKEW-2 package is retained unchanged.

- Three tables: `r`, `s`, `t`; **61,095 rows each**, **183,285 rows total**.
- Columns: integer `k`, `cohort`, `active`; 2,048 keys and eight cohorts.
- Independent per-table frequency-rank permutations. Each row uses its key's
  shared hidden cohort with probability 0.95, otherwise a random cohort.
- `active` is independently true per row with probability 0.5.
- **64 COUNT equijoin queries**: 16 aligned equalities, 16 different-cohort
  equalities, 16 aligned ranges, 16 different ranges. Each family has eight
  two-table and eight three-table joins. Every atom filters `active=1`.
- No empty answers in this configuration.

`r.csv`, `s.csv`, `t.csv` contain the full tables. `queries.sql` and
`workload.json` define the workload. `truth.csv` contains exact cardinalities;
`query_instances.csv` combines the SQL, parameters and answers.
`manifest.json` records provenance, table hashes and per-query information.

Load from this package directory into a fresh DuckDB database:

```sh
duckdb skew.duckdb < load.sql
```

The tables, query SQL and exact answers are copied from the canonical SKEW-2
configuration and verified against it. Its exact answers were independently
checked by SQL joins of grouped key counts. Saving this package does not
rerun estimators or alter previous benchmark results.

To regenerate the three table CSVs and exact answers into a fresh directory:

```sh
python generate.py --output /tmp/SKEW-rebuilt
```

The generator needs NumPy; versions used originally are in `requirements.txt`.
`source_generator.py` preserves the original SKEW-2 generator, while
`generate.py` selects only SKEW's fixed configuration. `SHA256SUMS` covers
all package files. A unique-key dictionary used by some estimation adapters
is auxiliary metadata, not a fourth logical dataset table.
''')
    files=[p for p in sorted(destination.rglob('*')) if p.is_file()]
    (destination/'SHA256SUMS').write_text(''.join(f'{sha(p)}  {p.relative_to(destination)}\n' for p in files))
    archive=destination.with_suffix('.zip')
    assert not archive.exists()
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for p in sorted(destination.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(destination.parent))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for entry in z.infolist():assert hashlib.sha256(z.read(entry)).hexdigest()==sha(destination.parent/entry.filename)
    validation=dict(status='passed',dataset='SKEW',source_configuration=case['id'],
        tables=3,physical_rows=183285,queries=64,tables_and_truths_identical_to_source=True,
        exact_sql_checks_inherited_from_source=64,archive_integrity='passed',
        manifest_sha256=sha(destination/'manifest.json'),archive_sha256=sha(archive),archive_bytes=archive.stat().st_size)
    save(destination.parent/'SKEW.validation.json',validation)
    (destination.parent/'SKEW.zip.sha256').write_text(f'{sha(archive)}  SKEW.zip\n')
    print(json.dumps(validation,indent=2))


if __name__=='__main__':main()

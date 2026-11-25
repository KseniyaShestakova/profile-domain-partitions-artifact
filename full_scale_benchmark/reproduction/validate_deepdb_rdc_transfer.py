"""Audit new RDC source fidelity, COUNT populations, and SQL transport after runs."""
import argparse,hashlib,io,json,pickle,sys,tarfile,subprocess
from pathlib import Path
from original_transfer import ROOT,Transport
from adapters.learned import Names
from compact_sampling_states import parse_saved_sql


def main():
    p=argparse.ArgumentParser();p.add_argument('result',type=Path);a=p.parse_args()
    d=json.loads(a.result.read_text());root=a.result.parent
    pin=json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())['DeepDB']
    archive=subprocess.check_output(['git','-C',str(ROOT/pin['path']),'archive',pin['commit']])
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        expected={m.name:tar.extractfile(m).read() for m in tar if m.isfile() and m.name.endswith('.py')}
    sources=sorted(root.rglob('source_provenance.json'));assert sources
    evidence=[];wrappers=[];all_roles={}
    import duckdb
    for source in sources:
        part=source.parent;changes=[]
        for name,content in expected.items():
            actual=(part/'source'/name).read_bytes()
            if actual!=content:
                assert name=='data_preparation/join_data_preparation.py',name
                patched=content
                for key in ('left_attribute','right_attribute'):
                    patched=patched.replace(('df_samples.merge(next_table_data, right_index=True, left_on='+key+')').encode(),('df_samples.rename_axis(None).merge(next_table_data, right_index=True, left_on='+key+')').encode())
                assert actual==patched;changes.append(name)
        if d.get('status')=='resource_limit':
            evidence.append(dict(component=str(part),upstream_python_files=len(expected),compatibility_only_files=changes,stored_inner_populations_verified=0))
            continue
        sys.path.insert(0,str(part/'source'))
        from ensemble_compilation.spn_ensemble import read_ensemble
        model=read_ensemble(str(part/'models/ensemble_join_3_budget_5_10000000.pkl'),build_reverse_dict=True)
        logs=[json.loads(s) for s in (part/'training_counts.jsonl').read_text().splitlines()]
        counts={frozenset(r['sql'].split(' FROM ')[1].split(' WHERE ')[0].split(', ')):r['count'] for r in logs}
        for spn in model.spns:assert spn.full_join_size==counts[frozenset(spn.table_set)]
        transport=json.loads((part/'transport.json').read_text())
        wrapper=Transport();wrapper.names=Names.__new__(Names);wrapper.names.tables=transport['tables'];wrapper.names.columns=transport['columns'];wrapper.parents={};wrapper.invalid_parents=set()
        reverse={(v,transport['columns'][t][c]):(t,c) for t,v in transport['tables'].items() for c in transport['columns'][t]}
        for rel in transport['integrity']:
            child,parent=tuple(rel['child']),tuple(rel['parent']);wrapper.parents[child]=parent;wrapper.parents[parent]=parent
            if rel['missing']:wrapper.invalid_parents.add(child)
            key=str(reverse[parent]);all_roles.setdefault(key,[])
            for role in (reverse[child],reverse[parent]):
                if role not in all_roles[key]:all_roles[key].append(role)
        db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='4GB'")
        for table in model.schema_graph.tables:
            cols={c:'DOUBLE' for c in table.attributes}
            db.execute('CREATE TABLE '+table.table_name+' AS SELECT * FROM read_csv(?,header=false,columns=?)',[table.csv_file_location,cols])
        wrappers.append((set(transport['tables']),wrapper,db))
        evidence.append(dict(component=str(part),upstream_python_files=len(expected),compatibility_only_files=changes,stored_inner_populations_verified=len(model.spns)))
    checked=[]
    try:
        for row in d['rows']:
            q=parse_saved_sql(row['sql'],all_roles);tables={atom[0] for atom in q[0]}
            members,wrapper,db=next(x for x in wrappers if tables<=x[0])
            try:statement=wrapper.statement(q)
            except NotImplementedError:
                assert row.get('estimate') is None
                continue
            actual=int(db.execute(statement).fetchone()[0]);assert actual==row['truth'],(row['index'],actual,row['truth'])
            checked.append(row['index'])
    finally:
        for _,_,db in wrappers:db.close()
    report=dict(source_result_sha256=hashlib.sha256(a.result.read_bytes()).hexdigest(),components=evidence,
        original_sql_transport_queries_verified=checked,normalization='Original inner COUNT retained; no outer-normalization repair',upstream_commit=pin['commit'])
    (root/'original_validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(d['dataset'],len(checked),'SQL truth checks',flush=True)
if __name__=='__main__':
    try:main()
    finally:
        from upstream_cleanup import close_training_pools
        close_training_pools()

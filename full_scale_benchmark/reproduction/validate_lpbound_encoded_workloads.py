"""Audit selected encoded workloads, including TPC-DS, with independent counts.

The earlier three-workload validator remains frozen with its evidence inventory.
This general entry point reuses the same semantic checks for requested workloads.
"""
import argparse
import hashlib
import json
from pathlib import Path
import pickle
import subprocess
import sys
import numpy as np
import duckdb
from repro_paths import ROOT, artifact_path, configure, location, portable_path
from lpbound_numeric_encoding import RankEncoding


def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    configure()
    counts=dict(financial=106,**{'tpch_0.01':53,'tpch_0.1':53},tpcds=120)
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--datasets',nargs='+',choices=list(counts),required=True);args=parser.parse_args()
    sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
    from common import full,sql,OPS,subset
    from adapters.learned import Names
    from optimizer import connected
    pin=json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())['LpBound'];vendor=ROOT/pin['path']
    assert subprocess.check_output(['git','-C',str(vendor),'rev-parse','HEAD'],text=True).strip()==pin['commit']
    assert not subprocess.check_output(['git','-C',str(vendor),'diff',pin['commit'],'--','src'])
    tracked=subprocess.check_output(['git','-C',str(vendor),'ls-tree','-r','--name-only',pin['commit'],'src'],text=True).splitlines()
    tracked=[f for f in tracked if f.endswith('.py')]
    selected=json.loads(location('selected_sources').read_text());report=dict(status='passed',upstream_commit=pin['commit'],datasets={})
    for ds in args.datasets:
        n=counts[ds]
        path=args.run/ds/'lpbound/result.json';folder=path.parent;d=json.loads(path.read_text())
        assert d['status']=='complete' and len(d['rows'])==d['total_query_count']==n
        assert d['configuration']['query_timeout']==60 and d['metrics']['numeric_encoding']=='rank'
        provenance=json.loads((folder/'lpbound_source_provenance.json').read_text());assert not provenance['algorithm_patches']
        for name in tracked:
            assert provenance['files'][name]==digest(vendor/name)
            assert (vendor/name).read_bytes()==subprocess.check_output(['git','-C',str(vendor),'show',pin['commit']+':'+name])
        tables,domains,queries,compiled,*_=full.bench.study.load(ds)
        names=Names(tables);named,named_domains=names.data(tables,domains)
        encoding=pickle.loads((folder/'numeric_encoding.pkl').read_bytes())
        saved_tables,saved_domains,policy=pickle.loads((folder/'worker_input.pkl').read_bytes());assert policy=='rank'
        for table in tables:assert tables[table].equals(saved_tables[table])
        for members in named_domains.values():assert len({encoding.columns[tuple(r)] for r in members})==1
        groups={}
        for role,group in encoding.columns.items():groups.setdefault(group,[]).append(role)
        for group,roles in groups.items():
            expected=np.unique(np.concatenate([named[t][c].dropna().to_numpy(dtype=float) for t,c in roles]))
            np.testing.assert_array_equal(encoding.dictionaries[group],expected)
        encoded=duckdb.connect(str(folder/'build_only.duckdb'),read_only=True);encoded.execute('SET threads=1')
        raw=duckdb.connect();raw.execute('SET threads=1')
        cells=0;nulls=0
        for table,frame in named.items():
            raw.register('frame',frame);raw.execute('CREATE TABLE '+table+' AS SELECT * FROM frame');raw.unregister('frame')
            actual=encoded.execute('SELECT * FROM '+table+' ORDER BY rowid').fetchdf()
            assert list(actual.columns)==list(frame.columns) and len(actual)==len(frame)
            for column in frame:
                values=frame[column];codes=actual[column];valid=values.notna().to_numpy();assert np.array_equal(valid,codes.notna().to_numpy())
                indices=np.searchsorted(encoding.values(table,column),values[valid].to_numpy(dtype=float))
                np.testing.assert_array_equal(codes[valid].to_numpy(dtype=np.int64),2*(indices+1))
                cells+=len(values);nulls+=int((~valid).sum())
        schema=json.loads((folder/'schemas/supplied_schema.json').read_text())
        assert all(t=='int' for columns in schema['relations'].values() for t in columns.values())
        cc_meta=selected[ds]['sources']['conditional'];cc_path=artifact_path(cc_meta['source']);assert digest(cc_path)==cc_meta['sha256']
        reference={r['index']:r for r in json.loads(cc_path.read_text())['rows']}
        checked={};predicate_checks=0;sql_checks=0;execution_samples=0
        for row,query in zip(d['rows'],compiled):
            assert (row['sql'],row['truth'])==(sql(query),queries[row['index']]['truth'])==(reference[row['index']]['sql'],reference[row['index']]['truth'])
            assert row['estimate'] is not None and row['error'] is None and len(row['estimation_timings'])==3
            assert len(row['end_to_end'])==3
            for e in row['end_to_end']:assert e['status']=='ok' and not e['unsupported_subplans'];execution_samples+=1
            mapped=names.query(query)
            for table,_,_,predicates in mapped[0]:
                for column,op,value in predicates:
                    x=named[table][column];v=x.notna().to_numpy();values=x[v].to_numpy(dtype=float)
                    codes=2*(np.searchsorted(encoding.values(table,column),values)+1)
                    np.testing.assert_array_equal(op(values,float(value)),op(codes,encoding.literal(table,column,value)))
                    predicate_checks+=1
            for mask in range(1,1<<len(mapped[0])):
                if not connected(mapped,mask):continue
                sub=subset(mapped,mask);canonical=sql(sub);transport=encoding.statement(sub,OPS)
                if canonical not in checked:
                    a=raw.execute(canonical).fetchone()[0];b=encoded.execute(transport).fetchone()[0]
                    assert a==b,(ds,row['index'],mask,a,b)
                    checked[canonical]=a;sql_checks+=1
                if mask==(1<<len(mapped[0]))-1:assert checked[canonical]==row['truth']
        raw.close();encoded.close()
        state=[folder/'lpdata/duckdb/supplied_duckdb.db',folder/'schemas/supplied_schema.json',folder/'transport.json',folder/'base_counts.json',folder/'numeric_encoding.pkl']
        assert sum(p.stat().st_size for p in state)==d['metrics']['serialized_state_bytes']
        report['datasets'][ds]=dict(source=portable_path(path),sha256=digest(path),queries=n,complete_ce_and_e2e_queries=n,
            unchanged_upstream_python_files=len(tracked),all_cells_and_nulls_verified=cells,null_cells=nulls,
            predicate_masks_verified=predicate_checks,unique_connected_subquery_counts_verified=sql_checks,
            execution_samples=execution_samples,execution_limit_seconds=60,unsupported_subplans=0,
            state_files={portable_path(p):dict(bytes=p.stat().st_size,sha256=digest(p)) for p in state})
        print(ds,sql_checks,'connected subquery counts verified',flush=True)
    (args.run/'encoding_validation.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

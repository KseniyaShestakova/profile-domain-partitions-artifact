"""Audit supplied PRICE metadata, original source, workload identity and censoring."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import pickle
import subprocess
import sys
from repro_paths import ROOT, artifact_path, configure, location, portable_path
from price_policy import query_times, latency_quantiles
from price_transfer_metadata import metadata_for


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    configure()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path,required=True)
    args=p.parse_args()
    sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
    from price_common_subset import fingerprint
    import sqlglot
    from sqlglot import exp
    selected=json.loads(location('selected_sources').read_text())
    pin=json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())['PRICE']
    vendor=ROOT/pin['path']
    assert subprocess.check_output(['git','-C',str(vendor),'rev-parse','HEAD'],text=True).strip()==pin['commit']
    assert not subprocess.check_output(['git','-C',str(vendor),'diff',pin['commit'],'--','setup','model','utils','results/model_params.pth'])
    report=dict(status='passed',upstream_commit=pin['commit'],timeout_seconds=300,timeout_retries=False,datasets={})
    for ds,n in [('financial',106),('tpch_0.01',53),('tpch_0.1',53)]:
        path=args.run/ds/'price/result.json';d=json.loads(path.read_text());source=path.parent/'original_source'
        assert d['track']=='original_shared_duckdb' and d['configuration']['query_timeout']==300
        assert len(d['rows'])==d['total_query_count']==n
        name='financial' if ds=='financial' else 'tpc_h'
        stats=source/'datas/statistics/test'/name
        published=pickle.loads((vendor/'datas/statistics/pretrain'/name/'abbrev_col_type.pkl').read_bytes())
        expected,_=metadata_for(d['source_columns'],published,ds)
        assert pickle.loads((stats/'abbrev_col_type.pkl').read_bytes())==expected
        hist=pickle.loads((stats/'histogram40.pkl').read_bytes())
        for alias,types in expected['col_type'].items():assert set(types['ctn'])==set(hist[alias]),alias
        checked=[]
        for folder in ['setup','model','utils']:
            for file in (vendor/folder).rglob('*.py'):
                rel=file.relative_to(vendor);assert (source/rel).read_bytes()==file.read_bytes(),rel;checked.append(str(rel))
        for file,info in d['metrics']['state_files'].items():
            state=artifact_path(file);assert digest(state)==info['sha256'] and state.stat().st_size==info['bytes']
        assert d['metrics']['serialized_state_bytes']==sum(i['bytes'] for i in d['metrics']['state_files'].values())
        cc_meta=selected[ds]['sources']['conditional'];cc_path=artifact_path(cc_meta['source']);assert digest(cc_path)==cc_meta['sha256']
        ref={r['index']:r for r in json.loads(cc_path.read_text())['rows']}
        failures=[];censored=[];unsupported=0;status_counts=Counter()
        for row in d['rows']:
            assert (row['sql'],row['truth'])==(ref[row['index']]['sql'],ref[row['index']]['truth'])
            tree=sqlglot.parse_one(row['sql']);aliases={t.alias_or_name.lower():t.name.lower() for t in tree.find_all(exp.Table)}
            if ds=='financial':
                for col in tree.find_all(exp.Column):
                    if aliases[col.table.lower()]=='district' and col.name.lower()=='a1':col.set('this',exp.to_identifier('district_id'))
                for table in tree.find_all(exp.Table):
                    if table.name.lower()=='orders':table.set('this',exp.to_identifier('order1'))
            assert fingerprint(tree.sql())==fingerprint(row['feature_sql']),(ds,row['index'],'SQL transport')
            if row.get('estimate') is None:
                assert 'KeyError' not in row['error'],(ds,row['index'],'Missing metadata remains')
                assert 'AssertionError' in row['error'] and 'features_tool.py' in row['error']
                failures.append(dict(index=row['index'],reason=row['error'].strip().splitlines()[-1]))
                continue
            assert row['error'] is None and len(row['estimation_timings'])==3
            q=max(max(row['estimate'],1)/max(row['truth'],1),max(row['truth'],1)/max(row['estimate'],1))
            assert math.isclose(q,row['qerror'],rel_tol=1e-12)
            samples=row['end_to_end'];assert samples
            for execution in samples:
                status_counts[execution['status']]+=1
                unsupported+=len(execution.get('unsupported_subplans',[]))
            if samples[-1]['status']=='timeout':
                assert len(samples)<=3 and samples[-1]['censored'] and samples[-1]['timeout_seconds']==300
                assert all(e['status']=='ok' for e in samples[:-1]);censored.append(row['index'])
            else:assert len(samples)==3 and all(e['status']=='ok' for e in samples),(ds,row['index'])
        times=query_times(d)
        assert [f['index'] for f in failures]==([] if ds=='financial' else [24,48,52]),(ds,failures)
        assert d['status']==('partial_failures' if failures else 'complete')
        assert unsupported==0
        report['datasets'][ds]=dict(source=portable_path(path),sha256=digest(path),queries=n,ce_coverage=n-len(failures),e2e_coverage=len(times),
            unchanged_upstream_python_files=len(checked),canonical_metadata_and_histograms_verified=True,all_sql_truth_pairs_verified=True,
            original_feature_failures=failures,execution_status_counts=dict(status_counts),censored_indices=censored,
            latency_quantiles_seconds=latency_quantiles(times,censored),unsupported_subplans=unsupported)
    (args.run/'transfer_validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()

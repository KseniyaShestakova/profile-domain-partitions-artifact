"""Compare preserved STATS runs without altering measurement artifacts."""
import hashlib
import json
from pathlib import Path
import statistics

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'full_scale_benchmark/results'
CURRENT=BASE/'native_duckdb_stats_pkfk_warmed_20261127'
OUT=BASE/'duckdb_stats_gap_diagnostic_20261127'

def normalized(x):
    if isinstance(x,dict):return {k:normalized(v) for k,v in x.items() if k!='Estimated Cardinality'}
    if isinstance(x,list):return [normalized(v) for v in x]
    return x

def read(path):
    data=json.loads(path.read_text())
    return {r['index']:r for r in data['rows'] if len(r['end_to_end'])==3 and all(t['status']=='ok' for t in r['end_to_end'])}

def med(row,key='execution_seconds'):
    return statistics.median(t[key] for t in row['end_to_end'])

def profile_signature(node):
    return dict(name=node.get('operator_name'),extra=normalized(node.get('extra_info',{})),
        rows=node.get('operator_cardinality'),scanned=node.get('operator_rows_scanned'),
        children=[profile_signature(c) for c in node.get('children',[])])

def main():
    assert json.loads((CURRENT/'campaign.json').read_text())['status']=='complete'
    OUT.mkdir(exist_ok=True)
    files={}
    cohorts={}
    for cohort in ('warmed','historical'):
        cohorts[cohort]={}
        for method in ('conditional','postgres','factorjoin'):
            f=CURRENT/method/'result.json' if cohort=='warmed' else BASE/'native_duckdb_indexed_20261126/pk_fk/stats'/('factorjoin_stats100' if method=='factorjoin' else method)/'result.json'
            files[str(f)]=hashlib.sha256(f.read_bytes()).hexdigest()
            cohorts[cohort][method]=read(f)
    result={'source_hashes':files,'cohorts':{},'changes':{}}
    for cohort,data in cohorts.items():
        comparisons={}
        for method in ('postgres','factorjoin'):
            ids=sorted(data['conditional'].keys()&data[method].keys())
            rows=[]
            for i in ids:
                a,b=data['conditional'][i],data[method][i]
                item=dict(index=i,cc_execution=med(a),other_execution=med(b),execution_gap=med(a)-med(b),
                    cc_e2e=med(a,'total_seconds'),other_e2e=med(b,'total_seconds'),
                    same_visible_plan=normalized(a['end_to_end'][0]['physical_plan'])==normalized(b['end_to_end'][0]['physical_plan']))
                if cohort=='warmed':
                    pa=json.loads(Path(a['warmups'][0]['actual_profile']).read_text())
                    pb=json.loads(Path(b['warmups'][0]['actual_profile']).read_text())
                    item['same_executed_operator_rows_scans_and_properties']=profile_signature(pa)==profile_signature(pb)
                    item['spill_bytes']=[pa['system_peak_temp_dir_size'],pb['system_peak_temp_dir_size']]
                rows.append(item)
            totals={k:sum(r[k] for r in rows) for k in ('cc_execution','other_execution','cc_e2e','other_e2e')}
            totals.update(cc_execution_advantage=totals['other_execution']/totals['cc_execution'],
                cc_e2e_advantage=totals['other_e2e']/totals['cc_e2e'])
            comparisons[method]=dict(matched=len(ids),totals=totals,
                same_plan_queries=sum(r['same_visible_plan'] for r in rows),
                same_plan_execution_gap=sum(r['execution_gap'] for r in rows if r['same_visible_plan']),
                different_plan_execution_gap=sum(r['execution_gap'] for r in rows if not r['same_visible_plan']),
                largest_losses=sorted(rows,key=lambda r:r['execution_gap'],reverse=True)[:10],
                largest_gains=sorted(rows,key=lambda r:r['execution_gap'])[:10],queries=rows)
        result['cohorts'][cohort]=comparisons
    for method in ('conditional','postgres','factorjoin'):
        a,b=cohorts['historical'][method],cohorts['warmed'][method]
        ids=sorted(a.keys()&b.keys())
        result['changes'][method]=dict(matched=len(ids),
            changed_estimate_maps=[i for i in ids if a[i]['end_to_end'][0]['injected_estimates']!=b[i]['end_to_end'][0]['injected_estimates']],
            changed_visible_plans=[i for i in ids if normalized(a[i]['end_to_end'][0]['physical_plan'])!=normalized(b[i]['end_to_end'][0]['physical_plan'])],
            queries={str(i):dict(old_execution=med(a[i]),new_execution=med(b[i]),
                old_samples=[t['execution_seconds'] for t in a[i]['end_to_end']],
                new_samples=[t['execution_seconds'] for t in b[i]['end_to_end']]) for i in ids})
    (OUT/'gap_analysis.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({c:{m:{k:v for k,v in d.items() if k not in ('queries','largest_losses','largest_gains')} for m,d in a.items()} for c,a in result['cohorts'].items()},indent=2))
    print('changes',json.dumps({m:{k:v for k,v in d.items() if k!='queries'} for m,d in result['changes'].items()}))

if __name__=='__main__':main()

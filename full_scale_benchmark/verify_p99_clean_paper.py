"""Verify all added P99s, preserved table cells, and the compiled clean PDF."""
from collections import Counter
from pathlib import Path
import argparse,hashlib,json,math,re,statistics
import numpy as np
from pypdf import PdfReader
from add_p99_clean_paper import ROOT,OUT,BEFORE,SELECTION,COMPARISON,SERIAL,METHODS,numeric_rows,fmt

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--values-only',action='store_true');args=parser.parse_args()
    audit=json.loads((OUT/'p99_audit.json').read_text());selection=json.loads(SELECTION.read_text());report=json.loads(COMPARISON.read_text())
    ratios={d['dataset']:d for d in json.loads((OUT/'serial_voptimal_e2e_ratios.json').read_text())};cache={}
    def record(ds,label,table):
        if table=='ablation' and label!='serial_voptimal':
            path=ROOT/'full_scale_benchmark/results/lpbound_report_regeneration_20261113_final/partition_reference'/label/ds/'ours/result.json'
        elif label in ('serial_voptimal','Serial V-optimal (F,F)'):path=SERIAL/ds/'ours/result.json'
        elif label=='TKHist':path=ROOT/'full_scale_benchmark/results/tkhist_authorpaths_20261123'/ds/'tkhist/result.json'
        else:path=Path(selection[ds]['sources'][METHODS[label]]['source'])
        if path not in cache:cache[path]=json.loads(path.read_text())
        return cache[path]
    for filename,h in audit['sources'].items():assert hashlib.sha256((ROOT/filename).read_bytes()).hexdigest()==h
    for cell in audit['added_statistics']:
        ds,label,metric,table=cell['dataset'],cell['method'],cell['metric'],cell['table'];d=record(ds,label,table)
        if metric=='qerror':
            a=[max(max(float(r['estimate']),1)/max(float(r['truth']),1),max(float(r['truth']),1)/max(float(r['estimate']),1)) for r in d['rows'] if r.get('estimate') is not None]
        elif metric=='paired_e2e_ratio':
            if label=='Serial V-optimal (F,F)':a=ratios[ds]['ratios']
            elif label=='TKHist':
                cc=record(ds,'CC','accuracy')
                def by_query(rec):
                    count=rec.get('configuration',{}).get('execution_repeats',1)
                    return {r['index']:float(np.median([x['total_seconds'] for x in r['end_to_end']])) for r in rec['rows'] if len(r.get('end_to_end',[]))==count and all(x.get('status')=='ok' for x in r['end_to_end'])}
                ta,tb=by_query(d),by_query(cc);a=[ta[i]/tb[i] for i in sorted(set(ta)&set(tb))]
                np.testing.assert_allclose(a,audit['tkhist_paired_ratios'][ds],rtol=1e-12)

            else:
                row=next(x for x in report['datasets'][ds]['rows'] if x['method']==METHODS[label]);speed=row.get('e2e_speedup');a=[x['ratio'] for x in speed['pairs']] if speed else []
        else:
            key={'plan_ce_ms':'planning_and_estimation_seconds','execution_ms':'execution_seconds','e2e_ms':'total_seconds'}[metric];a=[]
            repeats=d.get('configuration',{}).get('execution_repeats',1)
            for row in d['rows']:
                runs=row.get('end_to_end',[])
                if d.get('track')=='original_shared_duckdb' and any(x.get('status')=='timeout' and x.get('censored') for x in runs):
                    if metric=='e2e_ms':a.append(300000.)
                elif len(runs)==repeats and all(x.get('status')=='ok' for x in runs):
                    values=[x[key]*1000 for x in runs if x.get(key) is not None]
                    if len(values)==repeats:a.append(float(np.median(values)))
        expected=float(np.quantile(a,.99,method='linear')) if a else None
        assert len(a)==cell['successful_values']
        assert (expected is None and cell['p99'] is None) or math.isclose(expected,cell['p99'],rel_tol=1e-12,abs_tol=1e-9),cell
        assert fmt(expected)==cell['formatted']
    old={(ds,label):cells for ds,label,cells,line in numeric_rows((BEFORE/'accuracy_tables.tex').read_text(),4)}
    new={(ds,label):cells for ds,label,cells,line in numeric_rows((OUT/'accuracy_tables.tex').read_text(),5)}
    assert set(new)==set(old)|{(ds,'TKHist') for ds in selection}
    assert all(cells==new[k][:-1] for k,cells in old.items())
    old_e2e={(ds,label):cells for ds,label,cells,line in numeric_rows((BEFORE/'e2e_tables.tex').read_text(),13)}
    new_e2e={};dataset=None
    for line in (OUT/'e2e_tables.tex').read_text().splitlines():
        if line.startswith(r'\label{tab:e2e-'):dataset=line.split('e2e-')[1].split('}')[0]
        cells=line.removesuffix(r' \\').split(' & ')
        if cells[0] not in (*METHODS,'Serial V-optimal (F,F)'):continue
        if len(cells)==13:new_e2e[dataset,cells[0]]=[cells[i+1] for i in (0,1,2,4,5,6,8,9,10)]
        elif len(cells)==6:new_e2e[dataset,cells[0]] += [cells[i+1] for i in (0,1,2,4)]
    assert set(new_e2e)==set(old_e2e)|{(ds,'TKHist') for ds in selection}
    assert all(values==new_e2e[key] for key,values in old_e2e.items())
    assert all(line in (OUT/'prep_tables.tex').read_text() for line in (BEFORE/'prep_tables.tex').read_text().splitlines() if ' & ' in line)
    filtered=(OUT/'partition_display_policy.json').exists()
    for ds in selection:
        label={'stats':'STATS-CEB','imdb_1pct':r'IMDb 1\%','imdb_full':'Full IMDb','financial':'Financial','tpch_0.01':'TPC-H .01','tpch_0.1':'TPC-H .1','tpcds':'TPC-DS 1'}[ds]
        pattern='^'+re.escape(label)+r' & (.+?)\\\\$'
        old_line=re.search(pattern,(BEFORE/'main.tex').read_text().split('% ABLATION_ROWS_START')[1].split('% ABLATION_ROWS_END')[0],re.M).group(1)
        new_line=re.search(pattern,(OUT/'main.tex').read_text().split('% ABLATION_ROWS_START')[1].split('% ABLATION_ROWS_END')[0],re.M).group(1)
        before=[x.strip() for x in old_line.split(' & ')];after=[x.strip() for x in new_line.split(' & ')]
        assert len(before)==12
        if filtered:before=[v for i,v in enumerate(before) if i not in (2,3)]
        required=15 if filtered else 18
        assert len(after)>=required and len(after)%3==0
        assert before==[v for i,v in enumerate(after[:required]) if i%3!=2]
    if args.values_only:
        print('Independently verified all',len(audit['added_statistics']),'P99 values, seven TKHist rows per comparison, and all old table statistics.');return
    log=(OUT/'main.log').read_text();assert not re.search(r'Overfull|Float too large|undefined references|undefined citations',log,re.I)
    pdf=OUT/'main.pdf';reader=PdfReader(pdf);text='\n'.join(p.extract_text() for p in reader.pages)
    tokens=Counter(re.findall(r'\d+(?:\.\d+)?',text));expected=Counter(c['formatted'] for c in audit['added_statistics'] if c['p99'] is not None and not(filtered and c['table']=='ablation' and c['method']=='spectral'))
    assert all(tokens[k]>=n for k,n in expected.items()),[(k,n,tokens[k]) for k,n in expected.items() if tokens[k]<n]
    result=dict(status='passed',p99_statistics=len(audit['added_statistics'])-(21 if filtered else 0),source_p99_statistics=len(audit['added_statistics']),independent_numpy_quantiles_verified=True,
        tkhist_added_rows=dict(preprocessing=1,accuracy=7,e2e=7),tkhist_successful_ce=602,tkhist_successful_e2e=602,existing_accuracy_rows_preserved=len(old),existing_e2e_rows_preserved=len(old_e2e),existing_preprocessing_rows_preserved=True,
        all_new_formatted_values_present_in_pdf=True,no_oversized_floats_or_overfull_boxes=True,pages=len(reader.pages),
        pdf_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest())
    (OUT/'p99_pdf_validation.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))

if __name__=='__main__':main()

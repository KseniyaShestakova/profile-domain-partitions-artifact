"""Isolated causal diagnostics; never edits/promotes the published TKHist run.

Variants are interventions, not new timed TKHist baseline measurements. The
year-weighted intervention uses unfiltered FK frequencies and dimension values,
not filtered join answers or answer-label tuning.
"""
import os
for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[key]='1'
import argparse,copy,hashlib,json,math,pickle,statistics,sys,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'full_scale_benchmark'),str(ROOT)]
from common import full,sql,qerror
from adapters.tkhist import imports,save_json
import duckdb,numpy as np,pandas as pd
from tpcds_study import run as ds

PUBLISHED=ROOT/'full_scale_benchmark/results/tkhist_authorpaths_20261123'
PRIMARY={'item':'i_item_sk','customer':'c_customer_sk','date_dim':'d_date_sk','store':'s_store_sk'}

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def quantiles(values):return [float(np.quantile(values,p)) for p in (.5,.95)]

def repaired_fit(data,bins,k=10):
    """Same top-k/count definitions, one container per actual interval."""
    from joins.histograms.histograms import UpperBoundHistogramTopK
    histogram=UpperBoundHistogramTopK(k);column=data.columns[0]
    containers=[];counts=[];ndvs=[]
    groups=data.groupby(pd.cut(data[column],bins,include_lowest=True),observed=False)
    for interval,frame in groups:
        frequencies=frame[column].value_counts()
        counts.append(float(frequencies.sum()));ndvs.append(float(len(frequencies)))
        containers.append({value:int(count) for value,count in frequencies.head(k).items() if count>1})
    histogram.counts=np.array(counts);histogram.unique_counts=np.array(ndvs)
    histogram.top_k_container=containers
    histogram.counts_top_k=np.array([sum(d.values()) for d in containers],dtype=float)
    histogram.unique_counts_top_k=np.array([len(d) for d in containers],dtype=float)
    histogram.counts_no_top_k=histogram.counts-histogram.counts_top_k
    histogram.unique_counts_no_top_k=histogram.unique_counts-histogram.unique_counts_top_k
    from joins.tools import division
    histogram.background_frequency=division(histogram.counts_no_top_k,histogram.unique_counts_no_top_k)
    assert len(containers)==len(bins)-1
    assert np.all(histogram.counts_no_top_k>=0) and np.all(histogram.unique_counts_no_top_k>=0)
    assert histogram.counts.sum()==data[column].notna().sum()
    for index,container in enumerate(containers):
        for value in container:
            assert pd.cut(pd.Series([value]),bins,include_lowest=True).cat.codes.iloc[0]==index
    return histogram

def fit_tests():
    from joins.histograms.histograms import UpperBoundHistogramTopK
    sparse=pd.DataFrame({'key':np.repeat(np.arange(1,7),np.arange(2,8))})
    edges=np.linspace(1,12,200);old=UpperBoundHistogramTopK(10)
    try:old.fit(sparse,['key'],edges)
    except ValueError as error:failure=repr(error)
    else:raise AssertionError('Expected original low-NDV fit failure')
    fixed=repaired_fit(sparse,edges)
    dense=pd.DataFrame({'key':np.repeat(np.arange(1,101),np.arange(1,101))})
    dense_edges=np.linspace(1,100,10);native=UpperBoundHistogramTopK(10);native.fit(dense,['key'],dense_edges)
    candidate=repaired_fit(dense,dense_edges)
    for field in ('counts','unique_counts','counts_top_k','unique_counts_top_k','counts_no_top_k','unique_counts_no_top_k','background_frequency'):
        assert np.allclose(getattr(native,field),getattr(candidate,field)),field
    assert native.top_k_container==candidate.top_k_container
    return dict(sparse_failure=failure,sparse_intervals=len(edges)-1,sparse_distinct_values=6,
        original_flattened_entries=(len(edges)-1)*6,original_containers=math.ceil((len(edges)-1)*6/10),
        repaired_containers=len(fixed.top_k_container),mass_preserved=True,dense_native_parity=True)

def load_tables():
    manifest=json.loads((ROOT/'tpcds_study/data_manifest.json').read_text());tables={}
    database=duckdb.connect(str(ROOT/'tpcds_study/data/tpcds_sf1.duckdb'),read_only=True)
    database.execute('SET threads=1')
    for table,columns in ds.COLUMNS.items():
        frame=database.execute('SELECT '+','.join(columns)+' FROM '+table).df()
        for col in columns:
            key=table+'.'+col
            if key in manifest['encodings']:frame[col]=frame[col].map(manifest['encodings'][key]).astype(float)
            else:frame[col]=frame[col].to_numpy(dtype=float,na_value=np.nan)
        tables[table]=frame
    database.close();return tables

def domain_for(predicates):
    Domain=imports()['Domain'];domain=Domain(-np.inf,np.inf,True,True)
    for col,op,value in predicates:
        if op in (np.equal,np.greater,np.greater_equal):domain.merge_domain(Domain(float(value),np.inf,op!=np.greater,True))
        if op in (np.equal,np.less,np.less_equal):domain.merge_domain(Domain(-np.inf,float(value),True,op!=np.less))
    return domain

def alias_query(query):
    atoms,domains,degrees=query
    return [(t,['Id' if c==PRIMARY.get(t) else c for c in cols],axes,
             [('Id' if c==PRIMARY.get(t) else c,op,v) for c,op,v in preds]) for t,cols,axes,preds in atoms],domains,degrees

def summarize(rows,variant,indices=None):
    selected=[r for r in rows if (indices is None or r['index'] in indices) and r['estimates'].get(variant) is not None]
    return dict(queries=len(selected),qerror=quantiles([qerror(r['estimates'][variant],r['truth']) for r in selected]),
                median_signed_ratio=statistics.median(r['estimates'][variant]/max(r['truth'],1) for r in selected))

def main(output):
    output.mkdir(parents=True,exist_ok=True);api=imports()
    protected=[PUBLISHED/'tpcds/tkhist/result.json',PUBLISHED/'tpcds/tkhist/estimator.pkl',PUBLISHED/'comparison.json',
        ROOT/'tpcds_study/data_manifest.json',ROOT/'full_scale_benchmark/adapters/tkhist.py',
        ROOT/'full_scale_benchmark/server/manifest.json',ROOT/'full_scale_benchmark/server/locks/code.json',
        ROOT/'output/pdf/block_point_estimation.pdf',ROOT/'output/pdf/vldb_paper/main.pdf',
        ROOT/'full_scale_benchmark/vendor/TKHist/joins/histograms/histograms.py']
    hashes={str(p.relative_to(ROOT)):sha(p) for p in protected}
    published=json.loads(protected[0].read_text())
    state=dict(status='running',stage='loading',protected_hashes=hashes,script_sha256=sha(__file__),rows=[])
    save_json(output/'diagnosis.json',state)
    state['fit_tests']=fit_tests();tables=load_tables();queries=json.loads((ROOT/'tpcds_study/queries.json').read_text())
    compiled=full.bench.study.ref.base.compile_queries(queries,ds.DOMAINS)
    with protected[1].open('rb') as f:baseline=pickle.load(f)
    assert [(i,sql(q),queries[i]['truth']) for i,q in enumerate(compiled)]==[(r['index'],r['sql'],r['truth']) for r in published['rows']]
    repaired=copy.deepcopy(baseline);edges=np.linspace(min(tables[t][c].min() for t,c in ds.DOMAINS['store']),max(tables[t][c].max() for t,c in ds.DOMAINS['store']),200)
    state['store_fits']={}
    for table,key in [('store_sales','ss_store_sk'),('store_returns','sr_store_sk')]:
        histogram=repaired_fit(tables[table][[key]],edges)
        col=api['KeyColumnTopK']();col.pdf=histogram;repaired.models[table].key_hist[key]=col
        state['store_fits'][table]=dict(key=key,distinct=int(tables[table][key].nunique()),intervals=199,containers=len(histogram.top_k_container),rows=int(histogram.counts.sum()))
    # Recreate only the store-path correction dictionaries that failed to train.
    roles=sorted(ds.DOMAINS['store'],key=lambda r:('.Id' in r[1],r[0]+'.'+r[1]))
    histogram=repaired.models[roles[0][0]].key_hist[roles[0][1]].pdf
    for t,c in roles[1:]:histogram=histogram.join(repaired.models[t].key_hist[c].pdf)
    top=api['get_dominating_items_in_histograms'](histogram.top_k_container,n=4000,size=float(histogram.counts.sum()))
    for t,c in roles:
        frame=tables[t];frame=frame[frame[c].isin(top)]
        repaired.models[t].jk_corrector[c]={a:pd.Series(frame[a].values,index=frame[c]).dropna().to_dict() for a in repaired.models[t].non_key_hist if a!=c}
    named=copy.deepcopy(repaired)
    for table,key in PRIMARY.items():
        for field in ('key_hist','jk_corrector','non_key_hist'):
            mapping=getattr(named.models[table],field)
            if key in mapping:mapping['Id']=mapping.pop(key)
    # Unfiltered FK-frequency-weighted year summaries: all years, no labels.
    years=tables['date_dim'][['d_date_sk','d_year']]
    assert years['d_date_sk'].is_unique
    weighted={};state['year_distributions']={}
    for t,c in ds.DOMAINS['date']:
        if t=='date_dim':continue
        frequencies=tables[t][c].value_counts().rename_axis('d_date_sk').reset_index(name='weight')
        joined=frequencies.merge(years,on='d_date_sk',how='inner',validate='one_to_one')
        counts=joined.groupby('d_year')['weight'].sum();weighted[t]=counts/counts.sum()
        state['year_distributions'][t]=dict(joinable_rows=int(counts.sum()),counts={str(int(y)):int(n) for y,n in counts.items()})
    state['dimension_year_counts']={str(int(y)):int(n) for y,n in years['d_year'].value_counts().sort_index().items()}
    state['date_dim_rows']=len(years)
    db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='6GB'")
    for t,df in tables.items():db.register(t,df)
    state['stage']='evaluating';save_json(output/'diagnosis.json',state)
    for index,query in enumerate(compiled):
        row=dict(index=index,template=queries[index]['template'],parameter=queries[index]['parameter'],truth=queries[index]['truth'],sql=sql(query),estimates={},errors={})
        actual=db.execute(row['sql']).fetchone()[0];assert actual==row['truth']
        for label,estimator,q in [('replay',baseline,query),('key_fit_repaired',repaired,query),('key_fit_repaired_pk_aliases',named,alias_query(query))]:
            try:row['estimates'][label]=estimator.estimate(q)
            except Exception as error:row['estimates'][label]=None;row['errors'][label]=repr(error)
        old=published['rows'][index]['estimate'];row['estimates']['published']=old
        if old is not None:assert math.isclose(row['estimates']['replay'],old,rel_tol=1e-12)
        else:assert row['estimates']['replay'] is None
        pure=([(t,cols,axes,[]) for t,cols,axes,preds in query[0]],query[1],query[2])
        row['pure_join']=dict(estimate=repaired.estimate(pure),truth=int(db.execute(sql(pure)).fetchone()[0]))
        hist_product=1.;exact_product=1.;row['local_selectivities']=[]
        for t,cols,axes,predicates in query[0]:
            grouped={}
            for c,op,v in predicates:grouped.setdefault(c,[]).append((c,op,v))
            for c,ps in grouped.items():
                domain=domain_for(ps);hist=float(repaired.models[t].non_key_hist[c].pdf.selectivity(domain))
                values=tables[t][c].to_numpy();mask=np.isfinite(values)
                for _,op,v in ps:mask&=op(values,v)
                exact=float(mask.mean());hist_product*=hist;exact_product*=exact
                row['local_selectivities'].append(dict(table=t,column=c,histogram=hist,exact_base_fraction=exact))
        estimate=row['estimates']['key_fit_repaired']
        assert math.isclose(estimate,row['pure_join']['estimate']*hist_product,rel_tol=1e-10,abs_tol=1e-8)
        row['estimates']['key_fit_repaired_exact_base_marginals']=row['pure_join']['estimate']*exact_product
        year_preds=[ps for t,_,_,ps in query[0] if t=='date_dim']
        if year_preds:
            ps=year_preds[0];assert len(ps)==1 and ps[0][0]=='d_year' and ps[0][1]==np.equal
            year=ps[0][2];fact=next(t for t,_,_,_ in query[0] if t in weighted)
            hist=next(s['histogram'] for s in row['local_selectivities'] if s['table']=='date_dim')
            conditional=float(weighted[fact].get(year,0.));row['weighted_year_fraction']=conditional
            row['year_marginal_to_weighted_ratio']=conditional/hist
            row['estimates']['key_fit_repaired_year_weighted']=estimate*conditional/hist
        else:row['estimates']['key_fit_repaired_year_weighted']=estimate
        assert all(v is None or math.isfinite(v) and v>=0 for v in row['estimates'].values())
        state['rows'].append(row);save_json(output/'diagnosis.json',state);print('QUERY',index,flush=True)
    db.close()
    variants=list(state['rows'][0]['estimates']);original_indices={r['index'] for r in state['rows'] if r['estimates']['published'] is not None}
    date_indices={r['index'] for r in state['rows'] if 'weighted_year_fraction' in r};other_indices=original_indices-date_indices
    state['summaries']={v:dict(all=summarize(state['rows'],v),original_subset=summarize(state['rows'],v,original_indices),date_subset=summarize(state['rows'],v,date_indices),nondate_original_subset=summarize(state['rows'],v,other_indices)) for v in variants}
    state['pure_join_qerror']=quantiles([qerror(r['pure_join']['estimate'],r['pure_join']['truth']) for r in state['rows']])
    state['base_selectivity_absolute_error_max']=max(abs(s['histogram']-s['exact_base_fraction']) for r in state['rows'] for s in r['local_selectivities'])
    state['year_weight_ratio_median']=statistics.median(r['year_marginal_to_weighted_ratio'] for r in state['rows'] if 'year_marginal_to_weighted_ratio' in r)
    assert all(sha(ROOT/p)==digest for p,digest in hashes.items()),'Published evidence was altered'
    state.update(status='complete',stage='finished',protected_files_unchanged=True,warning='Diagnostic variants, not promoted baselines; no runtime comparison or filtered-answer tuning.')
    save_json(output/'diagnosis.json',state)
    lines=['# TKHist TPC-DS diagnosis','','Published evidence is unchanged. Diagnostic interventions are not timed baselines or a reproduction of the full TKHist paper.','', '| Intervention | CE coverage | q50 / q95 (all supported) | q50 / q95 (original 104) |','|---|---:|---:|---:|']
    for v,s in state['summaries'].items():lines.append('| '+v+' | '+str(s['all']['queries'])+'/120 | '+' / '.join(f'{x:.4f}' for x in s['all']['qerror'])+' | '+' / '.join(f'{x:.4f}' for x in s['original_subset']['qerror'])+' |')
    lines+=['',f"Pure-join q50/q95: {state['pure_join_qerror']}. Median year-weight / dimension-marginal ratio: {state['year_weight_ratio_median']}.", '', 'The fitter chunks a flattened per-bin frequency list in groups of k instead of tracking bin boundaries. If global NDV < k, containers no longer align with bins. The per-bin diagnostic repair restores coverage.', '', 'Date predicates are evaluated against the full date dimension marginal. The fact tables cover a much narrower date range. Per-query local selectivities, exact unfiltered joins, weighted year distributions, and interventions are recorded in diagnosis.json.']
    (output/'report.md').write_text('\n'.join(lines)+'\n')
    print('COMPLETE',state['summaries'],flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();main(args.output.resolve())

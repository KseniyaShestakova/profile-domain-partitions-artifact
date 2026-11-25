"""Financial/Berka CQ pilot. Fixed workload, identical rows and payload per method."""
import os
for k in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[k]='1'
import sys,json,time,hashlib,select
from pathlib import Path
import numpy as np
import pandas as pd
import sqlglot
from sqlglot import exp
ROOT=Path(__file__).resolve().parent
sys.path.append(str(ROOT.parent/'partition_search'))
import real_objectives as ref
import spectral_adjustments as spectral

DOMAINS={
 'account':[('account','account_id'),('trans','account_id'),('loan','account_id'),('orders','account_id'),('disp','account_id')],
 'client':[('client','client_id'),('disp','client_id')],
 'disposition':[('disp','disp_id'),('card','disp_id')],
 'district':[('district','A1'),('account','district_id'),('client','district_id')],
}


def workload():
    queries=[]
    for i in range(12):
        date=930101+(i%6)*10000
        amount=(100,1000,5000,10000)[i%4]
        age=(300000,400000,500000,600000)[i%4]
        typ=('PRIJEM','VYDAJ')[i%2]
        card=('classic','junior','gold')[i%3]
        status=('A','B','C','D')[i%4]
        templates=[
         ('account_trans',f"FROM account a, trans t WHERE a.account_id=t.account_id AND a.date<={date} AND t.amount>={amount}"),
         ('account_loan',f"FROM account a, loan l WHERE a.account_id=l.account_id AND a.date<={date} AND l.amount>={50000+10000*i}"),
         ('trans_loan',f"FROM trans t, loan l WHERE t.account_id=l.account_id AND t.amount>={amount} AND l.status='{status}'"),
         ('trans_orders',f"FROM trans t, orders o WHERE t.account_id=o.account_id AND t.type='{typ}' AND o.amount>={500+500*i}"),
         ('account_disp_client',f"FROM account a, disp d, client c WHERE a.account_id=d.account_id AND d.client_id=c.client_id AND a.date<={date} AND c.birth_number>={age}"),
         ('district_client_disp',f"FROM district r, client c, disp d WHERE r.A1=c.district_id AND c.client_id=d.client_id AND r.A11>={8000+250*i} AND d.type='OWNER'"),
         ('card_disp_client',f"FROM card k, disp d, client c WHERE k.disp_id=d.disp_id AND d.client_id=c.client_id AND k.type='{card}' AND c.birth_number>={age}"),
         ('district_account_trans',f"FROM district r, account a, trans t WHERE r.A1=a.district_id AND a.account_id=t.account_id AND r.A11>={8000+250*i} AND t.balance>={10000+4000*i}"),
         ('account_trans_loan',f"FROM account a, trans t, loan l WHERE a.account_id=t.account_id AND a.account_id=l.account_id AND a.date<={date} AND t.amount>={amount} AND l.duration>={12*(1+i%4)}"),
         ('account_disp_card',f"FROM account a, disp d, card k WHERE a.account_id=d.account_id AND d.disp_id=k.disp_id AND a.date<={date} AND k.type='{card}'"),
        ]
        queries.extend(dict(template=template,parameter=i,sql='SELECT COUNT(*) '+body) for template,body in templates)
    # Some parameter combinations repeat the same SQL. Count each unique query
    # once rather than overweighting those templates in aggregate metrics.
    return list({q['sql']:q for q in queries}.values())


def load():
    raw={};tables={};encodings={};manifest={}
    for path in sorted((ROOT/'data').glob('*.asc')):
        name='orders' if path.stem=='order' else path.stem
        df=pd.read_csv(path,sep=';',encoding='cp1250',na_values=['?'],low_memory=False)
        raw[name]=df.copy(); numeric=df.copy()
        for col in df:
            if pd.api.types.is_numeric_dtype(df[col]):numeric[col]=df[col].astype(float)
            elif name=='card' and col=='issued':
                numeric[col]=pd.to_numeric(df[col].str.slice(0,6)).astype(float)
            else:
                categories=sorted(df[col].dropna().unique().tolist())
                mapping={v:i for i,v in enumerate(categories)}
                encodings[name+'.'+col]=mapping;numeric[col]=df[col].map(mapping).astype(float)
        tables[name]=numeric
        manifest[name]=dict(rows=len(df),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    assert len(tables)==8
    (ROOT/'data_manifest.json').write_text(json.dumps(dict(source='https://github.com/jlacko/berka-dataset',
         archive_sha256=hashlib.sha256((ROOT/'data/berka.zip').read_bytes()).hexdigest(),tables=manifest,encodings=encodings),indent=2))
    return raw,tables,encodings


def prepare_queries(raw,tables,encodings):
    queries=workload()
    # Persist the complete workload BEFORE asking for any cardinalities.
    (ROOT/'workload.json').write_text(json.dumps(queries,indent=2))
    compiled=[];db=ref.base.engine.connect()
    for t,df in raw.items():db.register(t,df)
    start=time.perf_counter()
    for i,q in enumerate(queries):
        stmt,tabs,_,local,_,_=ref.base.engine.bm.parse(q['sql'])
        for alias,conditions in local.items():
            for condition in conditions:
                value=condition.expression
                if isinstance(value,exp.Literal) and value.is_string:
                    code=encodings[tabs[alias]+'.'+condition.this.name][value.this]
                    condition.set('expression',exp.Literal.number(code))
        q['encoded_sql']=stmt.sql(dialect='duckdb')
        q['truth']=int(db.execute(q['sql']).fetchone()[0])
        # Verify direct raw SQL against grouped bag semantics, on every query.
        grouped=ref.base.engine.grouped(q['sql'],'truth','')
        assert int(db.execute(grouped).fetchone()[0])==q['truth']
        compiled.extend(ref.base.compile_queries([q],DOMAINS))
    truth_seconds=time.perf_counter()-start;db.close()
    (ROOT/'queries.json').write_text(json.dumps(queries,indent=2))
    # Check categorical encoding and numeric dates preserve exact SQL answers.
    db=ref.base.engine.connect()
    for t,df in tables.items():db.register(t,df)
    for q in queries:assert int(db.execute(q['encoded_sql']).fetchone()[0])==q['truth']
    db.close()
    return queries,compiled,truth_seconds


def main(dataset='original Financial/Berka mirror'):
    start=time.perf_counter();raw,tables,encodings=load();load_seconds=time.perf_counter()-start
    queries,compiled,truth_seconds=prepare_queries(raw,tables,encodings)
    start=time.perf_counter();feat,degree_seconds=ref.features(tables,DOMAINS);feature_seconds=time.perf_counter()-start
    output=dict(dataset=dataset,table_rows={t:len(df) for t,df in tables.items()},
      query_count=len(queries),distinct_sql_count=len({q['sql'] for q in queries}),
      zero_truths=sum(q['truth']==0 for q in queries),load_seconds=load_seconds,truth_seconds=truth_seconds,
      feature_seconds=feature_seconds,degree_seconds=degree_seconds,seeds=spectral.SEEDS,configs=[])
    partitions={}
    for K in (32,64):
        maps_by_method,times=spectral.build(feat,K)
        for method,maps in maps_by_method.items():
            sizes={d:np.bincount(labels) for d,labels in maps.items()}
            for d,lab in maps.items():partitions[f'{K}_{method}_{d}']=lab
            for budget,seed in [(None,17)]+[(8192,s) for s in spectral.SEEDS]:
                start=time.perf_counter();syn=spectral.sample(tables,budget,seed)
                for dom,columns in DOMAINS.items():
                    keys=feat[dom][0]
                    for t,c in columns:
                        values=syn[t][c];valid=np.isfinite(values);lab=np.full(len(values),-1,np.int32)
                        lab[valid]=maps[dom][np.searchsorted(keys,values[valid])];syn[t]['__b_'+c]=lab
                sample_seconds=time.perf_counter()-start
                payload=sum(12*len(feat[d][0])+8*len(sizes[d]) for d in maps)+sum(v.nbytes for a in syn.values() for v in a.values())
                start=time.perf_counter();rows=[]
                for i,(q,c) in enumerate(zip(queries,compiled)):
                    estimate=ref.predict(c,syn,sizes);truth=q['truth']
                    rows.append(dict(query=i,template=q['template'],truth=truth,estimate=estimate,
                       qerror=max(max(1,truth)/max(1,estimate),max(1,estimate)/max(1,truth))))
                infer_seconds=time.perf_counter()-start
                if budget is None:
                    # First parameter of every template, plus final query.
                    for i in list(range(10))+[len(queries)-1]:
                        checked=ref.sql_check(compiled[i],syn,sizes)
                        assert np.isclose(checked,rows[i]['estimate'],rtol=1e-9,atol=1e-6)
                output['configs'].append(dict(K=K,method=method,budget=budget,seed=seed,payload_bytes=payload,
                  partition_seconds=times[method]+(degree_seconds if method=='frequency' else feature_seconds),
                  sample_assignment_seconds=sample_seconds,inference_seconds=infer_seconds,rows=rows))
            print(K,method,flush=True)
        for budget,seed in [(None,17)]+[(8192,s) for s in spectral.SEEDS]:
            assert len({c['payload_bytes'] for c in output['configs'] if c['K']==K and c['budget']==budget and c['seed']==seed})==1
        (ROOT/'results.json').write_text(json.dumps(output,indent=2))
        np.savez_compressed(ROOT/'partitions.npz',**partitions,**{d+'_keys':v[0] for d,v in feat.items()})
    report=[f"Source rows: {sum(output['table_rows'].values())}; queries: {len(queries)}; distinct SQL: {output['distinct_sql_count']}; zero truths: {output['zero_truths']}"]
    summary=[]
    for K in (32,64):
        report.append(f'K={K}: method | sampled median/p95/max | full median/p95 | build sec | sample+assign sec | MiB | positive-only median/p95 | false zeros')
        for method in spectral.METHODS:
            configs=[c for c in output['configs'] if c['K']==K and c['method']==method]
            full=next(c for c in configs if c['budget'] is None)
            samples=[c for c in configs if c['budget'] is not None]
            rows=[r for c in samples for r in c['rows']];q=[r['qerror'] for r in rows];fq=[r['qerror'] for r in full['rows']]
            positive=[r['qerror'] for r in rows if r['truth']>0]
            item=dict(K=K,method=method,median=float(np.median(q)),p95=float(np.quantile(q,.95)),maximum=float(max(q)),
                full_median=float(np.median(fq)),full_p95=float(np.quantile(fq,.95)),
                partition_seconds=full['partition_seconds'],sample_assignment_seconds=float(np.median([c['sample_assignment_seconds'] for c in samples])),
                payload_bytes=samples[0]['payload_bytes'],positive_median=float(np.median(positive)),positive_p95=float(np.quantile(positive,.95)),
                false_zeros=sum(r['truth']>0 and r['estimate']==0 for r in rows),false_positives=sum(r['truth']==0 and r['estimate']>0 for r in rows),
                per_seed=[dict(seed=c['seed'],median=float(np.median([r['qerror'] for r in c['rows']])),p95=float(np.quantile([r['qerror'] for r in c['rows']],.95))) for c in samples])
            summary.append(item)
            report.append(f"{method} | {item['median']:.4f}/{item['p95']:.4f}/{item['maximum']:.2f} | {item['full_median']:.4f}/{item['full_p95']:.4f} | {item['partition_seconds']:.3f} | {item['sample_assignment_seconds']:.4f} | {item['payload_bytes']/2**20:.3f} | {item['positive_median']:.4f}/{item['positive_p95']:.4f} | {item['false_zeros']}")
    (ROOT/'summary.json').write_text(json.dumps(summary,indent=2));(ROOT/'report.txt').write_text('\n'.join(report)+'\n')
    print('\n'.join(report))


if __name__=='__main__':main()

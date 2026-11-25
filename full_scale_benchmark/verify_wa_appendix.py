"""Verify numerical preservation and appendix-only WA placement."""
from collections import Counter
import json,re
from pypdf import PdfReader
from move_wa_results_to_appendix import OUT,BEFORE,DATASETS,IDS,block,sha

def rows(text):
    return [l for l in text.splitlines() if ' & ' in l and re.match(r'^(?:WA|Block|CC|Serial |FactorJoin|TKHist|BayesCard|DuckDB|PostgreSQL|DeepDB|PRICE|Wander |LpBound|STATS-CEB|IMDb |Full IMDb|Financial|TPC-)',l)]

def main():
    main=(OUT/'main.tex').read_text();body,appendix=main.split(r'\appendix',1)
    assert not re.search(r'\bWA\b|workload.aware',body.replace('app:wa','appendix-link'),re.I)
    assert r'\input{wa_appendix_tables.tex}' in appendix
    wa=(OUT/'wa_appendix_tables.tex').read_text()
    expected=[]
    # All non-WA baseline rows remain byte-for-byte identical, except the
    # ablation rows intentionally transferred into the new appendix file.
    for name in ('prep_tables.tex','accuracy_tables.tex','e2e_tables.tex','tpc_tables.tex'):
        old=(BEFORE/name).read_text();new=(OUT/name).read_text()
        assert not re.search(r'^WA & ',new,re.M)
        if name=='tpc_tables.tex':old=old.replace(block(old,'tab:tpc-ablation'),'')
        assert rows(new)==[r for r in rows(old) if not r.startswith('WA & ')],name
    # Transpose the two original prep rows into seven dataset rows.
    wanted_prep=[]
    for name,ds in [('prep_tables.tex',DATASETS[:4]),('tpc_tables.tex',DATASETS[4:])]:
        vals=re.search(r'^WA & (.*)$',(BEFORE/name).read_text(),re.M).group(1).removesuffix(r' \\').split(' & ')
        wanted_prep.extend(d+' & '+' & '.join(vals[i*2:i*2+2])+r' \\' for i,d in enumerate(ds))
    assert rows(block(wa,'tab:wa-prep'))==wanted_prep
    expected+=wanted_prep
    accuracy=(BEFORE/'accuracy_tables.tex').read_text()+(BEFORE/'tpc_tables.tex').read_text()
    wanted=[]
    for d,key in zip(DATASETS,IDS):
        tail=accuracy.split(r'\label{tab:accuracy-'+key+'}',1)[1]
        wanted.append(d+' & '+re.search(r'^WA & (.*)$',tail,re.M).group(1))
    assert rows(block(wa,'tab:wa-accuracy'))==wanted;expected+=wanted
    old=(BEFORE/'e2e_tables.tex').read_text()
    for label,index in [('tab:wa-e2e',0),('tab:wa-ratios',1)]:
        wanted=[]
        for d,key in zip(DATASETS,IDS):
            tail=old.split(r'\label{tab:e2e-'+key+'}',1)[1]
            wanted.append(d+' & '+re.findall(r'^WA & (.*)$',tail,re.M)[index])
        assert rows(block(wa,label))==wanted;expected+=wanted
    for name,label in [('main.tex','tab:ablation'),('tpc_tables.tex','tab:tpc-ablation')]:
        original_rows=rows(block((BEFORE/name).read_text(),label))
        assert rows(block(wa,label))==original_rows;expected+=original_rows
    for name in ('cc_partition_accuracy_tables.tex','cc_partition_cost_tables.tex'):
        current=(OUT/name).read_text()
        if (OUT/'cc_tpc_appendix_policy.json').exists():current+=(OUT/('tpc_'+name)).read_text()
        assert rows(current)==rows((BEFORE/name).read_text()),name
    aux=(OUT/'main.aux').read_text()
    def label(k):
        m=re.search(r'\\newlabel\{'+re.escape(k)+r'\}\{\{([^}]*)\}\{([^}]*)\}',aux);assert m,k
        return m.group(1),int(m.group(2))
    proofs=label('app:proofs')[1];wa_page=label('app:wa')[1]
    labels=('tab:wa-prep','tab:wa-accuracy','tab:ablation','tab:tpc-ablation','tab:wa-e2e','tab:wa-ratios')
    locations={k:dict(number=label(k)[0],page=label(k)[1]) for k in labels}
    assert all(v['page']>=wa_page>=proofs for v in locations.values())
    assert label('tab:cc-partition-accuracy')[1]<proofs and label('tab:cc-partition-cost')[1]<proofs
    reader=PdfReader(OUT/'main.pdf');texts=[p.extract_text() for p in reader.pages]
    assert not re.search(r'\bWA\b|workload.aware','\n'.join(texts[:proofs-1]),re.I)
    wanted=Counter(c.strip() for r in expected for c in r.removesuffix(r' \\').split(' & ')[1:])
    pdf_text='\n'.join(texts[wa_page-1:])
    for val,count in wanted.items():assert pdf_text.count(val)>=count,(val,count)
    log=(OUT/'main.log').read_text()
    assert not re.search(r'Overfull|Float too large|undefined references|undefined citations',log,re.I)
    result=dict(status='passed',pages=len(reader.pages),appendix_starts=proofs,wa_appendix_page=wa_page,
        appendix_tables=locations,preserved_relocated_numeric_cells=sum(wanted.values()),
        non_wa_baseline_rows_unchanged=True,cc_partition_rows_unchanged=True,
        no_wa_in_main_body=True,no_mixed_table_wa_rows=True,pdf_sha256=sha(OUT/'main.pdf'),visual_review='pending')
    (OUT/'wa_appendix_validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()

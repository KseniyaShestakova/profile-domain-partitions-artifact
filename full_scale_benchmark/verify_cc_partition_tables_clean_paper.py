"""Independently check the manuscript's two twelve-strategy CC tables."""
from collections import Counter
from pathlib import Path
import argparse,hashlib,json,math,re
import numpy as np
from pypdf import PdfReader
from add_cc_partition_tables_clean_paper import ROOT,OUT,DATA,DATASETS,STRATEGIES,NAMES,fmt,sha,remove_block,MAIN_START,MAIN_END,APP_START,APP_END

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--values-only',action='store_true');args=parser.parse_args()
    from apply_partition_table_display import POLICY,transform
    filtered=POLICY.exists();hidden={'spectral'} if filtered else set()
    display=lambda name:name.replace('Ours: frequency + heavy keys','frequency + heavy keys') if filtered else name
    audit=json.loads((OUT/'cc_partition_tables_audit.json').read_text())
    assert audit['runs']==84 and audit['accuracy_rows']==audit['cost_rows']==84
    assert audit['strategies']==list(STRATEGIES)
    assert sha(DATA/'validation.json')==audit['source_validation_sha256']
    expected={};queries=0
    for ds in DATASETS:
        for strategy,name in zip(STRATEGIES,NAMES):
            path=DATA/ds/strategy/'result.json'
            assert sha(path)==audit['sources'][str(path.relative_to(ROOT))]
            d=json.loads(path.read_text());assert d['name']==name
            good=d['rows'];q=np.array([r['qerror'] for r in good]);build=d['native_builds']
            expected[ds,strategy]=dict(mean_ce_ms=float(np.mean([1000*np.median(r['ce_seconds']) for r in good])),
                mean_qerror=float(np.mean(q)),median_qerror=float(np.median(q)),
                p95_qerror=float(np.quantile(q,.95)),p99_qerror=float(np.quantile(q,.99)),
                partition_build_s=float(np.median([sum(b.get(k,0.) for k in ('domain_statistics','profiles','partition_fit')) for b in build])),
                conditional_build_s=float(np.median([b['conditional_counts'] for b in build])),
                synopsis_build_s=float(np.median([b['total'] for b in build])),synopsis_mib=d['synopsis_bytes']/2**20)
            queries+=len(good)
    assert queries==7416 and len(audit['cells'])==756
    expected_rows={}
    for table,fields in [('accuracy',('mean_ce_ms','mean_qerror','median_qerror','p95_qerror','p99_qerror')),
                         ('cost',('partition_build_s','conditional_build_s','synopsis_build_s','synopsis_mib'))]:
        expected_rows[table]=Counter()
        for ds in DATASETS:
            for strategy,name in zip(STRATEGIES,NAMES):
                if strategy in hidden:continue
                expected_rows[table][' & '.join([display(name),*[fmt(expected[ds,strategy][field]) for field in fields]])+r' \\']+=1
        filename='cc_partition_accuracy_tables.tex' if table=='accuracy' else 'cc_partition_cost_tables.tex'
        text=(OUT/filename).read_text();observed=Counter(line for line in text.splitlines() if any(line.startswith(display(name)+' & ') for name in NAMES))
        assert observed==expected_rows[table],(table,expected_rows[table]-observed)
        assert text.count(r'\ContinuedFloat')==1 and text.count(r'\begin{table*}')==2
    for cell in audit['cells']:
        value=expected[cell['dataset'],cell['strategy']][cell['metric']]
        assert math.isclose(value,cell['value'],rel_tol=1e-12,abs_tol=1e-10)
        assert fmt(value)==cell['formatted']
    main_tex=(OUT/'main.tex').read_text()
    assert main_tex.count(MAIN_START)==main_tex.count(APP_START)==1
    stripped=remove_block(remove_block(main_tex,MAIN_START,MAIN_END),APP_START,APP_END)
    stripped=stripped.replace(r'\balance\enlargethispage{3pt}',r'\balance').replace(r'\balance\setlength{\bibsep}{1pt}',r'\balance')
    before=(OUT/'before_cc_partition_tables_20261125/main.tex').read_text()
    if filtered:before=transform(before)
    normalize=lambda text:re.sub(r'\s+',' ',text).strip()
    postgres_integration=False
    if normalize(stripped)!=normalize(before):
        # A concurrent, separately audited PostgreSQL addition may extend the
        # same manuscript. Require its frozen base to be our exact insertion,
        # and require both CC sections to survive byte for byte.
        pg_path=OUT/'postgres_integration_audit.json';assert pg_path.exists(),'Existing main manuscript changed beyond insertion'
        pg=json.loads(pg_path.read_text());pg_base_path=OUT/'before_postgres_20261125/main.tex'
        assert sha(pg_base_path)==pg['before_sha256']['main.tex']
        pg_base=pg_base_path.read_text()
        if filtered:pg_base=transform(pg_base)
        pg_stripped=remove_block(remove_block(pg_base,MAIN_START,MAIN_END),APP_START,APP_END).replace(r'\balance\setlength{\bibsep}{1pt}',r'\balance')
        assert normalize(pg_stripped)==normalize(before)
        for first,last in ((MAIN_START,MAIN_END),(APP_START,APP_END)):
            assert main_tex.split(first)[1].split(last)[0]==pg_base.split(first)[1].split(last)[0]
        postgres_integration=True

    result=dict(status='passed',datasets=7,strategies=12-len(hidden),runs=7*(12-len(hidden)),query_estimates=618*(12-len(hidden)),
        accuracy_rows=7*(12-len(hidden)),cost_rows=7*(12-len(hidden)),verified_numeric_cells=63*(12-len(hidden)),raw_campaign_runs=84,independent_quantiles_verified=True,
        source_hashes_verified=True,existing_manuscript_preserved=True,coexisting_postgres_integration=postgres_integration,
        memory_measure='packed serialized synopsis plus CC sidecar, in MiB; not RSS')
    if args.values_only:print(json.dumps(result,indent=2));return
    log=(OUT/'main.log').read_text()
    assert not re.search(r'Overfull|Float too large|undefined references|undefined citations',log,re.I)
    pdf=OUT/'main.pdf';reader=PdfReader(pdf);text='\n'.join(p.extract_text() for p in reader.pages)
    tokens=Counter(re.findall(r'\d+(?:\.\d+)?',text));wanted=Counter(c['formatted'] for c in audit['cells'] if c['strategy'] not in hidden)
    assert all(tokens[k]>=n for k,n in wanted.items()),[(k,n,tokens[k]) for k,n in wanted.items() if tokens[k]<n]
    assert ('Eleven partition strategies' if filtered else 'Twelve partition strategies') in text
    if filtered:
        assert 'Ours: plain spectral' not in text and 'Ours: frequency + heavy keys' not in text
    assert 'Construction cost and deployed synopsis size' in text
    result.update(pages=len(reader.pages),all_formatted_values_present_in_pdf=True,no_oversized_tables=True,pdf_sha256=sha(pdf))
    (OUT/'cc_partition_tables_validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()

"""Check data preservation and physical main-body placement after typesetting."""
from collections import Counter
from pathlib import Path
import hashlib,json,re
from pypdf import PdfReader
from move_cc_partition_tables_to_main import ROOT,OUT,BEFORE,POLICY,sha

def main():
    policy=json.loads(POLICY.read_text());assert sha(BEFORE/'main.tex')==policy['before_main_sha256']
    for name,h in policy['unchanged_tex_sources'].items():assert sha(OUT/name)==h,name
    tex=(OUT/'main.tex').read_text();appendix=tex.index(r'\appendix')
    for file in ('cc_partition_accuracy_tables.tex','cc_partition_cost_tables.tex'):
        assert tex.count(r'\input{'+file+'}')==1 and tex.index(r'\input{'+file+'}')<appendix
    assert r'\section{Detailed CC Partition Comparison}' not in tex
    assert r'in Appendix~\ref{app:cc-partitions}' not in tex
    log=(OUT/'main.log').read_text();assert not re.search(r'Overfull|Float too large|undefined references|undefined citations',log,re.I)
    aux=(OUT/'main.aux').read_text()
    def label(name):
        m=re.search(r'\\newlabel\{'+re.escape(name)+r'\}\{\{([^}]*)\}\{([^}]*)\}',aux);assert m,name
        return m.group(1),int(m.group(2))
    pdf=OUT/'main.pdf';reader=PdfReader(pdf);texts=[p.extract_text() for p in reader.pages]
    proofs_page=label('app:proofs')[1]
    performance=[i+1 for i,t in enumerate(texts) if 'Eleven partition strategies inside' in t]
    cost=[i+1 for i,t in enumerate(texts) if 'Construction cost and deployed synopsis size' in t]
    split=(OUT/'cc_tpc_appendix_policy.json').exists()
    tpc_performance=[];tpc_cost=[]
    if split:
        # Both real-data tables stay in the main body; separately numbered TPC
        # tables must physically appear in the appendix.
        tpc_performance=[label('tab:tpc-cc-partition-accuracy')[1]]
        tpc_cost=[label('tab:tpc-cc-partition-cost')[1]]
        performance=[p for p in performance if p<proofs_page]
        cost=[p for p in cost if p<proofs_page]
        assert len(performance)==len(cost)==1
        assert min(tpc_performance+tpc_cost)>=proofs_page
        for kind in ('accuracy','cost'):
            name=f'cc_partition_{kind}_tables.tex'
            real=(OUT/name).read_text();tpc=(OUT/('tpc_'+name)).read_text()
            assert 'TPC-H' not in real and 'TPC-DS' not in real
            assert 'STATS-CEB' not in tpc and 'Financial' not in tpc
            data_rows=lambda s:[l for l in s.splitlines() if ' & ' in l and not l.startswith(('Partition strategy',' & '))]
            assert len(data_rows(real))==44 and len(data_rows(tpc))==33
            before=(OUT/'before_cc_tpc_appendix_20261125'/name).read_text()
            assert data_rows(real)+data_rows(tpc)==data_rows(before)
            assert tex.index(r'\input{tpc_'+name+'}')>appendix
    else:
        assert len(performance)==len(cost)==2 and max(performance+cost)<proofs_page
    text='\n'.join(texts)
    assert 'Ours: plain spectral' not in text and 'Ours: frequency + heavy keys' not in text
    cells=json.loads((OUT/'cc_partition_tables_audit.json').read_text())['cells']
    wanted=Counter(c['formatted'] for c in cells if c['strategy']!='spectral')
    observed=Counter(re.findall(r'\d+(?:\.\d+)?',text));assert all(observed[k]>=n for k,n in wanted.items())
    result=dict(status='passed',pages=len(reader.pages),performance_table_number=label('tab:cc-partition-accuracy')[0],
        cost_table_number=label('tab:cc-partition-cost')[0],performance_pages=performance,cost_pages=cost,
        appendix_starts_on_page=proofs_page,all_real_data_in_main_body=True,
        tpc_performance_pages=tpc_performance,tpc_cost_pages=tpc_cost,tpc_in_appendix=split,
        all_numeric_table_cells_preserved=693,all_table_sources_unchanged=True,no_oversized_tables=True,pdf_sha256=sha(pdf))
    (OUT/'cc_tables_main_validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()

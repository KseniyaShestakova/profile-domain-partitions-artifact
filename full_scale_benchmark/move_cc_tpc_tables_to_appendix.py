"""Keep real-data CC comparisons in the main body and TPC panels in Appendix B."""
from pathlib import Path
import hashlib,json,re,shutil

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
BEFORE=OUT/'before_cc_tpc_appendix_20261125'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def apply():
    BEFORE.mkdir(exist_ok=True)
    for p in OUT.glob('*.tex'):
        if not (BEFORE/p.name).exists():shutil.copy2(p,BEFORE/p.name)
    backup=ROOT/'output/pdf/profile_partitions_clean.before_cc_tpc_appendix_20261125.pdf'
    if not backup.exists():shutil.copy2(ROOT/'output/pdf/profile_partitions_clean.pdf',backup)
    text=(OUT/'main.tex').read_text()
    for kind in ('accuracy','cost'):
        p=OUT/f'cc_partition_{kind}_tables.tex'
        source=p.read_text()
        if r'\ContinuedFloat' in source:
            real,tpc=source.split('\\clearpage\n',1)
            assert 'TPC-H' not in real and 'STATS-CEB' not in tpc
            tpc=tpc.replace('\\ContinuedFloat\n','').replace(' (continued)','')
            # Assign a distinct appendix table number, rather than a continued
            # main-body float spanning the main/appendix boundary.
            tpc=tpc.replace(r'\caption{',r'\caption{TPC workloads: ',1)
            tpc=tpc.replace(r'\fitwidth',r'\label{tab:tpc-cc-partition-'+kind+'}'+'\n'+r'\fitwidth',1)
            anchor='\n'+r'\label{tab:cc-partition-'+kind+'}'
            caption_end=real.index(anchor)
            assert real[caption_end-1]=='}'
            real=real[:caption_end-1]+r' Real-data configurations; TPC results are in Table~\ref{tab:tpc-cc-partition-'+kind+r'} in Appendix~\ref{app:tpc-results}.'+real[caption_end-1:]
            p.write_text(real)
            (OUT/f'tpc_cc_partition_{kind}_tables.tex').write_text(tpc)
        assert 'TPC-H' not in p.read_text() and 'TPC-DS' not in p.read_text()
    text=text.replace('in this section compare eleven partitioners inside CC on all seven workloads (77 runs, 6,798 estimates).',
        r'in this section compare eleven partitioners inside CC on four real-data workloads (44 runs, 4,312 estimates). Tables~\ref{tab:tpc-cc-partition-accuracy} and~\ref{tab:tpc-cc-partition-cost} in Appendix~\ref{app:tpc-results} report the three TPC workloads (33 runs, 2,486 estimates).')
    text=text.replace('The shared-engine timing tables below and the main-body CC-strategy comparison continue to include all seven datasets.',
        r'Tables~\ref{tab:tpc-cc-partition-accuracy} and~\ref{tab:tpc-cc-partition-cost} report the TPC portions of the CC-strategy comparison. The shared-engine timing tables cover all seven datasets.')
    if r'\input{tpc_cc_partition_accuracy_tables.tex}' not in text:
        anchor=r'\input{tpc_tables.tex}'
        assert text.index(anchor)>text.index(r'\appendix')
        text=text.replace(anchor,anchor+'\n'+r'\clearpage'+'\n'+r'\input{tpc_cc_partition_accuracy_tables.tex}'+'\n'+r'\clearpage'+'\n'+r'\input{tpc_cc_partition_cost_tables.tex}'+'\n'+r'\clearpage',1)
    (OUT/'main.tex').write_text(text)
    policy=dict(status='split',main_datasets=['stats','imdb_1pct','imdb_full','financial'],appendix_datasets=['tpch_0.01','tpch_0.1','tpcds'],
        main_rows_per_table=44,appendix_rows_per_table=33,measurements_unchanged=True,
        original_sources={p.name:sha(p) for p in BEFORE.glob('*.tex')})
    (OUT/'cc_tpc_appendix_policy.json').write_text(json.dumps(policy,indent=2)+'\n')
    print('Moved TPC panels of both CC partition tables into the TPC appendix.')

if __name__=='__main__':apply()

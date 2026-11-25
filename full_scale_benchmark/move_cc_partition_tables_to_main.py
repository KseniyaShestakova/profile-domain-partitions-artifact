"""Relocate the two CC partition tables into the main results section."""
from pathlib import Path
import hashlib,json,re,shutil

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
BEFORE=OUT/'before_cc_main_body_20261125'
POLICY=OUT/'cc_tables_main_policy.json'
MAIN_START='% CC_PARTITION_COMPARISON_START'
MAIN_END='% CC_PARTITION_COMPARISON_END'
DETAIL_START='% CC_PARTITION_APPENDIX_START'
DETAIL_END='% CC_PARTITION_APPENDIX_END'

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def apply():
    if (OUT/'cc_tpc_appendix_policy.json').exists():
        from move_cc_tpc_tables_to_appendix import apply as split_tpc
        split_tpc()
    input_sources={p.name:sha(p) for p in OUT.glob('*.tex')}
    BEFORE.mkdir(exist_ok=True)
    for path in OUT.glob('*.tex'):
        if not (BEFORE/path.name).exists():shutil.copy2(path,BEFORE/path.name)
    pdf=ROOT/'output/pdf/profile_partitions_clean.pdf'
    backup=ROOT/'output/pdf/profile_partitions_clean.before_cc_main_body_20261125.pdf'
    if not backup.exists():shutil.copy2(pdf,backup)
    path=OUT/'main.tex';text=path.read_text()
    assert text.count(MAIN_START)==text.count(DETAIL_START)==1
    first=text.index(DETAIL_START);last=text.index(DETAIL_END,first)+len(DETAIL_END)
    detail=text[first:last]
    heading=r'\section{Detailed CC Partition Comparison}\label{app:cc-partitions}'
    if heading in detail:
        # Keep legacy audit markers, now in the main section, so repeated
        # generation and source tracing continue to identify the same content.
        detail=detail.replace(heading,'')
        detail=detail.replace(DETAIL_START+'\n'+r'\clearpage',DETAIL_START,1)
        detail=detail.replace(r'\input{cc_partition_accuracy_tables.tex}',r'\clearpage'+'\n'+r'\input{cc_partition_accuracy_tables.tex}',1)
        detail=detail.replace(DETAIL_END,r'\clearpage'+'\n'+DETAIL_END)
        text=text[:first]+text[last:]
        pos=text.index(MAIN_END)+len(MAIN_END)
        text=text[:pos]+'\n\n'+detail+text[pos:]
    # Labels retain an alias for existing links, but no appendix reference is
    # printed: both logical tables and all their continued parts precede it.
    subsection=r'\subsection{Partition Strategies with Conditional Counts}'
    if r'\label{sec:cc-partitions}' not in text:
        text=text.replace(subsection,subsection+r'\label{sec:cc-partitions}\label{app:cc-partitions}',1)
    text=text.replace(r' in Appendix~\ref{app:cc-partitions}', ' in this section')
    text=text.replace('The shared-engine timing and detailed CC-strategy tables below continue to include all seven datasets.',
        'The shared-engine timing tables below and the main-body CC-strategy comparison continue to include all seven datasets.')
    assert text.index(r'\input{cc_partition_accuracy_tables.tex}')<text.index(r'\appendix')
    assert text.index(r'\input{cc_partition_cost_tables.tex}')<text.index(r'\appendix')
    assert text.count(r'\input{cc_partition_accuracy_tables.tex}')==text.count(r'\input{cc_partition_cost_tables.tex}')==1
    path.write_text(text)
    unchanged={p.name:sha(p) for p in OUT.glob('*.tex') if p.name!='main.tex' and (BEFORE/p.name).exists()}
    for name,h in unchanged.items():assert h==input_sources[name],name
    policy=dict(status='source_relocated',main_section='Partition Strategies with Conditional Counts',
        moved_tables=['tab:cc-partition-accuracy','tab:cc-partition-cost'],before_main_sha256=sha(BEFORE/'main.tex'),
        unchanged_tex_sources=unchanged,input_tex_sources=input_sources,all_real_data_before_appendix=True,
        tpc_in_appendix=(OUT/'cc_tpc_appendix_policy.json').exists(),no_measurements_changed=True,no_benchmarks_run=True)
    POLICY.write_text(json.dumps(policy,indent=2)+'\n')
    print('Moved both CC partition tables and their definitions to the main results section.')

if __name__=='__main__':apply()

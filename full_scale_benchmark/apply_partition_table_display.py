"""Apply the requested manuscript display changes; retain raw measurements."""
from pathlib import Path
import csv,hashlib,json,re,shutil

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
POLICY=OUT/'partition_display_policy.json'

def transform(text):
    text='\n'.join(line for line in text.splitlines() if not line.startswith('Ours: plain spectral & '))+'\n'
    text=text.replace('Ours: frequency + heavy keys','frequency + heavy keys')
    # The same control is a column in the older WA partition ablation.
    if r'\multicolumn{3}{c}{Plain spectral}' in text:
        start=text.index(r'\begin{table*}',text.index(r'\subsection{Partition Ablation'))
        end=text.index(r'\end{table*}',start)+len(r'\end{table*}')
        block=text[start:end]
        block=block.replace(r' & \multicolumn{3}{c}{Plain spectral}','')
        block=block.replace(r'\multicolumn{3}{c}{Frequency}',r'\multicolumn{3}{c}{frequency + heavy keys}')
        block=block.replace('five historical columns','four historical columns')
        block=block.replace('Rank 32 augments plain spectral, not degree preservation.', 'Rank 32 uses a rank-32 embedding without degree preservation.')
        def spec(m):return m.group(1)+'r'*(len(m.group(2))-3)+m.group(3)
        block=re.sub(r'(\\begin\{tabular\}\{l)(r+)(\})',spec,block)
        lines=[]
        for line in block.splitlines():
            if line.startswith('Dataset & '):
                cells=line.split(' & ');del cells[4:7];line=' & '.join(cells)
            elif re.match(r'^(STATS-CEB|IMDb 1\\%|Full IMDb|Financial|TPC-H \.01|TPC-H \.1|TPC-DS 1) & ',line):
                cells=line.split(' & ');del cells[4:7];line=' & '.join(cells)
            lines.append(line)
        text=text[:start]+'\n'.join(lines)+text[end:]
    if r'\label{tab:accuracy}' in text:
        text=re.sub(r'(\\renewcommand\{\\arraystretch\})\{0\.[0-9]+\}',r'\g<1>{0.86}',text,count=1)
    # Counts refer to the displayed subset of the preserved 12-way campaign.
    text=text.replace('compare twelve partitioners inside CC','compare eleven partitioners inside CC')
    text=text.replace('(84 runs, 7,416 estimates)','(77 runs, 6,798 estimates)')
    text=text.replace('Twelve partition strategies','Eleven partition strategies')
    text=text.replace('twelve CC partition strategies','eleven CC partition strategies')
    return text

def apply():
    before=OUT/'before_partition_display_20261125';before.mkdir(exist_ok=True)
    sources={}
    for path in OUT.glob('*.tex'):
        if not (before/path.name).exists():shutil.copy2(path,before/path.name)
        old=path.read_text();new=transform(old)
        if new!=old:path.write_text(new)
        sources[path.name]=dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    companion=OUT/'cc_partition_comparison.csv'
    if companion.exists():
        if not (before/companion.name).exists():shutil.copy2(companion,before/companion.name)
        with companion.open() as f:rows=list(csv.DictReader(f))
        rows=[r for r in rows if r['strategy']!='spectral']
        for row in rows:row['name']=row['name'].replace('Ours: frequency + heavy keys','frequency + heavy keys')
        with companion.open('w',newline='') as f:
            writer=csv.DictWriter(f,rows[0].keys());writer.writeheader();writer.writerows(rows)
    raw_audit=OUT/'cc_partition_tables_audit.json'
    if raw_audit.exists():
        a=json.loads(raw_audit.read_text());a['displayed_accuracy_rows']=77;a['displayed_cost_rows']=77
        a['displayed_strategies']=[s for s in a['strategies'] if s!='spectral']
        a['display_note']='Plain spectral omitted; original 12-strategy measurements retained.'
        raw_audit.write_text(json.dumps(a,indent=2)+'\n')
    pdf=ROOT/'output/pdf/profile_partitions_clean.pdf';backup=ROOT/'output/pdf/profile_partitions_clean.before_partition_display_20261125.pdf'
    if not backup.exists():shutil.copy2(pdf,backup)
    policy=dict(hidden_strategies=['spectral'],renames={'Ours: frequency + heavy keys':'frequency + heavy keys'},
        displayed_strategies=11,displayed_cc_rows_per_table=77,raw_campaign_preserved=True,sources=sources)
    POLICY.write_text(json.dumps(policy,indent=2)+'\n')
    print('Removed plain spectral from manuscript tables; renamed frequency + heavy keys.')
    if (OUT/'cc_tables_main_policy.json').exists():
        from move_cc_partition_tables_to_main import apply as move_to_main
        move_to_main()
    if (OUT/'tpc_appendix_policy.json').exists():
        from move_tpc_tables_to_appendix import apply as move_tpc
        move_tpc()
    if (OUT/'wa_appendix_policy.json').exists():
        from move_wa_results_to_appendix import apply as move_wa
        move_wa()

if __name__=='__main__':apply()

"""Verify SKEW Tables 2/3/5/6 and render their final PDF pages."""
from collections import Counter
import json
from pathlib import Path
import re
import shutil
import subprocess

from pypdf import PdfReader
from integrate_skew_costs_clean_paper import ROOT,OUT,RESULTS,FREQUENCY,PARTITIONS,read,sha,fmt,fixed


def labels(path):
    return {name:(number,int(page)) for name,number,page in re.findall(
        r'\\newlabel\{([^}]+)\}\{\{([^}]+)\}\{(\d+)\}',path.read_text())}
def data_lines(text):return [line for line in text.splitlines() if ' & ' in line and line.endswith(r' \\')]


def main():
    backup=OUT/'before_skew_costs_20261127';audit=read(OUT/'skew_costs_integration_audit.json')
    current=labels(OUT/'main.aux');before=labels(backup/'main.aux')
    for name,(number,_) in before.items():
        if name.startswith('tab:'):assert current[name][0]==number,(name,number,current.get(name))
    for label,number in [('tab:prep','2'),('tab:accuracy-skew','3'),('tab:cc-partition-cost','5'),('tab:filtered-frequency','6')]:
        assert current[label][0]==number
    prep=(OUT/'prep_tables.tex').read_text();observed={line.split(' & ')[0]:line.removesuffix(r' \\').split(' & ')[1:] for line in data_lines(prep)}
    for line in data_lines((backup/'prep_tables.tex').read_text()):
        name,*cells=line.removesuffix(r' \\').split(' & ')
        if name in ('Method',''):continue
        assert observed[name][:6]==cells
    for name,values in audit['preprocessing'].items():
        expected=[fmt(values['preprocessing_seconds']),fmt(values['state_bytes']/2**20) if values['state_bytes'] is not None else '--']
        assert observed[name][-2:]==expected,(name,observed[name],expected)
    accuracy=(OUT/'accuracy_tables.tex').read_text();old=(backup/'accuracy_tables.tex').read_text()
    old_rows=Counter(data_lines(old));new_rows=Counter(data_lines(accuracy))
    old_rows[r'PostgreSQL & -- & -- & -- & -- & -- \\']-=1
    pg=audit['postgres_table3'];pg_line='PostgreSQL & '+' & '.join(fmt(pg[k]) for k in ['latency_sql_ms_mean','latency_sql_ms_median','qerror_median','qerror_p95','qerror_p99'])+r' \\'
    new_rows[pg_line]-=1
    assert +old_rows==+new_rows
    assert sha(OUT/'cc_partition_accuracy_tables.tex')==sha(backup/'cc_partition_accuracy_tables.tex')
    for filename,start,end in [('cc_partition_cost_tables.tex','% SKEW_COST_ROWS_START','% SKEW_COST_ROWS_END'),
                               ('filtered_frequency_tables.tex','% SKEW_FREQUENCY_ROWS_START','% SKEW_FREQUENCY_ROWS_END')]:
        text=(OUT/filename).read_text();stripped=text.split(start)[0]+text.split(end)[1].lstrip('\n')
        assert data_lines(stripped)==data_lines((backup/filename).read_text())
    assert 'Float too large' not in (OUT/'main.log').read_text()
    reader=PdfReader(OUT/'main.pdf');pages={label:current[label][1] for label in ['tab:prep','tab:accuracy-skew','tab:cc-partition-cost','tab:filtered-frequency']}
    texts={label:reader.pages[page-1].extract_text() for label,page in pages.items()}
    for label,text in texts.items():assert 'SKEW' in text and '??' not in text,label
    for values in audit['preprocessing'].values():
        if values['preprocessing_seconds'] is not None:assert fmt(values['preprocessing_seconds']) in texts['tab:prep']
        if values['state_bytes'] is not None:assert fmt(values['state_bytes']/2**20) in texts['tab:prep']
    for key in ['latency_sql_ms_mean','latency_sql_ms_median','qerror_median','qerror_p95','qerror_p99']:
        assert fmt(pg[key]) in texts['tab:accuracy-skew']
    for row in audit['partition_cost_rows']:
        for key in ['partition_build_s','conditional_build_s','synopsis_build_s']:assert fixed(row[key]) in texts['tab:cc-partition-cost']
        assert fixed(row['synopsis_bytes']/2**20) in texts['tab:cc-partition-cost']
    for values in audit['frequency_means'].values():
        for value in values.values():assert fixed(value) in texts['tab:filtered-frequency']
    main_tex=(OUT/'main.tex').read_text()
    assert '120 measured synopses and 11,580 full-query estimates' in main_tex
    assert 'standalone PostgreSQL has no SKEW measurement' not in main_tex
    render=ROOT/'tmp/pdfs/skew_costs_20261127';render.mkdir(parents=True,exist_ok=True)
    rendered=[]
    for page in sorted(set(pages.values())):
        prefix=render/f'page-{page:02d}'
        subprocess.run([shutil.which('pdftoppm'),'-f',str(page),'-l',str(page),'-singlefile','-r','120','-png',str(OUT/'main.pdf'),str(prefix)],check=True)
        rendered.append(str(prefix)+'.png')
    result=dict(status='numeric_and_numbering_checks_passed',table_pages=pages,pages=len(reader.pages),
        original_table_numbers_and_prior_values_preserved=True,pdf_sha256=sha(OUT/'main.pdf'),rendered_pages=rendered,visual_review='pending')
    (OUT/'skew_costs_pdf_validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()

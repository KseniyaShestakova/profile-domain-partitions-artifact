"""Validate and render Table 4 after the fresh SKEW partition comparison."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from pypdf import PdfReader
from integrate_skew_partitions_clean_paper import ROOT,OUT,RESULTS,fmt,sha


def labels(path):
    return {name:(number,int(page)) for name,number,page in re.findall(
        r'\\newlabel\{([^}]+)\}\{\{([^}]+)\}\{(\d+)\}',path.read_text())}


def main():
    current=labels(OUT/'main.aux');before=labels(OUT/'before_skew_partitions_20261126/main.aux')
    assert current['tab:cc-partition-accuracy'][0]=='4'
    for name,(number,page) in before.items():
        if name.startswith('tab:'):assert current[name][0]==number,(name,number,current.get(name))
    reader=PdfReader(OUT/'main.pdf');page=current['tab:cc-partition-accuracy'][1]
    text=reader.pages[page-1].extract_text();assert 'SKEW (64 queries)' in text
    rows=json.loads((RESULTS/'statistics.json').read_text())['rows']
    for row in rows:
        for key in ['mean_ce_ms','mean_qerror','median_qerror','p95_qerror','p99_qerror']:
            assert fmt(row[key]) in text,(row['strategy'],key,fmt(row[key]))
    assert '??' not in text
    log=(OUT/'main.log').read_text()
    assert 'Float too large' not in log
    directory=ROOT/'tmp/pdfs/skew_partitions_20261126';directory.mkdir(parents=True,exist_ok=True)
    prefix=directory/f'table4-page-{page:02d}'
    subprocess.run([shutil.which('pdftoppm'),'-f',str(page),'-l',str(page),'-singlefile','-r','130','-png',
                    str(OUT/'main.pdf'),str(prefix)],check=True)
    result=dict(status='numeric_and_numbering_checks_passed',table4_page=page,pages=len(reader.pages),
        source_validation_sha256=sha(RESULTS/'validation.json'),new_rows=11,query_estimates=704,
        original_table_numbers_unchanged=True,pdf_sha256=sha(OUT/'main.pdf'),rendered_page=str(prefix)+'.png',visual_review='pending')
    (OUT/'skew_partition_pdf_validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()

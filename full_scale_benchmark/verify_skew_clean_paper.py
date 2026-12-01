"""Check and render the SKEW manuscript update after a cached Tectonic build."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from pypdf import PdfReader

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'


def labels(path):
    return {name:(number,int(page)) for name,number,page in re.findall(
        r'\\newlabel\{([^}]+)\}\{\{([^}]+)\}\{(\d+)\}',path.read_text())}


def main():
    audit=json.loads((OUT/'skew_integration_audit.json').read_text())
    before=labels(OUT/'before_skew_20261126/main.aux') if (OUT/'before_skew_20261126/main.aux').exists() else {}
    current=labels(OUT/'main.aux')
    assert current['tab:data'][0]=='1'
    assert current['tab:accuracy'][0]==current['tab:accuracy-skew'][0]=='3'
    for name,(number,_) in before.items():
        if name.startswith('tab:'):assert current[name][0]==number,(name,number,current.get(name))
    doc=PdfReader(OUT/'main.pdf');texts=[page.extract_text() for page in doc.pages]
    data_page=current['tab:data'][1];skew_page=current['tab:accuracy-skew'][1]
    table1=texts[data_page-1];table3=texts[skew_page-1]
    assert all(word in table1 for word in ['SKEW','183,285','4.20','64'])
    assert all(word in table3 for word in ['SKEW','greedy100','greedy200','PostgreSQL','62/64'])
    from integrate_skew_clean_paper import fmt
    for row in audit['accuracy_rows']:
        for value in row['values'].values():assert fmt(value) in table3,(row['method'],fmt(value))
    text='\n'.join(texts)
    assert 'Synthetic Workload Generation' in text and '61,095' in text and '2,048' in text
    assert '??' not in table1+table3
    pages={data_page,skew_page,current['tab:accuracy'][1],current['sec:skew'][1]}
    pages|={i+1 for i,text in enumerate(texts) if 'Synthetic Workload Generation' in text
            or 'start triples' in text}
    # Include the next page when the generation subsection spans a page break.
    generation=current['sec:skew'][1]
    if generation<len(doc.pages):pages.add(generation+1)
    image_dir=ROOT/'tmp/pdfs/skew_paper_20261126';image_dir.mkdir(parents=True,exist_ok=True)
    rendered=[]
    for page in sorted(pages):
        prefix=image_dir/f'page-{page:02d}'
        subprocess.run([shutil.which('pdftoppm'),'-f',str(page),'-l',str(page),'-singlefile',
                        '-r','110','-png',str(OUT/'main.pdf'),str(prefix)],check=True)
        rendered.append(str(prefix)+'.png')
    result=dict(status='numeric_and_text_checks_passed',table1_page=data_page,table3_pages=[current['tab:accuracy'][1],skew_page],
        generation_section_page=generation,pages=len(doc.pages),original_table_numbers_unchanged=True,
        pdf_sha256=hashlib.sha256((OUT/'main.pdf').read_bytes()).hexdigest(),rendered_pages=rendered,
        visual_review='pending')
    (OUT/'skew_pdf_validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()

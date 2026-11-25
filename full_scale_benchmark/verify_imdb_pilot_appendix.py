from pathlib import Path
import re,json,hashlib
from pypdf import PdfReader
from PIL import Image,ImageOps,ImageDraw
root=Path(__file__).resolve().parents[1]
o=root/'output/pdf/profile_partitions_clean_source'; b=o/'before_imdb_appendix_20261125'
main=(o/'main.tex').read_text(); app=(o/'imdb_pilot_appendix.tex').read_text()
def expand(t):
 return re.sub(r'\\input\{([^}]+)\}',lambda m:expand((o/m[1]).read_text()),t)
body=expand(main.split(r'\appendix')[0])
assert not re.search(r'IMDb\s*1|imdb_1pct|retained 1\\%',body,re.I)
# All data rows from the four row-oriented table files must survive verbatim.
counts={}
for n in ['accuracy_tables.tex','cc_partition_accuracy_tables.tex','cc_partition_cost_tables.tex','filtered_frequency_tables.tex']:
 old=(b/n).read_text(); new=(o/n).read_text()
 rows=[l for l in old.splitlines() if ' & ' in l and not l.startswith((' &','Method &','Partition strategy &','Strategy &'))]
 for l in rows: assert l in new or l in app,(n,l)
 counts[n]=len(rows)
# Every original preparation cell survives in its selected location.
for l in (b/'prep_tables.tex').read_text().splitlines():
 cells=l.removesuffix(r' \\').split(' & ')
 if len(cells)!=9 or cells[0] in ('Method',''):continue
 kept=' & '.join(cells[:3]+cells[5:])+r' \\'
 moved=' & '.join([cells[0],*cells[3:5]])+r' \\'
 assert kept in (o/'prep_tables.tex').read_text()
 assert moved in app
# Existing appendix sources are unchanged.
for n in ['wa_appendix_tables.tex','e2e_tables.tex','tpc_tables.tex','tpc_cc_partition_accuracy_tables.tex','tpc_cc_partition_cost_tables.tex','related_work.tex','references.bib']:
 if (b/n).exists(): assert (b/n).read_bytes()==(o/n).read_bytes(),n
pages=[p.extract_text() for p in PdfReader(o/'main.pdf').pages]
boundary=next(i for i,t in enumerate(pages) if 'A PROOFS' in t)
for i,t in enumerate(pages[:boundary]): assert not re.search(r'IMDb\s*1\s*%',t,re.I),(i+1,t)
assert '548/548' in ''.join(pages[:boundary])
assert not re.search(r'Overfull|undefined references|Float too large',(o/'main.log').read_text())
report={'main_body_imdb_pilot_mentions':0,'appendix_starts_page':boundary+1,'pages':len(pages),'preserved_rows_checked':counts,'all_prep_cells_preserved':True,'existing_appendix_sources_unchanged':True,'pdf_sha256':hashlib.sha256((o/'main.pdf').read_bytes()).hexdigest()}
(o/'imdb_appendix_validation.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))

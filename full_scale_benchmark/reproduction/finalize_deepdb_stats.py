"""Publish only validated DeepDB metrics, then rebuild the experimental write-up."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);a=p.parse_args()
artifact=a.artifact.resolve();validation=json.loads((artifact/'validation.json').read_text())
assert len(validation['full_query_sql_checks'])==146
assert validation['query_subquery_checks']>146
assert validation['result_max_relative_difference']<1e-10
assert 'normalization_audit' in validation
for script,args in [
    ('report_deepdb_stats.py',['--artifact',str(artifact)]),
    ('write_conditional_paper.py',[])]:
    subprocess.run([sys.executable,str(ROOT/'full_scale_benchmark/reproduction'/script),*args],cwd=ROOT,check=True)
subprocess.run([str(ROOT/'tmp/pdfs/tectonic'),'--only-cached','--keep-logs','-o',str(ROOT/'output/pdf'),str(ROOT/'output/pdf/block_point_estimation.tex')],cwd=ROOT,check=True)
for page in (31,32,33,34,48,49,50):
    subprocess.run(['pdftoppm','-f',str(page),'-l',str(page),'-singlefile','-scale-to','1200','-png',
        str(ROOT/'output/pdf/block_point_estimation.pdf'),str(ROOT/f'tmp/pdfs/deepdb-stats-final-{page}')],check=True)
print('Validated report and manuscript built; visual PDF inspection remains.',flush=True)

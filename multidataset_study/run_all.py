from pathlib import Path
import subprocess,sys,shutil
r=Path(__file__).resolve().parent
if not (r/'imdb/manifest.json').exists():
 subprocess.run([sys.executable,str(r/'prepare_imdb.py')],check=True)
for args in [['--dataset','imdb'],['--dataset','tpch','--sf','.01'],['--dataset','tpch','--sf','.1']]:
 subprocess.run([sys.executable,str(r/'run.py'),*args],check=True)
subprocess.run([sys.executable,str(r/'analyze.py')],check=True)
p=r.parent/'small_scale_study'
shutil.copy2(r/'results_section.tex',p/'multidataset_results.tex')
for f in (r/'figures').glob('*.pdf'):shutil.copy2(f,p/'figures'/f.name)
subprocess.run([sys.executable,str(p/'write_section.py')],check=True)
print('Updated figures and LaTeX. Run pdflatex twice in small_scale_study to rebuild PDF.')

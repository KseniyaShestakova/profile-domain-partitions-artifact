from pathlib import Path
import subprocess,sys
r=Path(__file__).resolve().parent
for name in ['run_points.py','run_indexed.py','run_cycles.py','run_fj_inference.py','analyze.py','write_section.py']:
 py='/opt/fj-env/bin/python' if name=='run_fj_inference.py' else sys.executable
 print('Running',name,flush=True)
 subprocess.run([py,str(r/name)],check=True)
print('Figures and LaTeX regenerated. Compile preview.tex with pdflatex twice to rebuild PDF.')

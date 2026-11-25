"""Sequential fresh training and inference. Existing results require moving aside."""
import os,sys,subprocess
from pathlib import Path
R=Path(__file__).resolve().parent
fj=os.environ.get('FJ_PYTHON',str(R.parent/'certification_50pct/fj-env/bin/python'))
bc=os.environ.get('BC_PYTHON',str(R/'bc-env/bin/python'))
if list((R/'baseline_results').glob('*factorjoin.json')) or list((R/'baseline_results').glob('*bayescard.json')):
 raise SystemExit('Move baseline_results aside to preserve previous evidence before rerunning.')
subprocess.run([sys.executable,str(R/'prepare_baselines.py')],check=True)
for name in ['imdb_1pct','tpch_0.01','tpch_0.1']:
 for py,script,extra in [(fj,'run_factorjoin_baseline.py',[]),(fj,'run_factorjoin_baseline.py',['--repair-bin-zero']),(bc,'run_bayescard_baseline.py',[])]:
  env=dict(os.environ,PYTHONHASHSEED='0');subprocess.run([py,str(R/script),name,*extra],env=env,check=True)
subprocess.run([sys.executable,str(R/'analyze_baselines.py')],check=True)
subprocess.run([sys.executable,str(R/'write_baseline_section.py')],check=True)

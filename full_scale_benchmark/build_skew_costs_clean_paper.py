"""Build and render all requested SKEW additions in the coordinated window."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'output/pdf/profile_partitions_clean_source'
ack=json.loads((ROOT/'full_scale_benchmark/results/skew_prep_coordination_20261127.json').read_text())
assert ack['status']=='held_at_safe_boundary'
subprocess.run([shutil.which('tectonic'),'--only-cached','--keep-logs','--keep-intermediates','main.tex'],cwd=OUT,check=True)
subprocess.run([sys.executable,str(ROOT/'full_scale_benchmark/verify_skew_costs_clean_paper.py')],cwd=ROOT,check=True)

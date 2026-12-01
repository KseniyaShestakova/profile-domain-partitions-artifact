"""Compile/render the Table 4 update only in the coordinated exclusive window."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
ack=json.loads((ROOT/'full_scale_benchmark/results/skew_partitions_coordination_20261126.json').read_text())
assert ack['status']=='held_at_safe_boundary',ack
subprocess.run([shutil.which('tectonic'),'--only-cached','--keep-logs','--keep-intermediates','main.tex'],cwd=OUT,check=True)
subprocess.run([sys.executable,str(ROOT/'full_scale_benchmark/verify_skew_partitions_clean_paper.py')],cwd=ROOT,check=True)

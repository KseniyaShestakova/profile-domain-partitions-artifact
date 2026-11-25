"""Rebuild the consolidated November 3 report from its ordered evidence list."""
import json
from pathlib import Path
import subprocess
import sys
here=Path(__file__).resolve().parent
roots=json.loads((here/'results/report_inputs.json').read_text())
subprocess.run([sys.executable,str(here/'report.py'),*[str(here/'results'/r) for r in roots],
                '--destination',str(here/'results/comparison.md')],check=True)

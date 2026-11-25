"""Run fixed-input C++/Python parity checks and save an auditable summary."""
import argparse
import csv
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path
from build_paths import executable

ROOT = Path(__file__).resolve().parents[2]
CPP = ROOT / 'cpp'
parser = argparse.ArgumentParser()
parser.add_argument('--skip-export', action='store_true')
parser.add_argument('--binary', type=Path, default=executable('cardest_verify'))
args = parser.parse_args()
if not args.skip_export:
    subprocess.run([sys.executable, str(CPP / 'tools/export_python_fixtures.py')], check=True)
summary = {'platform': platform.platform(), 'python': sys.version, 'rtol': 1e-8, 'atol': 1e-6,
           'binary_sha256': hashlib.sha256(args.binary.read_bytes()).hexdigest(), 'seeds': []}
for seed in [17, 29, 43]:
    fixture = CPP / 'fixtures'
    output = fixture / f'results_{seed}.csv'
    with output.open('w') as stream:
        subprocess.run([str(args.binary), str(fixture / f'synopsis_{seed}.txt'), str(fixture / f'queries_{seed}.txt')], stdout=stream, check=True)
    with output.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 235 and all(row['passed'] == '1' for row in rows)
    summary['seeds'].append({'seed': seed, 'block_comparisons': sum(row['mode']=='0' for row in rows),
                             'exact_key_comparisons': sum(row['mode']=='1' for row in rows),
                             'failed': sum(row['passed']!='1' for row in rows),
                             'max_absolute_error': max(float(row['absolute_error']) for row in rows),
                             'max_relative_error': max(float(row['absolute_error']) / max(abs(float(row['python'])), 1e-300) for row in rows)})
summary['fixture_manifest'] = json.loads((CPP / 'fixtures/manifest.json').read_text())
(CPP / 'verification.json').write_text(json.dumps(summary, indent=2))
print(json.dumps(summary['seeds'], indent=2))

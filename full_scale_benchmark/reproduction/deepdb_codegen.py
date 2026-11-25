"""Build and validate DeepDB's published generated C++ inference pipeline."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import sysconfig
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('artifact', type=Path)
args = p.parse_args()
artifact = args.artifact.resolve()
source = artifact / 'source'
manifest = json.loads((artifact / 'manifest.json').read_text())
record_path = artifact / 'generated_inference.json'
if record_path.exists():
    raise FileExistsError(record_path)
records = []
model = artifact / 'models/ensemble_join_3_budget_5_10000000.pkl'
includes = subprocess.check_output([sys.executable, '-m', 'pybind11', '--includes'], text=True).split()
binary = source / ('optimized_inference' + sysconfig.get_config_var('EXT_SUFFIX'))
compile_command = ['c++', '-O3', '-shared', '-std=c++11', '-ftemplate-depth=2048', '-fPIC', *includes, 'optimized_inference.cpp', '-o', str(binary)]
if sys.platform == 'darwin':
    compile_command[1:1] = ['-undefined', 'dynamic_lookup']
infer = list(next(s['command'] for s in manifest['stages'] if s['name'] == 'infer' and s['status'] == 'exited_successfully'))
infer[infer.index('--target_path')+1] = str(artifact / 'estimates_generated.csv')
infer.append('--use_generated_code')
for name, command in [
    ('code_generation', [sys.executable, 'maqp.py', '--code_generation', '--ensemble_path', str(model)]),
    ('compilation', compile_command), ('inference', infer)]:
    start = time.perf_counter()
    with (artifact / (name + '_generated.log')).open('w') as log:
        run = subprocess.run(command, cwd=source, stdout=log, stderr=subprocess.STDOUT)
    records.append({'stage': name, 'command': command, 'wall_seconds': time.perf_counter()-start, 'exit_code': run.returncode})
    record_path.write_text(json.dumps({'stages': records, 'validated': False}, indent=2))
    if run.returncode:
        raise SystemExit('Failed stage: ' + name)
with (artifact / 'estimates.csv').open() as stream:
    interpreted = list(csv.DictReader(stream))
with (artifact / 'estimates_generated.csv').open() as stream:
    generated = list(csv.DictReader(stream))
if len(interpreted) != 70 or len(generated) != 70:
    raise ValueError('Incomplete JOB-light coverage')
differences = []
for old, new in zip(interpreted, generated):
    if old['query'] != new['query'] or old['query_no'] != new['query_no']:
        raise ValueError('Query mismatch')
    a, b = float(old['cardinality_predict']), float(new['cardinality_predict'])
    differences.append(abs(a-b)/max(1., abs(a)))
result = {'stages': records, 'queries': 70, 'max_relative_difference': max(differences),
          'validated': all(d < 1e-6 for d in differences),
          'binary_bytes': binary.stat().st_size,
          'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(),
          'preprocessing_note': 'Code generation and compilation are additional deployable-model preprocessing costs; report separately and in total.'}
record_path.write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=2))
if not result['validated']:
    raise SystemExit('Generated/interpreted prediction parity failed')

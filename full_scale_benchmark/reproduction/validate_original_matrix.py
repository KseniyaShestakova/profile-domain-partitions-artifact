"""Validate all completed original transfers in isolated import processes."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'full_scale_benchmark/results/original_matrix_20261112'
records = []
for result in sorted(BASE.glob('*/*/*/result.json')):
    data = json.loads(result.read_text())
    if data.get('stage') != 'finished' or not any(r.get('estimate') is not None for r in data['rows']):
        continue
    prior=result.parent/'original_validation.json'
    if prior.exists() and json.loads(prior.read_text())['source_result_sha256']==hashlib.sha256(result.read_bytes()).hexdigest():
        records.append(dict(result=str(result),exit_code=0,reused_validation=True))
        continue
    if data['method'] in ('price','lpbound'):
        evidence=dict(source_result_sha256=hashlib.sha256(result.read_bytes()).hexdigest(),
                      dataset=data['dataset'],method=data['method'])
        if data['method']=='price':
            vendor=ROOT/'full_scale_benchmark/vendor/PRICE';source=result.parent/'original_source'
            files=list(source.rglob('*.py'))
            for path in files:
                assert path.read_bytes()==(vendor/path.relative_to(source)).read_bytes(),path
            metadata=Path(data['metrics']['column_metadata_source'])
            copies=list(source.glob('datas/statistics/test/*/abbrev_col_type.pkl'))
            assert len(copies)==1 and copies[0].read_bytes()==metadata.read_bytes()
            evidence.update(verified_source_files=len(files),column_metadata_kind=data['metrics'].get('column_metadata_kind','published'),column_metadata_copy_verified=True,
                            published_column_metadata_verified=data['metrics'].get('column_metadata_kind','published')=='published')
            if data['metrics'].get('column_metadata_kind')=='supplied_schema':
                from price_common_subset import fingerprint
                from repro_paths import artifact_path
                for row in data['rows']:
                    assert fingerprint(row['sql'])==fingerprint(row['feature_sql']),row['index']
                for name,info in data['metrics']['state_files'].items():
                    state=artifact_path(name)
                    assert state.stat().st_size==info['bytes']
                    assert hashlib.sha256(state.read_bytes()).hexdigest()==info['sha256']
                evidence.update(sql_transport_checks=len(data['rows']),state_hashes_verified=True)
        else:
            vendor=ROOT/'full_scale_benchmark/vendor/LpBound'
            provenance=json.loads((result.parent/'lpbound_source_provenance.json').read_text())
            for name,digest in provenance['files'].items():
                assert hashlib.sha256((vendor/name).read_bytes()).hexdigest()==digest,name
            evidence.update(verified_source_files=len(provenance['files']),commit=provenance['commit'])
        (result.parent/'original_validation.json').write_text(json.dumps(evidence,indent=2)+'\n')
        records.append(dict(result=str(result),exit_code=0))
        print(result.parent,0,flush=True)
        continue
    if not (result.parent / 'source_provenance.json').exists():
        continue
    log = result.parent / 'validation.log'
    with log.open('w') as stream:
        code = subprocess.run([sys.executable, str(Path(__file__).with_name('validate_original_transfer.py')),
                               str(result)], stdout=stream, stderr=subprocess.STDOUT).returncode
    records.append(dict(result=str(result), exit_code=code, log=str(log)))
    print(result.parent, code, flush=True)
(BASE / 'source_validation.json').write_text(json.dumps(records, indent=2)+'\n')
if any(r['exit_code'] for r in records):
    raise SystemExit(1)

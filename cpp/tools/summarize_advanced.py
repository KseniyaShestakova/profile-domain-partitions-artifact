"""Aggregate matched-input native/Python experiments without selecting winners."""
import json,platform,sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'cpp/benchmarks/advanced'
records=[]
for path in sorted(OUT.glob('*.json')):
    if path.stem in ('summary','validation'):continue
    data=json.loads(path.read_text())
    if 'configs' not in data:continue
    for method in sorted({c['partition'] for c in data['configs']}):
        configs=[c for c in data['configs'] if c['partition']==method]
        q=np.concatenate([c['qerrors'] for c in configs]);heldout=np.concatenate([c['qerrors'][1::2] for c in configs])
        py=np.concatenate([c['python_inference_seconds'] for c in configs]);cpp=np.concatenate([c['native_inference_seconds'] for c in configs])
        fit=data['fits'].get(method.removeprefix('native_'),{}) if method.startswith('native_') else {}
        record=dict(dataset=data['dataset'],partition=method,sampling=configs[0]['sampling'],
            queries=len(configs[0]['estimates']),seeds=[c['seed'] for c in configs],payload_mib=configs[0]['payload_bytes']/2**20,
            median_q=float(np.median(q)),p95_q=float(np.quantile(q,.95)),heldout_median_q=float(np.median(heldout)),heldout_p95_q=float(np.quantile(heldout,.95)),
            false_zeros=sum(c['false_zeros'] for c in configs),python_inference_ms=float(np.median(py)*1000),native_inference_ms=float(np.median(cpp)*1000),
            inference_speedup=float(np.median(py)/np.median(cpp)),
            python_sample_seconds=float(np.median([c['python_sampling_seconds'] for c in configs])),
            native_sample_seconds=float(np.median([c['native_sampling_seconds'] for c in configs])),
            max_relative_difference=max(c['max_relative_difference'] for c in configs))
        if fit:
            record['python_preprocessing_seconds']=data['features']['python_seconds']+fit['python_portable_seconds']+data['contexts']['python_seconds']+record['python_sample_seconds']
            record['native_preprocessing_seconds']=data['features']['native_seconds']+fit['native_fit_seconds']+data['contexts']['native_seconds']+record['native_sample_seconds']
            record['preprocessing_speedup']=record['python_preprocessing_seconds']/record['native_preprocessing_seconds']
            record['python_fit_seconds']=fit['python_portable_seconds'];record['native_fit_seconds']=fit['native_fit_seconds']
        records.append(record)
summary={'environment':{'platform':platform.platform(),'python':sys.version,'threads':1},'records':records,
    'scope':'K=64, at most 8192 rows/table; matched portable partitions and portable sampled rows; one preprocessing measurement and three seeds, seven inference repetitions; common ingestion/schema encoding/materialization excluded; byte counts are logical payload, not process RSS',
    'important':'The portable Gram/Lloyd fitter and SplitMix sampler are NEW backends with independent Python references. They do not claim to reproduce sklearn/NumPy RNG bit-for-bit. Legacy maps are separate controls; sklearn model replay includes verified floating-point tie decisions. Full IMDb historical float32 maps are imported, not refitted.'}
(OUT/'summary.json').write_text(json.dumps(summary,indent=2))
lines=['Matched C++ / Python implementation benchmark','',summary['scope'],summary['important'],'',
       'Primary fixed configuration: native degree-preserved partition + workload-block sampling.','Dataset | MiB | q median/p95 | heldout median/p95 | Python/C++ preprocessing s | Python/C++ inference ms | inference speedup']
for r in records:
    if r['partition']!='native_degree_preserved':continue
    lines.append(f"{r['dataset']} | {r['payload_mib']:.3f} | {r['median_q']:.4f}/{r['p95_q']:.4f} | {r['heldout_median_q']:.4f}/{r['heldout_p95_q']:.4f} | {r['python_preprocessing_seconds']:.3f}/{r['native_preprocessing_seconds']:.3f} | {r['python_inference_ms']:.4f}/{r['native_inference_ms']:.4f} | {r['inference_speedup']:.2f}x")
lines += ['','All configurations: dataset | partition | sampler | q median/p95 | false zeros | max relative prediction difference']
for r in records:lines.append(f"{r['dataset']} | {r['partition']} | {r['sampling']} | {r['median_q']:.4f}/{r['p95_q']:.4f} | {r['false_zeros']} | {r['max_relative_difference']:.3g}")
lines += ['','Workload predicates use even queries for training and odd queries for holdout. Holdout queries may reuse predicates; this is not unseen-template generalization.',
          'Budget equality is for block count/retained rows and array payload. Native validity masks add up to one bit per column/row; Preprocessor reports them and enforces an optional retained-byte cap. Compiler workspaces, profile matrices and allocator overhead are not persistent model payload.',
          'FastEstimator compilation/cache construction is recorded separately in raw results. Both inference paths consume prepared queries and cached block IDs; both rebuild filtered counts for every call. No result cache is used.',
          'Native dense inference supports up to two query variables within the entry cap. Other queries use the unchanged general sparse evaluator; no speedup is claimed there.',
          'Preprocessing totals sum profile collection, fitting, both context builders and one sampling run. Both use the same Python ingestion/schema driver in this benchmark. These are in-memory component timings, not a complete CSV-to-synopsis benchmark.',
          'Sampling timings compare the same portable draw algorithm. Python implements its portable RNG loop in Python, whereas its historical NumPy sampler uses different draws; the sampling speedup is not a drop-in same-seed NumPy claim.']
(OUT/'report.txt').write_text('\n'.join(lines)+'\n');print('\n'.join(lines[:12]))

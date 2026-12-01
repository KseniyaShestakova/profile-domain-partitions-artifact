"""SKEW Table 6 supplement using the unchanged ten-seed measurement functions."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1];HERE=Path(__file__).resolve().parent
OUT=HERE/'frequency_ten_seeds_20261127';DATA=ROOT/'datasets/SKEW'
ACK=ROOT/'full_scale_benchmark/results/skew_prep_coordination_20261127.json'


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def save(path,value):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');tmp.replace(path)


def main():
    assert read(ACK)['status']=='held_at_safe_boundary'
    OUT.mkdir(exist_ok=True);implementation=OUT/'implementation';implementation.mkdir(exist_ok=True)
    historical=ROOT/'full_scale_benchmark/results/count_providers_ten_seeds_20261125/protocol.json'
    original=read(historical)
    for name,digest in original['implementation_hashes'].items():
        path=ROOT/name;assert sha(path)==digest,name
        if '/build-historical/' in name:
            target=implementation/path.name
            if not target.exists():shutil.copy2(path,target)
            assert sha(target)==digest
    os.environ['CARDEST_BUILD_DIR']=str(implementation)
    for name in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:os.environ[name]='1'
    sys.path[:0]=[str(HERE),str(ROOT/'full_scale_benchmark')]
    import count_providers_ten_seeds as original_runner
    import data
    import ctypes as C
    import duckdb
    import pandas as pd
    from conditional_reference import verify_summaries
    import native_api as native
    original_runner.DATASETS=(*original_runner.DATASETS,'SKEW')
    original_runner.INITIAL_CAPS['SKEW']=10000
    manifest=read(DATA/'manifest.json')
    tables={t:pd.read_csv(DATA/m['path']) for t,m in manifest['tables'].items()}
    for t,m in manifest['tables'].items():assert sha(DATA/m['path'])==m['csv_sha256']
    source=OUT/'source.bin';roles={'key':[(t,'k') for t in tables]}
    if not source.exists():original_runner.full.write_source(source,tables,roles,{})
    reference=ROOT/'skew2_study/partitions_20261126/degree_preserved'
    assert sha(source)==sha(reference/'source.bin')
    full_maps,_=original_runner.full.read_synopsis(reference/'partition_reference.bin')
    role_file=OUT/'roles.txt'
    role_file.write_text('1\n'+json.dumps('key')+' 3\n'+''.join(json.dumps(t)+' '+json.dumps('k')+'\n' for t in tables))
    selected=read(ROOT/'skew2_study/results_20261126/seed17_rho0.95_beta0.5/spectral_cc/attempt01/result.json')
    cap=selected['metrics']['synopsis_budget_bytes']
    queries=[dict(index=q['query'],sql=q['sql'],truth=q['truth']) for q in manifest['rows']]
    protocol=dict(dataset='SKEW',dataset_manifest_sha256=sha(DATA/'manifest.json'),seeds=list(original_runner.SEEDS),
        methods=list(original_runner.METHODS),synopsis_budget_bytes=cap,source_fixture_sha256=sha(source),
        historical_protocol_sha256=sha(historical),historical_implementation_hashes=original['implementation_hashes'],
        wrapper_sha256=sha(__file__),ce_warmups=2,ce_repeats=7,builds_per_method_seed=1,
        aggregation=original['aggregation'],byte_matching=original['byte_matching'],build_boundary=original['build_boundary'])
    hashes=dict(original['implementation_hashes'],**{str(Path(__file__).relative_to(ROOT)):sha(__file__)})
    save(OUT/'protocol.json',protocol)
    native.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)];native.lib.ce_session_open.restype=C.c_int
    native.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes=[C.c_void_p];native.lib.ce_session_close.restype=None
    records=[]
    with duckdb.connect() as db:
        db.execute('SET threads=1')
        for t,frame in tables.items():db.register(t,frame)
        for index,seed in enumerate(original_runner.SEEDS):
            assert read(ACK)['status']=='held_at_safe_boundary'
            directory=OUT/str(seed)
            record=original_runner.run_seed('SKEW',seed,index,directory,source,roles,role_file,cap,full_maps,queries,hashes)
            assert record['status']=='complete'
            _,evidence=verify_summaries(db,Path(record['final_builds']['conditional']['state']+'.counts'),full_maps)
            save(directory/'sql_summary_validation.json',evidence)
            records.append(dict(seed=seed,path=str(directory/'result.json'),sha256=sha(directory/'result.json')))
            save(OUT/'progress.json',dict(completed_seed_rounds=len(records),expected=10,records=records))
    from frequency_reporting import report
    report(OUT)


if __name__=='__main__':main()

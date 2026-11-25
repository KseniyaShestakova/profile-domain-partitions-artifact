"""Fresh upstream IMDb-light CLI pipeline; only CSV transport is patched."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=args.resume)
    source = out / 'source'
    manifest_path = out / 'manifest.json'
    if not args.resume:
        pin = json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())['FactorJoin']
        original = ROOT / pin['path']
        assert subprocess.check_output(['git','-C',str(original),'rev-parse','HEAD'],text=True).strip() == pin['commit']
        archive = out/'source.tar'
        with archive.open('wb') as f:
            subprocess.run(['git','-C',str(original),'archive','HEAD'],stdout=f,check=True)
        source.mkdir()
        subprocess.run(['tar','-xf',str(archive),'-C',str(source)],check=True)
        path = source/'Join_scheme/data_prepare.py'
        before = path.read_bytes()
        old = b'pd.read_csv(table_obj.csv_file_location, sep="|")'
        new = b'pd.read_csv(table_obj.csv_file_location, header=None, escapechar="\\\\", encoding="utf-8")'
        assert before.count(old) == 1
        path.write_bytes(before.replace(old,new))
        queries = json.loads((ROOT/'imdb_full_study/queries.json').read_text())
        (out/'queries.sql').write_text('\n'.join(q['sql'] for q in queries)+'\n')
        # Upstream inference ignores its truth-path argument and reads this name.
        (source/'true_cards_joblightranges.csv').write_text('True cardinality\n'+'\n'.join(str(q['truth']) for q in queries)+'\n')
        (out/'models').mkdir()
        manifest = dict(method='FactorJoin',source=pin,source_archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
            dataset='imdb_full',configuration='imdb-light/fixed_start_key/200 bins/n_dim_dist=2/get_bin_means/seed0',
            adaptations=[dict(path=str(path),before_sha256=hashlib.sha256(before).hexdigest(),
                after_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),old=old.decode(),new=new.decode(),
                reason='Original converter expects pipe-separated headered export; local original IMDb files are headerless comma-separated CSV with backslash escapes. All original schema projection and encoding logic retained.'),
                'Common 70-query JOB-light workload and matching truths supplied; original converter and inference CLI retain their JOBLightRanges filenames.'],stages=[])
    else:
        manifest = json.loads(manifest_path.read_text())
    prefix = [sys.executable,'run_experiment.py','--dataset','imdb-light']
    stages = [
        ('preprocess',prefix+['--preprocess_data','--data_path',str(ROOT/'full_scale_benchmark/reproduction/data/imdb/{}.csv'),'--query_file_location',str(out/'queries.sql'),'--save_folder',str(out/'data')]),
        ('train',prefix+['--generate_models','--data_path',str(out/'data/{}.csv'),'--model_path',str(out/'models'),'--n_dim_dist','2','--n_bins','200','--bucket_method','fixed_start_key','--get_bin_means']),
        ('infer',prefix+['--evaluate','--model_path',str(out/'models/model_imdb-light_fixed_start_key_200.pkl'),'--query_file_location',str(out/'data/JOBLightRangesQueries.sql')])]
    env = os.environ.copy()
    env.update(PYTHONPATH=str(ROOT/'full_scale_benchmark/reproduction/deps_factorjoin'),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONHASHSEED='0')
    for name,command in stages:
        if any(s['name']==name and s.get('exit_code')==0 for s in manifest['stages']):continue
        record=dict(name=name,command=command,status='running');manifest['stages'].append(record)
        manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')
        print('START',name,flush=True)
        tick=time.perf_counter()
        with (out/(name+f"_{len(manifest['stages'])}.log")).open('w') as log:
            child=subprocess.run(command,cwd=source,env=env,stdout=log,stderr=subprocess.STDOUT)
        record.update(wall_seconds=time.perf_counter()-tick,exit_code=child.returncode,status='exited_successfully' if child.returncode==0 else 'failed')
        manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')
        print('END',name,record,flush=True)
        if child.returncode:raise SystemExit(child.returncode)


if __name__=='__main__':main()

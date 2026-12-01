"""Build the supplemental overlay without copying server data or changing old code."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=ROOT/'output/server/cardinality-wanderjoin-budgets.tar.gz')
    a=p.parse_args()
    base=json.loads((HERE/'base_manifest.json').read_text())
    entries={r['path']:r['sha256'] for r in base['files']}
    paths=[p for p in sorted(HERE.iterdir()) if p.is_file() and p.name!='payload.json']
    dependencies=list((ROOT/'full_scale_benchmark/server_native_duckdb').glob('*.py'))
    dependencies += [ROOT/name for name in (
        'full_scale_benchmark/native_optimizer.py','full_scale_benchmark/common.py',
        'full_scale_benchmark/run_one.py','full_scale_benchmark/native_duckdb/connection.py',
        'full_scale_benchmark/native_duckdb/indexed_executor.py',
        'full_scale_benchmark/reproduction/xdb_common.py','full_scale_benchmark/reproduction/xdb_server.py',
        'full_scale_benchmark/reproduction/repro_paths.py','full_scale_benchmark/reproduction/patches/xdb_null_join_key.patch')]
    payload={str(path.relative_to(ROOT)):digest(path) for path in paths}
    for path in dependencies:
        name=str(path.relative_to(ROOT))
        if name not in entries:
            raise ValueError('Dependency absent from old manifest: '+name)
        if digest(path)!=entries[name]:
            raise ValueError('Dependency differs from old campaign: '+name)
        payload[name]=entries[name]
    (HERE/'payload.json').write_text(json.dumps(payload,indent=2)+'\n')
    a.output.parent.mkdir(parents=True,exist_ok=True)
    # Deterministic member timestamps permit stable verification/repackaging.
    with tarfile.open(a.output,'w:gz',compresslevel=6) as archive:
        for path in paths+[HERE/'payload.json']:
            info=archive.gettarinfo(str(path),arcname=str(path.relative_to(ROOT)))
            info.uid=info.gid=0;info.uname=info.gname='';info.mtime=0
            with path.open('rb') as stream:archive.addfile(info,stream)
    a.output.with_name(a.output.name+'.sha256').write_text(digest(a.output)+'  '+a.output.name+'\n')
    print(a.output,a.output.stat().st_size,'bytes',digest(a.output))

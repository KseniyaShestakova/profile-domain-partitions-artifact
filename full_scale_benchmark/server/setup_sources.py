"""Fetch pinned source trees, build isolated PostgreSQL/XDB, write host config."""
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
from freeze import ROOT,HERE


def run(args,**kwargs):subprocess.run(list(map(str,args)),check=True,**kwargs)


def main():
    manifest=json.loads((HERE/'manifest.json').read_text())
    pins=manifest['baseline_pins']
    for name,pin in pins.items():
        if name in ('FLAT','BayesCard_stats'):continue
        path=ROOT/pin['path']
        if not (path/'.git').exists():
            temporary=ROOT/'.server'/('checkout-'+name)
            run(['git','clone',pin['url'],temporary])
            run(['git','-C',temporary,'checkout','--detach',pin['commit']])
            # Upstream repositories include optional dataset symlinks whose
            # targets are intentionally absent from a clean source checkout.
            shutil.copytree(temporary,path,dirs_exist_ok=True,symlinks=True)
        run(['git','-C',path,'cat-file','-e',pin['commit']+'^{commit}'])
        actual=subprocess.check_output(['git','-C',path,'rev-parse','HEAD'],text=True).strip()
        if actual!=pin['commit']:raise ValueError(f'{name}: checkout must be at {pin["commit"]}, found {actual}')
    bc=ROOT/pins['BayesCard']['path']
    if subprocess.run(['git','-C',bc,'cat-file','-e',pins['BayesCard_stats']['commit']+'^{commit}'],capture_output=True).returncode:
        run(['git','-C',bc,'fetch','origin',pins['BayesCard_stats']['commit']])
    # Export the advanced BayesCard source expected by the supplied-schema wrapper.
    bcsource=ROOT/'full_scale_benchmark/results/bayescard_stats_original_20261110/source'
    if not bcsource.exists():
        bcsource.mkdir(parents=True)
        archive=ROOT/'.server/bayescard-stats.tar'
        with archive.open('wb') as f:run(['git','-C',bc,'archive',pins['BayesCard_stats']['commit']],stdout=f)
        run(['tar','-xf',archive,'-C',bcsource])
    for name,pin in [('postgres',manifest['database_source_pins']['postgres']),('xdb',pins['XDB'])]:
        checkout=ROOT/pin['path']
        if not checkout.exists():run(['git','clone',pin['url'],checkout])
        run(['git','-C',checkout,'cat-file','-e',pin['commit']+'^{commit}'])
        source=ROOT/'.server'/f'{name}-source';prefix=ROOT/'.server'/name
        if not source.exists():
            source.mkdir();archive=ROOT/'.server'/f'{name}.tar'
            with archive.open('wb') as f:run(['git','-C',checkout,'archive',pin['commit']],stdout=f)
            run(['tar','-xf',archive,'-C',source])
            if name=='xdb':run(['git','apply',ROOT/'full_scale_benchmark/reproduction/patches/xdb_null_join_key.patch'],cwd=source)
        if not (prefix/'bin/postgres').exists():
            run(['./configure','--prefix='+str(prefix),'--without-readline','--without-zlib', 'CFLAGS=-O2 -fcommon'],cwd=source)
            run(['make','-j4'],cwd=source);run(['make','install'],cwd=source)
        cluster=ROOT/'.server'/f'{name}-data'
        if not cluster.exists():run([prefix/'bin/initdb','-D',cluster,'-A','trust','--encoding=UTF8','--locale=C'])
    conf=json.loads((ROOT/'full_scale_benchmark/reproduction/reproduction.json').read_text())
    conf['tools'].update(python='.server/legacy/bin/python',statistics_python='.server/statistics/bin/python',pg_bin='.server/postgres/bin',xdb_bin='.server/xdb/bin')
    conf['paths'].update(pg_data='.server/postgres-data',xdb_data='.server/xdb-data')
    (ROOT/'.server/reproduction.json').write_text(json.dumps(conf,indent=2)+'\n')
    run([sys.executable,'-c','import numpy,pandas,duckdb,torch,psutil,tables; assert duckdb.__version__=="1.4.5"'])

if __name__=='__main__':main()

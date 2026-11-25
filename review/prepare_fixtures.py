"""Recreate binary source fixtures and verify against archived dataset hashes.

Run with the legacy experiment environment, under benchmark_exclusive.py.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--dataset',choices=('stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds'))
    args=parser.parse_args()
    if not args.dataset:
        for ds in ('stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds'):
            subprocess.run([sys.executable,__file__,'--dataset',ds],check=True,cwd=ROOT)
        return
    sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
    from common import full
    ds=args.dataset
    directory=ROOT/'full_scale_benchmark/results/historical_partitions_optimized_20261124'/ds
    source=directory/'source.bin'
    directory.mkdir(parents=True,exist_ok=True)
    expected=json.loads((directory/'degree_preserved/result.json').read_text())['source_sha256']
    if not source.exists():
        tables,domains,*_=full.bench.study.load(ds)
        full.write_source(source,tables,domains,{})
    h=hashlib.sha256()
    with source.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    assert h.hexdigest()==expected,(ds,h.hexdigest(),expected)
    print(ds,'source fixture verified',flush=True)

if __name__=='__main__':main()

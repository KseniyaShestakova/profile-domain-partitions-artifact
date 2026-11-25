"""Create a portable source/input bundle; exclude old environments and binaries."""
import argparse
import json
from pathlib import Path
import tarfile
from freeze import ROOT,HERE,sha

# Explicit roots for the common loader and its transitive local imports.
SOURCE_DIRS=['full_scale_benchmark','cpp','sampling_study','partition_search','real_ce_benchmark',
 'multidataset_study','financial_study','tpcds_study','imdb_full_study','certification_50pct',
 'small_scale_study','certification_study']


def code_files():
    files=set()
    for folder in SOURCE_DIRS:
        base=ROOT/folder
        for p in base.glob('*.py'):files.add(p)
    for folder in ['full_scale_benchmark/adapters','full_scale_benchmark/reproduction','full_scale_benchmark/server','cpp/tools']:
        files.update((ROOT/folder).glob('*.py'))
        files.update((ROOT/folder).glob('*.sh'))
    for folder in ['cpp/src','cpp/include','cpp/tests','cpp/cmake','cpp/dependencies/eigen-3.4.0/Eigen']:
        files.update(p for p in (ROOT/folder).rglob('*') if p.is_file())
    files.update([ROOT/'cpp/CMakeLists.txt',ROOT/'full_scale_benchmark/sources.json',ROOT/'full_scale_benchmark/reproduction/reproduction.json'])
    files.update((ROOT/'full_scale_benchmark/reproduction/patches').glob('*'))
    files.update((HERE/'locks').glob('*.txt'))
    return sorted(p for p in files if p.is_file())


def lock():
    (HERE/'locks/code.json').write_text(json.dumps([dict(path=str(p.relative_to(ROOT)),sha256=sha(p)) for p in code_files()],indent=2)+'\n')


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path);p.add_argument('--lock-code',action='store_true');a=p.parse_args()
    if a.lock_code:lock();return
    if not a.output:p.error('--output required')
    if a.output.exists():raise FileExistsError(a.output)
    manifest=json.loads((HERE/'manifest.json').read_text())
    from runner import audit
    audit(manifest)
    files=set(code_files());files.update(ROOT/x['path'] for x in manifest['inputs']);files.add(ROOT/manifest['paper']['path'])
    files.update(ROOT/x['path'] for x in manifest.get('supplementary_papers',[]))
    files.update([HERE/'manifest.json',HERE/'locks/code.json',HERE/'README.md',HERE/'AUDIT.md'])
    files.update([ROOT/'full_scale_benchmark/TKHIST.md',HERE/'manifest.before_tkhist_20261123.json'])
    files.add(HERE/'locks/code.before_tkhist_20261123.json')
    # Include the evolving manuscripts alongside the unchanged frozen-paper target.
    files.update((ROOT/'output/pdf').glob('block_point_*.tex'))
    files.add(ROOT/'output/pdf/block_point_estimation.pdf')
    for pattern in ('*.tex','*.bib','*.bst','*.sty','*.cls','*.bbl','main.pdf'):
        files.update((ROOT/'output/pdf/vldb_paper').glob(pattern))
    with tarfile.open(a.output,'w:gz') as archive:
        for file in sorted(files):archive.add(file,arcname=str(file.relative_to(ROOT)),recursive=False)
    print(a.output)

if __name__=='__main__':main()

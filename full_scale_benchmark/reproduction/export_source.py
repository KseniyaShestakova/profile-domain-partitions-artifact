"""Export the original advanced STATS sources to a new training artifact."""
import argparse
import json
import subprocess
from pathlib import Path
from repro_paths import ROOT


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('method', choices=['bayescard_stats', 'deepdb_stats'])
    p.add_argument('--artifact', type=Path, required=True)
    a = p.parse_args()
    repo, commit, label = {
        'bayescard_stats': ('multidataset_study/BayesCard', '9a0b6abf3041cd43dc7db22353993287344496f3', 'BayesCard'),
        'deepdb_stats': ('full_scale_benchmark/vendor/DeepDB', '655ada13a043a4226a239b0c0a65bcdefef87a02', 'DeepDB'),
    }[a.method]
    subprocess.run(['git','-C',str(ROOT/repo),'cat-file','-e',commit+'^{commit}'],check=True)
    a.artifact.mkdir(parents=True,exist_ok=False)
    source = a.artifact/'source'
    source.mkdir()
    archive = a.artifact/'source.tar'
    with archive.open('wb') as stream:
        subprocess.run(['git','-C',str(ROOT/repo),'archive',commit],stdout=stream,check=True)
    subprocess.run(['tar','-xf',str(archive),'-C',str(source)],check=True)
    (a.artifact/'manifest.json').write_text(json.dumps(dict(method=label,source_commit=commit,stages=[]),indent=2)+'\n')


if __name__ == '__main__':
    main()

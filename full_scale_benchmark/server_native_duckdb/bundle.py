"""Bundle exactly the frozen source/input inventory; never old trained models."""
import argparse
import json
from pathlib import Path
import tarfile
from protocol import ROOT, HERE, audit, sha


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    manifest = json.loads((HERE / 'manifest.json').read_text())
    audit(manifest)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents destroying an older deliverable.
    with a.output.open('xb') as destination:
        with tarfile.open(fileobj=destination, mode='w:gz', compresslevel=1) as archive:
            for row in manifest['files']:
                archive.add(ROOT / row['path'], arcname=row['path'], recursive=False)
            archive.add(HERE / 'manifest.json', arcname=str((HERE / 'manifest.json').relative_to(ROOT)), recursive=False)
    digest = sha(a.output)
    a.output.with_suffix(a.output.suffix + '.sha256').write_text(digest + '  ' + a.output.name + '\n')
    print(a.output, digest)

"""Verify public source, input-chunk and selected-evidence release integrity."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def main():
    inventory=json.loads((ROOT/'review/release_manifest.json').read_text())
    for row in inventory['files']:
        path=(ROOT/row['path']).resolve()
        assert path.is_relative_to(ROOT) and path.is_file(),row['path']
        assert path.stat().st_size==row['bytes'],row['path']
        h=hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda:f.read(8<<20),b''):h.update(block)
        assert h.hexdigest()==row['sha256'],row['path']
    print('Verified',len(inventory['files']),'public release files, including input chunks and selected evidence.')
if __name__=='__main__':main()

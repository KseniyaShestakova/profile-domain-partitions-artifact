"""Verify and unpack the versioned input chunks using only Python's stdlib."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()

def main():
    inventory = {r['path']:r for r in json.loads((ROOT/'review/data_inventory.json').read_text())}
    parts = json.loads((ROOT/'data/parts.json').read_text())
    with tempfile.TemporaryFile() as joined:
        for part in parts:
            p = ROOT/part['path']
            assert p.stat().st_size == part['bytes'] and sha(p) == part['sha256'], p
            with p.open('rb') as f: shutil.copyfileobj(f, joined)
        joined.seek(0)
        with tarfile.open(fileobj=joined, mode='r|gz') as archive:
            seen = set()
            for entry in archive:
                assert entry.isfile() and entry.name in inventory and entry.name not in seen, entry.name
                target = ROOT/entry.name
                assert target.resolve().is_relative_to(ROOT), entry.name
                expected = inventory[entry.name]
                assert entry.size == expected['bytes']
                if target.exists():
                    assert sha(target) == expected['sha256'], f'Refusing to overwrite changed input: {entry.name}'
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    tmp = target.with_suffix(target.suffix+'.unpacking')
                    with archive.extractfile(entry) as source, tmp.open('xb') as output:
                        shutil.copyfileobj(source, output)
                    assert sha(tmp) == expected['sha256'], entry.name
                    tmp.replace(target)
                seen.add(entry.name)
            assert seen == set(inventory)
    extra=ROOT/'data/extra.json'
    if extra.exists():
        for item in json.loads(extra.read_text()):
            compressed=ROOT/item['compressed_path']
            assert sha(compressed)==item['compressed_sha256']
            target=ROOT/item['path']
            assert target.resolve().is_relative_to(ROOT)
            if target.exists():
                assert sha(target)==item['sha256']
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                tmp=target.with_suffix(target.suffix+'.unpacking')
                with gzip.open(compressed,'rb') as source,tmp.open('xb') as output:
                    shutil.copyfileobj(source,output)
                assert sha(tmp)==item['sha256']
                tmp.replace(target)
    print(f'Verified {len(seen)} preserved input files and restored oversized text evidence.')

if __name__ == '__main__': main()

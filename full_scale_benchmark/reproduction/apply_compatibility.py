"""Apply narrowly scoped, logged compatibility changes to isolated exports."""
import argparse
import hashlib
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('artifact', type=Path)
args = p.parse_args()
manifest_path = args.artifact / 'manifest.json'
manifest = json.loads(manifest_path.read_text())
if manifest['method'] != 'DeepDB':
    raise ValueError('No compatibility patch defined for this method')
path = args.artifact / 'source/data_preparation/join_data_preparation.py'
before = path.read_bytes()
old = b'next_table_data = df_samples.merge(next_table_data, right_index=True, left_on=left_attribute)'
new = b'next_table_data = df_samples.rename_axis(None).merge(next_table_data, right_index=True, left_on=left_attribute)'
if before.count(old) != 1:
    raise ValueError('Unexpected source or patch already applied')
after = before.replace(old, new)
path.write_bytes(after)
manifest.setdefault('compatibility_patches', []).append({
    'path': str(path), 'before_sha256': hashlib.sha256(before).hexdigest(),
    'after_sha256': hashlib.sha256(after).hexdigest(),
    'old': old.decode(), 'new': new.decode(),
    'reason': 'Pandas rejects a column label that is also the index name. Clear only the left index name; retain all index/column values and the same join keys.'})
manifest_path.write_text(json.dumps(manifest, indent=2))

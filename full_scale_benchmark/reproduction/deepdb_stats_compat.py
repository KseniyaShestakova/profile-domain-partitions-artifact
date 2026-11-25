"""Resolve pandas index-name ambiguity in both original sample-merge branches."""
import argparse
import hashlib
import json
from pathlib import Path

p=argparse.ArgumentParser();p.add_argument('artifact',type=Path);a=p.parse_args()
manifest_path=a.artifact/'manifest.json'
m=json.loads(manifest_path.read_text())
path=a.artifact/'source/data_preparation/join_data_preparation.py'
for key in ('left_attribute','right_attribute'):
    before=path.read_bytes()
    old=('df_samples.merge(next_table_data, right_index=True, left_on='+key+')').encode()
    new=('df_samples.rename_axis(None).merge(next_table_data, right_index=True, left_on='+key+')').encode()
    if new in before:continue
    assert before.count(old)==1
    after=before.replace(old,new);path.write_bytes(after)
    m.setdefault('compatibility_patches',[]).append(dict(path=str(path),old=old.decode(),new=new.decode(),before_sha256=hashlib.sha256(before).hexdigest(),after_sha256=hashlib.sha256(after).hexdigest(),reason='Clear only left index name; preserve all values and explicit join keys for modern pandas.'))
manifest_path.write_text(json.dumps(m,indent=2)+'\n')

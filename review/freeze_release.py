"""Refresh release checksums after an intentional, reviewed public update.

This does not change frozen experiment manifests or numerical measurements.
"""
import hashlib
import json
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(8<<20),b''):h.update(block)
    return h.hexdigest()
def main():
    path=ROOT/'review/export_provenance.json';old=json.loads(path.read_text())
    for row in old:
        source=ROOT/row['path']
        if source.is_file():row['exported_sha256']=sha(source)
    path.write_text(json.dumps(old,indent=2)+'\n')
    names=set(subprocess.check_output(['git','-C',str(ROOT),'ls-files','-co','--exclude-standard','-z']).decode().split('\0'))-{''}
    names.discard('review/release_manifest.json');rows=[]
    for name in sorted(names):
        p=ROOT/name
        if not p.is_file() or not p.resolve().is_relative_to(ROOT):raise ValueError(name)
        if p.stat().st_size>100*2**20:raise ValueError('GitHub file limit: '+name)
        rows.append(dict(path=name,bytes=p.stat().st_size,sha256=sha(p)))
    (ROOT/'review/release_manifest.json').write_text(json.dumps(dict(schema_version=1,repository='https://github.com/KseniyaShestakova/profile-domain-partitions-artifact',paper='review/current_paper.json',files=rows),indent=2)+'\n')
    print('Recorded',len(rows),'release files; frozen experiment manifests unchanged.')
if __name__=='__main__':main()

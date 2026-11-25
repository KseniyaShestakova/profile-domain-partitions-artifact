import json,hashlib,urllib.request,concurrent.futures
from pathlib import Path
root=Path(__file__).resolve().parent
jobs=[]
for f in json.loads((root/'downloads.json').read_text()):jobs.append(dict(path='data/'+f['name'],url=f['url'],sha256=f['sha256']))
for f in json.loads((root/'workload_downloads.json').read_text()):jobs.append(dict(path=f['name'],url=f['url'],sha256=f['sha256']))
def fetch(f):
 p=root/f['path'];p.parent.mkdir(parents=True,exist_ok=True)
 if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest()==f['sha256']:return p.name+' cached'
 with urllib.request.urlopen(f['url'],timeout=60) as r:data=r.read()
 if hashlib.sha256(data).hexdigest()!=f['sha256']:raise RuntimeError('Source version changed: '+f['path'])
 p.write_bytes(data);return p.name+' downloaded'
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
 for message in pool.map(fetch,jobs):print(message)

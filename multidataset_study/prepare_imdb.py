"""Download historical JOB IMDb; retain a deterministic 1% movie-key subdatabase.
This is NOT the original full-data JOB-light benchmark. Counts are recomputed.
"""
from pathlib import Path
import sys,urllib.request,hashlib,tarfile,json,time,argparse
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'benchmark_deps'))
import pandas as pd,numpy as np
R=Path(__file__).resolve().parent
ap=argparse.ArgumentParser();ap.add_argument('--movie-modulus',type=int,default=100);args=ap.parse_args()
if args.movie_modulus<1:raise ValueError('movie-modulus must be positive')
D=R/'imdb';D.mkdir(exist_ok=True)
url='https://event.cwi.nl/da/job/imdb.tgz';archive=R/'imdb.tgz';tmp=R/'imdb.tgz.partial'
if not archive.exists():
 start=time.monotonic();last=start;n=0;h=hashlib.sha256()
 with urllib.request.urlopen(url,timeout=60) as response,tmp.open('wb') as f:
  while True:
   b=response.read(8*1024*1024)
   if not b:break
   f.write(b);h.update(b);n+=len(b)
   if time.monotonic()-last>15:print('download MiB',round(n/2**20),flush=True);last=time.monotonic()
 tmp.rename(archive);(R/'imdb_download.json').write_text(json.dumps(dict(url=url,bytes=n,sha256=h.hexdigest()),indent=2))
expected='25f9d893c54f903366e0c263f88db0d429dbc2b159d4987ebc1e203242a7e988'
h=hashlib.sha256()
with archive.open('rb') as f:
 for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
if h.hexdigest()!=expected:raise RuntimeError('IMDb source checksum differs from the pilot archive')
cols={'title':{0:'id',3:'kind_id',4:'production_year'},'movie_info_idx':{1:'movie_id',2:'info_type_id'},'movie_info':{1:'movie_id',2:'info_type_id'},'cast_info':{2:'movie_id',6:'role_id'},'movie_keyword':{1:'movie_id',2:'keyword_id'},'movie_companies':{1:'movie_id',2:'company_id',3:'company_type_id'}}
meta={'description':__doc__,'selection':f'((movie_id*2654435761) mod 2^32) mod {args.movie_modulus} == 0','retention_modulus':args.movie_modulus,'tables':{}}
with tarfile.open(archive,'r:gz') as tar:
 for member in tar:
  name=Path(member.name).stem
  if name not in cols or not member.isfile():continue
  out=D/(name+'.csv');first=True;rows=0;retained=0
  for chunk in pd.read_csv(tar.extractfile(member),header=None,usecols=list(cols[name]),escapechar='\\',chunksize=250000):
   chunk.columns=[cols[name][i] for i in sorted(cols[name])];key='id' if name=='title' else 'movie_id'
   ids=chunk[key].to_numpy(dtype=np.int64);keep=((ids*2654435761)&0xffffffff)%args.movie_modulus==0
   selected=chunk.loc[keep];selected.to_csv(out,mode='w' if first else 'a',header=first,index=False);first=False;rows+=len(chunk);retained+=len(selected)
  meta['tables'][name]=dict(source_rows=rows,retained_rows=retained,sha256=hashlib.sha256(out.read_bytes()).hexdigest());print(name,rows,retained,flush=True)
assert len(meta['tables'])==6
(D/'manifest.json').write_text(json.dumps(meta,indent=2))

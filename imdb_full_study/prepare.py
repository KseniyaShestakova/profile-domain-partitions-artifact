"""Checksum-verified, projected full IMDb ingestion. No movie-key reduction."""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
from pathlib import Path
import hashlib,tarfile,json,time
import pandas as pd
import duckdb
ROOT=Path(__file__).resolve().parent
archive=ROOT/'data/imdb.tgz'
if not archive.exists():
    partial=ROOT/'data/imdb.tgz.partial'
    digest=hashlib.file_digest(partial.open('rb'),'sha256').hexdigest() if hasattr(hashlib,'file_digest') else None
    if digest is None:
        h=hashlib.sha256()
        with partial.open('rb') as f:
            for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
        digest=h.hexdigest()
    assert digest=='25f9d893c54f903366e0c263f88db0d429dbc2b159d4987ebc1e203242a7e988',digest
    partial.rename(archive)
else:
    h=hashlib.sha256()
    with archive.open('rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
    assert h.hexdigest()=='25f9d893c54f903366e0c263f88db0d429dbc2b159d4987ebc1e203242a7e988'
cols={'title':{0:'id',3:'kind_id',4:'production_year'},'movie_info_idx':{1:'movie_id',2:'info_type_id'},'movie_info':{1:'movie_id',2:'info_type_id'},'cast_info':{2:'movie_id',6:'role_id'},'movie_keyword':{1:'movie_id',2:'keyword_id'},'movie_companies':{1:'movie_id',2:'company_id',3:'company_type_id'}}
target=ROOT/'data/imdb_full.duckdb'
if target.exists():raise SystemExit('Database exists; reuse it rather than overwrite.')
db=duckdb.connect(str(target));db.execute('SET threads=1');db.execute("SET memory_limit='4GB'")
manifest=dict(source='https://event.cwi.nl/da/job/imdb.tgz',sha256='25f9d893c54f903366e0c263f88db0d429dbc2b159d4987ebc1e203242a7e988',retention_modulus=1,tables={})
start=time.perf_counter()
with tarfile.open(archive,'r:gz') as tar:
    for member in tar:
        name=Path(member.name).stem
        if name not in cols or not member.isfile():continue
        rows=0;first=True;t=time.perf_counter()
        for chunk in pd.read_csv(tar.extractfile(member),header=None,usecols=list(cols[name]),escapechar='\\',chunksize=250000):
            chunk.columns=[cols[name][i] for i in sorted(cols[name])]
            for c in chunk:chunk[c]=chunk[c].astype(float)
            db.register('chunk',chunk)
            if first:db.execute('CREATE TABLE '+name+' AS SELECT * FROM chunk');first=False
            else:db.execute('INSERT INTO '+name+' SELECT * FROM chunk')
            rows+=len(chunk);db.unregister('chunk')
        manifest['tables'][name]=dict(rows=rows,seconds=time.perf_counter()-t,columns=list(chunk.columns))
        print(name,rows,flush=True)
assert len(manifest['tables'])==6
manifest['ingestion_seconds']=time.perf_counter()-start
db.close();(ROOT/'source_manifest.json').write_text(json.dumps(manifest,indent=2))

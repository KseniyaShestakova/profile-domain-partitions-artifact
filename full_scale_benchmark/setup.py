"""Explicit setup steps for the multi-baseline integration benchmark."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
SOURCES=json.loads((HERE/'sources.json').read_text())

def run(*args):subprocess.run(list(map(str,args)),check=True)

def fetch():
    for name,source in SOURCES.items():
        destination=ROOT/source['path']
        if not destination.exists():
            run('git','clone',source['url'],destination)
            run('git','-C',destination,'checkout','--detach',source['commit'])
        head=subprocess.check_output(['git','-C',str(destination),'rev-parse','HEAD'],text=True).strip()
        if head!=source['commit']:raise RuntimeError(f'{name}: unexpected revision {head}; existing checkout left unchanged')

def sumrdf():
    destination=HERE/'vendor/SumRDF';destination.mkdir(parents=True,exist_ok=True)
    if not (destination/'sumRDF-bin.jar').exists():
        archive=HERE/'vendor/SumRDF.zip'
        if not archive.exists():
            urllib.request.urlretrieve('https://krr-nas.cs.ox.ac.uk/2017/query-cardinality/SumRDF.zip',archive)
        checksum=hashlib.sha256()
        with archive.open('rb') as stream:
            for chunk in iter(lambda:stream.read(2**20),b''):checksum.update(chunk)
        expected=json.loads((HERE/'sumrdf_source.json').read_text())['sha256']
        if checksum.hexdigest()!=expected:raise ValueError('SumRDF download checksum mismatch')
        with zipfile.ZipFile(archive) as z:
            jars=[name for name in z.namelist() if name.endswith('/sumRDF-bin.jar') or name=='sumRDF-bin.jar']
            if len(jars)!=1:raise ValueError('Unexpected SumRDF archive layout')
            (destination/'sumRDF-bin.jar').write_bytes(z.read(jars[0]))
        with zipfile.ZipFile(destination/'sumRDF-bin.jar') as z:
            for name in z.namelist():
                if name.endswith('.jar'):(destination/Path(name).name).write_bytes(z.read(name))
    run('javac','-cp',str(destination/'*'),HERE/'SumRDFServer.java')

def verify():
    for name,source in SOURCES.items():
        path=ROOT/source['path'];print(name,'present' if path.exists() else 'MISSING',path)
    for tool in ('cmake','java','javac','psql'):print(tool,shutil.which(tool) or 'not on PATH')
    print('Python',sys.version)
    for module in ('numpy','pandas','duckdb','torch','pomegranate','spn','psycopg2','psutil'):
        try:
            imported=__import__(module);print(module,getattr(imported,'__version__','installed'))
        except ImportError:print(module,'MISSING')
    print('FLAT: public FSPN checkout is not a runnable relational FLAT implementation.')

p=argparse.ArgumentParser();p.add_argument('--fetch',action='store_true');p.add_argument('--deps',action='store_true')
p.add_argument('--sumrdf-java',action='store_true');p.add_argument('--verify',action='store_true')
a=p.parse_args()
if a.fetch:fetch()
if a.deps:
    run(sys.executable,'-m','pip','install','--target',HERE/'deps_legacy','--no-deps',
        'ortools==9.10.4067','protobuf==5.29.5','absl-py==2.1.0','immutabledict==4.2.1','bloom-filter==1.3')
if a.sumrdf_java:sumrdf()
if a.verify or not any(vars(a).values()):verify()

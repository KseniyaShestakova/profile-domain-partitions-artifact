"""Official SumRDF through a bag-preserving tuple-to-RDF encoding.

Range predicates are explicitly unsupported, never dropped or approximated.
"""
import os
import subprocess
import time
from pathlib import Path
import numpy as np
from common import ROOT


def iri(value):
    return '<urn:ce:value:'+float(value).hex()+'>'


class Estimator:
    def __init__(self,tables,domains,training,directory,config):
        jar=ROOT/'full_scale_benchmark/vendor/SumRDF'
        helper=ROOT/'full_scale_benchmark'
        if not (helper/'SumRDFServer.class').exists():raise FileNotFoundError('Compile SumRDFServer.java using setup.py --sumrdf-java')
        self.log=(directory/'sumrdf-server.log').open('w')
        graph=directory/'graph.ttl';tick=time.perf_counter()
        with graph.open('w') as f:
            for table,df in tables.items():
                cols=list(df.columns)
                for row,values in enumerate(df.itertuples(index=False,name=None)):
                    subject=f'<urn:ce:row:{table}:{row}>'
                    f.write(f'{subject} <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <urn:ce:table:{table}> .\n')
                    for col,value in zip(cols,values):
                        if np.isfinite(value):f.write(f'{subject} <urn:ce:column:{table}:{col}> {iri(value)} .\n')
        conversion=time.perf_counter()-tick
        self.process=subprocess.Popen(['java','-Xmx6g','-cp',str(helper)+os.pathsep+str(jar/'*'),'SumRDFServer',str(graph),str(directory/'summary.bin'),'20000'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,text=True,bufsize=1)
        ready=self.process.stdout.readline().strip().split('\t')
        if not ready or ready[0]!='READY':raise RuntimeError('SumRDF failed during construction; see sumrdf-server.log')
        self.metrics=dict(preprocessing_seconds=conversion+float(ready[1]),rdf_conversion_seconds=conversion,
                          random_seed=None,seed_note='Official MinHash artifact constructs an unseeded Java Random',
                          serialized_state_bytes=int(ready[2]),state_size_kind='summary plus resource dictionary',
                          config='official SumRDF v0.1; 20000 summary-edge target; tuple identity preserves multiplicity; equality predicates only; 6GiB JVM heap')
    def estimate(self,query):
        triples=[]
        for i,(table,cols,axes,preds) in enumerate(query[0]):
            row=f'?r{i}';triples.append(f'{row} <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <urn:ce:table:{table}> .')
            for col,axis in zip(cols,axes):triples.append(f'{row} <urn:ce:column:{table}:{col}> ?v{axis} .')
            for col,op,value in preds:
                if op is not np.equal:raise NotImplementedError('SumRDF BGP artifact does not support SQL range/inequality filters')
                triples.append(f'{row} <urn:ce:column:{table}:{col}> {iri(value)} .')
        self.process.stdin.write('SELECT * WHERE { '+' '.join(triples)+' }\n');self.process.stdin.flush()
        line=self.process.stdout.readline().strip().split('\t')
        if len(line)!=2 or line[0]!='RESULT':raise RuntimeError('SumRDF: '+' '.join(line))
        return float(line[1])
    def close(self):
        if hasattr(self,'process'):
            self.process.stdin.close()
            try:self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
        self.log.close()

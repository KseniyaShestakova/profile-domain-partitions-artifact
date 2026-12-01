"""Retain completed one-thread query samples from an interrupted attempt."""
import copy
import json
from pathlib import Path
from protocol import sha


def retainable(row):
    warmups=row.get('warmups',[]);timed=row.get('end_to_end',[])
    return (len(warmups)==1 and len(timed)<=3 and
        all(s.get('status')=='ok' and s.get('truth_verified') and
            s.get('native_engine',{}).get('threads')==1 and s['result_count']==row['truth']
            for s in warmups+timed) and
        [s['repetition'] for s in timed]==list(range(len(timed))))


def load(spec_path,identities,job):
    spec=json.loads(Path(spec_path).read_text());source=Path(spec['source'])
    if sha(source)!=spec['source_sha256']:raise ValueError('Completion source changed')
    data=json.loads(source.read_text())
    if (data['dataset'],data['method'])!=(job['dataset'],job['method']):raise ValueError('Completion source method/dataset differs')
    expected={r['index']:r for r in identities};kept={}
    for row in data['rows']:
        if {k:row[k] for k in ('index','sql','truth')}!=expected[row['index']]:raise ValueError('Completion workload differs')
        if retainable(row):kept[row['index']]=copy.deepcopy(row)
    spec['retained_query_indices']=sorted(kept)
    spec['retained_timed_repetitions']=sum(len(r['end_to_end']) for r in kept.values())
    spec['policy']='Preserve completed one-thread samples verbatim; rebuild model preprocessing; execute only missing query repetitions'
    return spec,kept


def validate(record):
    spec=record.get('completion_resume')
    if not spec:return
    source=Path(spec['source'])
    if sha(source)!=spec['source_sha256']:raise ValueError('Original completion evidence changed')
    old=json.loads(source.read_text());new={r['index']:r for r in record['rows']}
    for row in old['rows']:
        if row['index'] not in spec['retained_query_indices']:continue
        if not retainable(row):raise ValueError('Retained sample was not verified one-thread execution')
        merged=new[row['index']]
        if merged['warmups']!=row['warmups'] or merged['end_to_end'][:len(row['end_to_end'])]!=row['end_to_end']:
            raise ValueError('Completed execution samples changed during resume')

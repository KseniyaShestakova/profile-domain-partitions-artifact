"""Declare PRICE statistics for canonical numeric Financial/TPC-H schemas.

No queries or cardinality labels influence this policy. Every supplied numeric
column receives an original histogram. Published discrete-summary and primary-key
declarations are retained where their columns exist, with overlapping lists as
supported by the original artifact (also used for TPC-DS).
"""
import argparse
import hashlib
import json
import pickle
import sys
from pathlib import Path
from repro_paths import ROOT, configure, portable_path


def metadata_for(columns, published, dataset):
    aliases=published['abbrev']
    types={}
    transport={}
    for table,names in columns.items():
        target='order1' if dataset=='financial' and table=='orders' else table.lower()
        mapped=[('district_id' if dataset=='financial' and table=='district' and c=='A1' else c.lower()) for c in names]
        original=published['col_type'][aliases[target]]
        types[aliases[target]]=dict(ctn=mapped,dsct=[c for c in original['dsct'] if c in mapped],PK=[c for c in original['PK'] if c in mapped])
        transport[table]=dict(table=target,columns=dict(zip(names,mapped)))
    return dict(abbrev={v['table']:aliases[v['table']] for v in transport.values()},col_type=types),transport


def main():
    configure()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',required=True,choices=['financial','tpch_0.01','tpch_0.1'])
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
    from common import full
    import pandas as pd
    tables,*_=full.bench.study.load(args.dataset)
    for table,frame in tables.items():
        assert all(pd.api.types.is_numeric_dtype(frame[c]) for c in frame),table
    name='financial' if args.dataset=='financial' else 'tpc_h'
    published=ROOT/'full_scale_benchmark/vendor/PRICE/datas/statistics/pretrain'/name/'abbrev_col_type.pkl'
    metadata,transport=metadata_for({t:list(df.columns) for t,df in tables.items()},pickle.loads(published.read_bytes()),args.dataset)
    args.output.mkdir(parents=True,exist_ok=False)
    (args.output/'abbrev_col_type.pkl').write_bytes(pickle.dumps(metadata,protocol=4))
    (args.output/'metadata.json').write_text(json.dumps(dict(dataset=args.dataset,policy=__doc__,metadata=metadata,transport=transport,
        published_metadata_source=portable_path(published),published_metadata_sha256=hashlib.sha256(published.read_bytes()).hexdigest(),
        generator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()),indent=2)+'\n')
    print(args.output/'abbrev_col_type.pkl')


if __name__=='__main__':main()

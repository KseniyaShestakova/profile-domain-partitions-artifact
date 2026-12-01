"""Separate preparation, same-model parity validation, and native E2E workers."""
import argparse
import os
from pathlib import Path
import sys
import traceback

HERE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(HERE),str(HERE/'reproduction')]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--phase',choices=['prepare','validate','run'],required=True)
    p.add_argument('--dataset',required=True)
    p.add_argument('--artifact',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--index-mode',choices=['none','pk','pk_fk'],default='none')
    a=p.parse_args()
    from native_duckdb.factorjoin_optimized import prepare,validate,load
    from native_duckdb.indexed_worker import configure_diagnostics
    if a.phase!='run':
        try:
            if a.phase=='prepare':prepare(a.dataset,a.artifact)
            else:validate(a.dataset,a.artifact,a.output)
        except BaseException:
            traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
        sys.stdout.flush();sys.stderr.flush();os._exit(0)
    os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY']=str(HERE/'native_duckdb/build/libduckdb.dylib')
    from native_duckdb.indexed_executor import configure
    configure(a.dataset,a.index_mode)
    import run_one
    configure_diagnostics(run_one)
    def factory(tables,domains,training,directory,config):
        return load(a.dataset,a.artifact,tables,domains,training,directory,dict(config,dataset=a.dataset))
    run_one.adapter=lambda method:factory
    args=argparse.Namespace(dataset=a.dataset,method='factorjoin_optimized',output=str(a.output),
        repeats=3,execution_repeats=3,query_timeout=60,limit=0,skip_execution=False,
        allow_inference_policy_change=False,reuse_result=None,resume_result=None,
        walks=1000,seed=17,training_rows=100000,exit_after_final_save=True,index_mode=a.index_mode)
    raise SystemExit(run_one.run(args))


if __name__=='__main__':main()

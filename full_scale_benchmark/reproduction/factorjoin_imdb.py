"""Original IMDb-light FactorJoin in the shared JOB-light optimizer comparison."""
import argparse
import os
import sys
# Match the hash seed of the original CLI training/inference process.
if __name__ == '__main__' and os.environ.get('PYTHONHASHSEED') != '0':
    os.execve(sys.executable, [sys.executable, *sys.argv], dict(os.environ, PYTHONHASHSEED='0'))
from pathlib import Path
from factorjoin_stats import OriginalFactorJoin
import run_one


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact',type=Path,required=True)
    p.add_argument('--output',required=True)
    p.add_argument('--execution-repeats',type=int,default=3)
    p.add_argument('--skip-execution',action='store_true')
    p.add_argument('--limit',type=int,default=0)
    args=p.parse_args()
    run_one.adapter=lambda method:lambda *a:OriginalFactorJoin(*a,artifact=args.artifact.resolve(),
        model_name='model_imdb-light_fixed_start_key_200.pkl',
        implementation='Original IMDb-light schema, fixed_start_key 200 bins, n_dim_dist=2, bin means; only CSV transport patched')
    settings=argparse.Namespace(dataset='imdb_full',method='factorjoin',output=args.output,
        repeats=3,execution_repeats=args.execution_repeats,query_timeout=60.,limit=args.limit,
        skip_execution=args.skip_execution,allow_inference_policy_change=False,reuse_result=None,
        walks=1000,seed=17,training_rows=100000)
    raise SystemExit(run_one.run(settings))


if __name__=='__main__':main()

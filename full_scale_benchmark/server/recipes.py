"""Fresh-build recipes. Paths are expanded only on the execution machine."""
from pathlib import Path
import re


def recipe(root, job, attempt):
    rep=root/'full_scale_benchmark/reproduction'
    py=root/'.server/legacy/bin/python'; stats=root/'.server/statistics/bin/python'
    out=attempt/'evaluation'; artifact=attempt/'training'
    d,m=job['dataset'],job['method']; cfg=job['configuration']; stages=[]; env={}
    def add(script,*args,interpreter=py):
        stages.append([str(interpreter),str(rep/script),*map(str,args)])
    def online(script,*args):add(script,'--artifact',artifact,'--output',out,*args)
    if m in ('block','workload_block','conditional','ours','duckdb'):
        method='duckdb' if m=='duckdb' else 'ours'
        argv=[str(py),str(root/'full_scale_benchmark/run_one.py'),d,method,'--output',str(out)]
        for key in ('seed','repeats','execution_repeats','query_timeout','partition_strategy','sampling_strategy','rows_per_table','synopsis_budget_bytes'):
            if cfg.get(key) is not None:argv += ['--'+key.replace('_','-'),str(cfg[key])]
        for override in cfg.get('table_sample_rows',[]):argv+=['--table-sample-rows',override]
        for table,count in cfg.get('table_rows',{}).items():argv+=['--table-sample-rows',f'{table}={count}']
        argv+=['--preprocess-repeats','0']
        stages.append(argv)
    elif m=='tkhist':
        add('run_tkhist.py','--worker',d,'--output',out,'--grid',cfg['grid'],
            '--topk',cfg['topk'],'--query-timeout',cfg['query_timeout'])
    elif m=='price':
        args=['--datasets',d,'--output',out,'--query-timeout','300']
        metadata=job['reference_metrics'].get('column_metadata_source')
        if metadata:args+=['--column-metadata',root/metadata]
        add('run_price_shared_duckdb.py',*args)
    elif m=='wanderjoin':
        add('xdb_common.py',d,'--output',out,'--budget-ms','100','--initial-samples','100','--execution-repeats',cfg['execution_repeats'])
    elif m=='lpbound':
        if d in ('stats','imdb_full'):
            add('lpbound_stats.py' if d=='stats' else 'prepare_lpbound_imdb.py','--output',artifact,interpreter=stats)
            online('lpbound_common.py','--dataset',d,'--execution-repeats',cfg['execution_repeats'])
        else:
            args=[d,'--output',out]
            enc=job['reference_metrics'].get('numeric_encoding')
            if enc:args+=['--numeric-encoding',enc]
            add('lpbound_transfer.py',*args)
    elif m=='deepdb_relationship':add('original_transfer.py',d,'deepdb','--output',out)
    elif d not in ('stats','imdb_full'):
        if m=='factorjoin':
            policy=re.match(r'(fixed_start_key|greedy|naive)(\d+)',job['reference_metrics']['config'])
            if not policy:raise ValueError('Unrecognized FactorJoin configuration')
            env.update(ORIGINAL_FACTORJOIN_BUCKET=policy[1],ORIGINAL_FACTORJOIN_BINS=policy[2])
        if m=='bayescard' and d.startswith('tpch'):env['ORIGINAL_BAYESCARD_EXPLICIT_TPCH_TYPES']='1'
        add('original_transfer.py',d,m,'--output',out)
    elif m=='factorjoin':
        if d=='stats':add('run_original.py','factorjoin','--dependency-path',root/'full_scale_benchmark/reproduction/deps_factorjoin','--output',artifact)
        else:add('prepare_factorjoin_imdb.py','--output',artifact)
        online('factorjoin_'+('stats' if d=='stats' else 'imdb')+'.py','--execution-repeats',cfg['execution_repeats'])
    elif m=='bayescard':
        if d=='stats':
            add('export_source.py','bayescard_stats','--artifact',artifact)
            add('bayescard_stats_build.py','--artifact',artifact,'--stage','prepare')
            add('bayescard_stats_build.py','--artifact',artifact,'--stage','train','--isolated-table-sets')
            online('bayescard_stats.py','--isolated-table-sets','--execution-repeats',cfg['execution_repeats'])
        else:
            add('run_original.py','bayescard','--data',root/'full_scale_benchmark/reproduction/data/imdb','--output',artifact)
            online('bayescard_imdb.py','--execution-repeats',cfg['execution_repeats'])
    elif m in ('deepdb','deepdb_interpreted'):
        if d=='stats':
            add('export_source.py','deepdb_stats','--artifact',artifact)
            add('deepdb_stats_compat.py',artifact)
            for stage in ('prepare','rdc_samples','train'):add('deepdb_stats_build.py','--artifact',artifact,'--stage',stage)
            online('deepdb_stats.py','--execution-repeats',cfg['execution_repeats'])
        else:
            common_args=['deepdb','--data',root/'full_scale_benchmark/reproduction/data/imdb','--deepdb-count-database',root/'imdb_full_study/data/imdb_full.duckdb','--output',artifact]
            add('run_original.py',*common_args,'--stop-after','preprocess')
            add('apply_compatibility.py',artifact)
            add('run_original.py',*common_args,'--resume')
            if m=='deepdb':add('deepdb_codegen.py',artifact)
            extra=['--interpreted'] if m=='deepdb_interpreted' else []
            online('deepdb_imdb.py','--execution-repeats',cfg['execution_repeats'],*extra)
    else:raise ValueError((d,m,'No faithful recipe'))
    return stages,env

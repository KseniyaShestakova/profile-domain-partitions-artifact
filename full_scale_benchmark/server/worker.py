"""Execute a recipe with frozen workload validation and paper-equivalent compaction."""
import ctypes
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
REP=ROOT/'full_scale_benchmark/reproduction'
sys.path[:0]=[str(REP),str(ROOT/'full_scale_benchmark')]
job=json.loads(Path(sys.argv[1]).read_text())
manifest=json.loads(Path(os.environ['CARDEST_SERVER_MANIFEST']).read_text())
script=sys.argv[2]; arguments=sys.argv[3:]
# Statistics builders use their independent Python/DB environment; they do not
# import the legacy inference harness.
if Path(script).name not in ('lpbound_stats.py','prepare_lpbound_imdb.py','export_source.py','deepdb_stats_compat.py','deepdb_codegen.py','apply_compatibility.py','run_original.py','prepare_factorjoin_imdb.py','bayescard_stats_build.py','deepdb_stats_build.py'):
    import common
    old_load=common.full.bench.study.load
    def checked_load(dataset):
        loaded=old_load(dataset)
        rows=[dict(index=i,sql=common.sql(q),truth=loaded[2][i]['truth']) for i,q in enumerate(loaded[3])]
        if rows != manifest['datasets'][dataset]['queries']:
            raise ValueError('Loaded SQL/truth differs from the frozen clean-paper workload')
        return loaded
    common.full.bench.study.load=checked_load
    import run_one
    original_run=run_one.run
    def configured_run(args):
        # Original wrappers have hard-coded repetition defaults. Set only harness
        # controls from the frozen row, without changing estimator algorithms.
        for key in ('seed','repeats','execution_repeats','query_timeout'):
            if key in job['configuration']:setattr(args,key,job['configuration'][key])
        return original_run(args)
    run_one.run=configured_run
    if job['method'] in ('block','workload_block','conditional','ours'):
        from adapters import local
        original_init=local.Ours.__init__
        def compact_init(self,tables,domains,training,directory,config):
            original_init(self,tables,domains,training,directory,config)
            roles=directory/'roles.txt'
            roles.write_text(str(len(domains))+'\n'+''.join(json.dumps(d)+' '+str(len(bindings))+'\n'+''.join(json.dumps(t)+' '+json.dumps(c)+'\n' for t,c in bindings) for d,bindings in domains.items()))
            output=directory/'compact.bin'
            build=Path(os.environ['CARDEST_BUILD_DIR'])
            result=subprocess.run([str(build/'cardest_compact'),str(directory/('synopsis.bin' if config.get('sampling_strategy','').startswith('conditional') else 'synopsis.txt')),str(roles),str(output)],check=True,capture_output=True,text=True)
            audit=json.loads(result.stdout)
            (directory/'compaction.json').write_text(json.dumps(audit,indent=2))
            self.close();self.handle=ctypes.c_void_p()
            local.native.call('ce_session_open',str(output).encode(),ctypes.byref(self.handle))
            self.metrics['uncompacted_serialized_state_bytes']=self.metrics['serialized_state_bytes']
            self.metrics['serialized_state_bytes']=audit['after_bytes']
            self.metrics['compaction_seconds']=audit['compaction_seconds']
            self.metrics['preprocessing_seconds']+=audit['compaction_seconds']
            self.metrics['state_size_kind']='Compact packed synopsis plus conditional sidecar where present'
            self.metrics['inference_state_path']=str(output)
        local.Ours.__init__=compact_init
sys.argv=[script,*arguments]
runpy.run_path(script,run_name='__main__')

"""Pure-Python contract tests; no query execution or model construction."""
from contextlib import ExitStack, contextmanager
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import campaign
import report
spec=importlib.util.spec_from_file_location('supplemental_wander_worker',HERE/'worker.py')
worker=importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class Contracts(unittest.TestCase):
    def test_fresh_binary_requires_local_receipt_and_frozen_sources(self):
        base = dict(files=[], datasets={}, integration_sources=[dict(path='integration.cpp', sha256='source')])
        documents = {'payload.json': {}, 'base_manifest.json': base,
                     'build_manifest.json': dict(library_sha256='fresh-build', integration_sources=base['integration_sources']),
                     'engine_contract.json': dict(library_sha256='historical-build')}
        def contents(path, *args, **kwargs): return json.dumps(documents[path.name])
        def digest(path): return 'fresh-build' if path.name=='libduckdb.so' else 'source'
        with patch.object(Path, 'read_text', contents), patch.object(Path, 'is_file', return_value=True), \
             patch.object(campaign, 'sha', side_effect=digest), \
             patch.object(campaign.platform, 'system', return_value='Linux'), \
             patch.object(campaign.platform, 'machine', return_value='x86_64'), \
             patch.object(campaign.shutil, 'disk_usage', return_value=types.SimpleNamespace(free=100*2**30)), \
             patch.object(campaign.subprocess, 'run'):
            self.assertEqual(campaign.preflight(), base)
            documents['build_manifest.json']['library_sha256']='wrong-binary'
            with self.assertRaisesRegex(ValueError, 'build receipt'): campaign.preflight()
            documents['build_manifest.json']['library_sha256']='fresh-build'
            documents['build_manifest.json']['integration_sources']=[]
            with self.assertRaisesRegex(ValueError, 'integration'): campaign.preflight()

    def test_eight_jobs_are_distinct_and_preserve_inputs(self):
        base=json.loads((HERE/'base_manifest.json').read_text())
        before=copy.deepcopy(base)
        jobs=campaign.jobs(base)
        self.assertEqual(len(jobs),8)
        self.assertEqual(len({j['id'] for j in jobs}),8)
        self.assertEqual({j['configuration']['wanderjoin_budget_ms'] for j in jobs},{1,10})
        self.assertTrue(all(j['direct'] and j['method']=='wanderjoin' for j in jobs))
        self.assertEqual(base,before)

    def test_budget_reaches_original_xdb_constructor(self):
        calls=[]
        @contextmanager
        def server(directory): yield 'private-test-dsn'
        def xdb(*args,**kwargs): calls.append(kwargs);return object()
        with patch.dict(sys.modules,{'xdb_common':types.SimpleNamespace(XDB=xdb),
                                     'xdb_server':types.SimpleNamespace(server=server)}):
            for budget in (1,10):
                with ExitStack() as stack:
                    worker.make_model({'configuration':{'wanderjoin_budget_ms':budget}},
                                      {},{},[],Path('/tmp'),{},stack,{}, {})
        self.assertEqual([c['budget_ms'] for c in calls],[1,10])
        self.assertTrue(all(c['initial_samples']==100 for c in calls))

    def test_capped_report_uses_query_medians_and_paired_cc(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);home=out/'stats__wanderjoin_1ms';home.mkdir()
            ref=json.loads((HERE/'cc_reference.json').read_text())
            reference=ref['datasets']['stats']['0']
            row=dict(index=0,sql=reference['sql'],truth=reference['truth'],estimate=reference['truth'],
                     estimation_seconds=.002,ce_error=None,warmups=[dict(status='ok')],
                     end_to_end=[dict(status='ok',execution_seconds=1,total_seconds=2),
                                 dict(status='failed_or_timeout',timed_out=True),
                                 dict(status='failed_or_timeout',timed_out=True)])
            d=dict(dataset='stats',method='wanderjoin_1ms',status='complete_with_query_failures',
                   configuration={'wanderjoin_budget_ms':1},rows=[row],total_query_count=146,
                   metrics=dict(preprocessing_seconds=3,serialized_state_bytes=1048576,
                                state_size_kind='retained tables and indexes'))
            path=home/'result.json';path.write_text(json.dumps(d))
            (home/'status.json').write_text(json.dumps(dict(result=str(path.relative_to(out)),
                                                       result_sha256=campaign.sha(path))))
            r=report.report(out)['rows'][0]
            self.assertEqual(r['e2e_ms']['mean'],120000)
            self.assertEqual(r['execution_ms']['mean'],120000)
            self.assertEqual(r['censored_queries'],1)
            self.assertEqual(r['ce_ms']['mean'],2)
            self.assertAlmostEqual(r['e2e_cc_speedup']['workload'],120/reference['total_seconds'])
            self.assertEqual(r['qerror']['geomean'],1)
            self.assertEqual(r['state_mib'],1)

    def test_report_quantiles_and_speedup_direction(self):
        self.assertAlmostEqual(report.quantile([1,2,3],.95),2.9)
        self.assertEqual(report.speedups([(1,2),(2,4)])['geomean'],2)

    def test_plan_comparison_ignores_only_estimate_annotations(self):
        a=[dict(name='SEQ_SCAN ',extra_info={'Table':'r','Estimated Cardinality':'1'},children=[])]
        b=copy.deepcopy(a);b[0]['extra_info']['Estimated Cardinality']='100'
        self.assertEqual(report.plan_hash(a),report.plan_hash(b))
        b[0]['extra_info']['Table']='s'
        self.assertNotEqual(report.plan_hash(a),report.plan_hash(b))


if __name__=='__main__':unittest.main()

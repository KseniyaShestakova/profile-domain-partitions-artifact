"""Offline orchestration tests: no database benchmark or installation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from freeze import ROOT,HERE,sha
from recipes import recipe
from report import summarize,times,generate
from runner import results,save,monitor,verified_complete

class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.manifest=json.loads((HERE/'manifest.json').read_text())
    def test_scope(self):
        m=self.manifest
        self.assertEqual(sum(d['query_count'] for d in m['datasets'].values()),618)
        self.assertEqual(sum(j['suite']=='main' for j in m['jobs']),73)
        self.assertEqual(sum(j['suite']=='partition_ablation' for j in m['jobs']),35)
        self.assertEqual(sum(j['suite']=='tkhist' for j in m['jobs']),7)
        self.assertTrue(all(j['method'] not in ('flat','sumrdf') for j in m['jobs']))
    def test_every_recipe_is_relocatable(self):
        fake=Path('/relocated/checkout')
        for job in self.manifest['jobs']:
            commands,env=recipe(fake,job,Path('/fresh/run')/job['id'])
            self.assertTrue(commands)
            for argv in commands:
                self.assertNotIn('/Users/',json.dumps(argv))
                self.assertTrue((ROOT/Path(argv[1]).relative_to(fake)).is_file(),argv)
                self.assertNotIn('--reuse-result',argv)
            if job['method']=='wanderjoin':self.assertIn('xdb_common.py',commands[-1][1])
            if job['method']=='deepdb_relationship':self.assertIn('original_transfer.py',commands[-1][1])
    def test_recipe_arguments_exist(self):
        import ast
        for job in self.manifest['jobs']:
            for argv in recipe(ROOT,job,Path('/fresh')/job['id'])[0]:
                tree=ast.parse(Path(argv[1]).read_text())
                options={a.value for n in ast.walk(tree) if isinstance(n,ast.Call)
                         and isinstance(n.func,ast.Attribute) and n.func.attr=='add_argument'
                         for a in n.args if isinstance(a,ast.Constant) and isinstance(a.value,str)}
                self.assertFalse([x for x in argv[2:] if x.startswith('--') and x not in options],argv)
    def test_driver_resume_and_explicit_retry(self):
        import os,sys
        from unittest.mock import patch
        import runner
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);out=root/'out';manifest=root/'manifest.json'
            job=dict(id='small__block',dataset='small',method='block',suite='main',configuration={},job_limit_seconds=20,preprocessing_limit_seconds=10)
            query=dict(index=0,sql='select 1',truth=1)
            save(manifest,dict(jobs=[job],datasets={'small':dict(queries=[query],query_count=1)}))
            save(root/'.server/reproduction.json',dict(paths={}))
            calls=[]
            def fake_monitor(argv,log,resources,result_dir,*limits):
                calls.append(result_dir)
                failed=len(calls)==1
                save(result_dir/'small/ours/result.json',dict(dataset='small',method='ours',status='failed' if failed else 'complete',rows=[] if failed else [query]))
                return dict(exit_code=1 if failed else 0,reason=None)
            command=['runner','run','--manifest',str(manifest),'--output',str(out)]
            with patch.dict(os.environ),patch.object(runner,'ROOT',root),patch.object(runner,'audit'),patch.object(runner,'recipe',return_value=([['python','entry.py']],{})),patch.object(runner,'monitor',side_effect=fake_monitor),patch('report.generate'):
                with patch.object(sys,'argv',command):runner.main();runner.main()
                self.assertEqual(len(calls),1)
                self.assertEqual(json.loads((out/job['id']/'status.json').read_text())['status'],'failed')
                with patch.object(sys,'argv',command+['--retry-failed']):runner.main()
                with patch.object(sys,'argv',command):runner.main()
                self.assertEqual(len(calls),2)
                self.assertEqual(len(list((out/job['id']).glob('attempt-*'))),2)
                self.assertTrue((calls[0]/'small/ours/result.json').is_file())
                self.assertEqual(json.loads((out/job['id']/'status.json').read_text())['status'],'complete')
    def test_no_failed_query_in_speedup(self):
        r={'total_query_count':2,'metrics':{},'rows':[
            dict(index=0,sql='a',truth=0,estimate=0,estimation_seconds=.1,end_to_end=[dict(status='ok',total_seconds=2)]),
            dict(index=1,sql='b',truth=5,estimate=10,estimation_seconds=.2,end_to_end=[dict(status='timeout',total_seconds=300)])]}
        s=summarize(r);self.assertEqual(s['ce_coverage'],2);self.assertEqual(s['e2e_coverage'],1)
        self.assertEqual(s['timeout_queries'],1);self.assertEqual(s['qerror']['p50'],1.5)
        self.assertEqual(len(times(r)),1)
    def test_atomic_status_and_result_discovery(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);save(p/'status.json',dict(status='running'));save(p/'status.json',dict(status='failed'))
            self.assertEqual(json.loads((p/'status.json').read_text())['status'],'failed')
            save(p/'evaluation/stats/ours/result.json',dict(dataset='stats',method='ours'))
            self.assertEqual(results(p,dict(dataset='stats',method='conditional'))[1]['method'],'ours')
    def test_resume_verifies_results_and_preserves_failures(self):
        with tempfile.TemporaryDirectory() as d:
            output=Path(d);save(output/'result.json',{'status':'complete'})
            state=dict(status='complete',result='result.json',result_sha256=sha(output/'result.json'))
            self.assertTrue(verified_complete(state,output))
            self.assertFalse(verified_complete({'status':'failed'},output))
            save(output/'result.json',{'status':'changed'})
            with self.assertRaises(ValueError):verified_complete(state,output)
    def test_timeout_retains_resource_log(self):
        import sys
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            r=monitor([sys.executable,'-c','import time;time.sleep(30)'],p/'log',p/'resources',p/'evaluation',.1,20)
            self.assertEqual(r['reason'],'job_time_limit');self.assertNotEqual(r['exit_code'],0)
            self.assertTrue((p/'resources').read_text())
    def test_reference_metrics(self):
        with tempfile.TemporaryDirectory() as d:
            generate(self.manifest,Path(d),reference=True)
            rows=json.loads((Path(d)/'comparison.json').read_text())['rows'];by={r['id']:r for r in rows}
            for j in self.manifest['jobs']:
                if j['suite']!='main':continue
                row=by[j['id']];paper=j['paper_metrics']
                self.assertEqual(row['ce_coverage'],paper['ce_coverage'])
                self.assertEqual(row['e2e_coverage'],paper['e2e_coverage'])
                if paper.get('state_mib') is not None:self.assertEqual(row['synopsis_mib'],paper['state_mib'])
                if paper.get('e2e_ms') is not None:self.assertAlmostEqual(row['e2e_ms']['mean'],paper['e2e_ms'],places=6)
                for got,key in [(row['ce_ms']['p50'],'ce_ms'),(row['qerror']['p50'],'q50'),(row['qerror']['p95'],'q95'),(row['preprocessing_seconds'],'preprocessing_seconds')]:
                    if paper.get(key) is not None:self.assertAlmostEqual(got,paper[key],places=6,msg=j['id']+' '+key)

if __name__=='__main__':unittest.main()

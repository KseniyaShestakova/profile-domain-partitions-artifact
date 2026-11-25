"""Regenerate the whole report in isolation and compare with published evidence.

Run under benchmark_exclusive.py. No measurements, source results or published
LaTeX/PDF files are overwritten. The output is a validation workspace, not a run.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import traceback
from repro_paths import ROOT, configure, settings, location, artifact_path, portable_path, executable


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(2**20),b''): h.update(chunk)
    return h.hexdigest()


def equal_numbers(a,b,where=''):
    if isinstance(a,dict):
        assert isinstance(b,dict) and set(a)==set(b),where
        for key in a: equal_numbers(a[key],b[key],where+'/'+str(key))
    elif isinstance(a,list):
        assert isinstance(b,list) and len(a)==len(b),where
        for i,(x,y) in enumerate(zip(a,b)): equal_numbers(x,y,where+'/'+str(i))
    elif isinstance(a,(int,float)) and not isinstance(a,bool):
        assert isinstance(b,(int,float)) and math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12),(where,a,b)
    else:
        assert a==b,(where,a,b)


def main():
    configure()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--resume',action='store_true',help='Repeat validation in this existing validation workspace')
    args=parser.parse_args()
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=args.resume)
    rep=ROOT/'full_scale_benchmark/reproduction'
    original=settings()
    selected=json.loads(location('selected_sources').read_text())
    baseline=json.loads(location('cc_comparison').read_text())
    report=dict(status='running',stages=[],source_records=sum(bool(s.get('source')) for d in selected.values() for s in d['sources'].values()),
                original_selection_sha256=digest(location('selected_sources')),timeout_seconds=300,timeout_retries=False)
    report_path=output/'regeneration_validation.json'
    def save(): report_path.write_text(json.dumps(report,indent=2)+'\n')
    def stage(name,command):
        print('CHECK',name,flush=True)
        with (output/(name+'.log')).open('w') as log:
            result=subprocess.run(list(map(str,command)),cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        report['stages'].append(dict(name=name,exit_code=result.returncode,command=list(map(str,command))))
        save()
        if result.returncode: raise RuntimeError(f'{name} failed; see {output/(name+".log")}')
    protected={location(k) for k in ('selected_sources','overrides','cc_comparison')}
    protected.update(location('paper_output').glob('*.tex'))
    protected.update(location('paper_output').glob('*.pdf'))
    protected.update([location('shared_price')/'summary.json',location('shared_price')/'inference_parity_audit.json',location('native_price')/'summary.json'])
    for data in selected.values():
        for source in data['sources'].values():
            if source.get('source'):
                path=artifact_path(source['source'])
                assert digest(path)==source['sha256'],path
                protected.add(path)
    inventory=json.loads(location('evidence_lock').read_text())
    for name,expected in inventory['files'].items():
        path=artifact_path(name)
        assert digest(path)==expected,('Historical evidence changed',name)
        protected.add(path)
    old_snapshot=output/'preserved_inputs.json'
    if old_snapshot.exists():
        # Preserve the earlier protected set even after a validated inventory
        # refresh drops superseded (but still archived) source selections.
        protected.update(artifact_path(p) for p in json.loads(old_snapshot.read_text()))
    frozen={portable_path(p):digest(p) for p in sorted(protected)}
    if old_snapshot.exists(): equal_numbers(json.loads(old_snapshot.read_text()),frozen,'preserved_inputs')
    else: old_snapshot.write_text(json.dumps(frozen,indent=2)+'\n')
    cfg=output/'config.json'
    try:
        if not cfg.exists():
            stage('isolate',[executable('python'),rep/'reproduce.py','new-config','--output',output/'report','--save',cfg])
        conf=json.loads(cfg.read_text())
        # Keep all PRICE audit/report writes inside the check, while model inputs
        # remain read-only references to the unchanged original artifacts.
        shared=output/'price_reference'
        shared.mkdir(exist_ok=True)
        for ds in ('stats','imdb_full'):
            target=shared/ds
            if not target.exists(): target.symlink_to(location('shared_price')/ds,target_is_directory=True)
        conf['paths']['shared_price']=portable_path(shared)
        for key in ('python','pdf_python','tectonic','pdftoppm'):
            conf['tools'][key]=executable(key)
        cfg.write_text(json.dumps(conf,indent=2)+'\n')
        py=executable('python')
        stage('contracts',[py,rep/'test_reproduction.py'])
        stage('rerun_plan',[py,rep/'reproduce.py','--config',cfg,'plan','--output',output/'unused_measurements','--save',output/'rerun_plan.json'])
        plan=json.loads((output/'rerun_plan.json').read_text())
        assert len(plan['rows'])==report['source_records']
        for row in plan['rows']:
            assert any(Path(token).suffix=='.py' and Path(token).is_file() for token in row['rerun_argv']), row
            if row['method']=='price' and row['track']!='older_adapted_fallback':
                argv=row['rerun_argv']
                assert argv[argv.index('--query-timeout')+1]=='300'
        report['selected_rerun_commands_verified']=len(plan['rows'])
        stage('price_parity',[py,rep/'audit_price_shared_parity.py','--config',cfg])
        stage('price_report',[py,rep/'report_price_shared_duckdb.py','--config',cfg])
        stage('tables',[py,rep/'write_conditional_paper.py','--config',cfg])
        fresh=json.loads((output/'report/selected_sources.json').read_text())
        metric_keys=('ce_ms','preprocessing_seconds','state_mib','q50','q95','e2e_ms','ce_coverage','e2e_coverage')
        for ds,old in selected.items():
            assert set(old['sources'])==set(fresh[ds]['sources']),ds
            for method,meta in old['sources'].items():
                actual=fresh[ds]['sources'][method]
                assert meta.get('sha256')==actual.get('sha256'),(ds,method,'source hash')
            for method,metrics in old['metrics'].items():
                for key in metric_keys: equal_numbers(metrics.get(key),fresh[ds]['metrics'][method].get(key),f'{ds}/{method}/{key}')
            equal_numbers(old['speedups'],fresh[ds]['speedups'],ds+'/all_variant_speedups')
        comparison=json.loads((output/'report/cc_baseline_comparison.json').read_text())
        for ds,data in baseline['datasets'].items():
            expected={r['method']:r for r in data['rows']}
            actual={r['method']:r for r in comparison['datasets'][ds]['rows']}
            assert set(expected)==set(actual)
            for method,row in expected.items():
                for key in ('ce_speedup','e2e_speedup'):equal_numbers(row[key],actual[method][key],f'{ds}/{method}/{key}')
        report['all_metrics_and_ratios_preserved']=True
        report['all_variant_speedup_summaries']=sum(len(v) for d in fresh.values() for v in d['speedups'].values())
        paper=output/'report/paper'
        partition=output/'partition_reference'
        for file in location('partition_ablation').glob('*/*/ours/result.json'):
            target=partition/file.relative_to(location('partition_ablation'))
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(file,target)
            state=target.parent/'synopsis.bin'
            if not state.exists():state.symlink_to(file.parent/'synopsis.bin')
        stage('partition_report',[py,ROOT/'full_scale_benchmark/report_partition_ablation.py','--input',partition,'--tex',paper/'block_point_partition_ablation.tex'])
        certificates=output/'certificates'
        certificates.mkdir(exist_ok=True)
        for file in (ROOT/'certification_study').glob('*.json'):shutil.copy2(file,certificates/file.name)
        stage('certificate_verify',[py,ROOT/'certification_study/verify.py','--input',certificates])
        stage('certificate_report',[py,ROOT/'certification_study/report.py','--input',certificates,'--tex-output',paper/'block_point_error_experiments.tex'])
        stage('eigen_report',[py,ROOT/'cpp/tools/summarize_eigen_full.py','--input',ROOT/'cpp/benchmarks/eigen_full','--output',output/'eigen_report.md'])
        table_checks=0
        for file in paper.glob('*.tex'):
            old=location('paper_output')/file.name
            if not old.exists():continue
            def rows(path):return [re.sub(r'\s+','',line) for line in path.read_text().splitlines() if '&' in line and line.rstrip().endswith('\\\\')]
            assert rows(old)==rows(file),('Changed reported table cells',file.name)
            table_checks+=len(rows(file))
        report['latex_table_rows_unchanged']=table_checks
        stage('compile',[executable('tectonic'),'--keep-logs','-o',paper,paper/'block_point_estimation.tex'])
        stage('validate',[executable('pdf_python'),rep/'verify_cc_writeup.py','--config',cfg])
        pdf_code="""from pypdf import PdfReader
import json,re,sys
a,b=[PdfReader(p) for p in sys.argv[1:]]
def text(r):return re.sub(r'\\s+','', ''.join(p.extract_text() or '' for p in r.pages))
assert len(a.pages)==len(b.pages),'Changed page count'
assert text(a)==text(b),'Regenerated PDF text differs from published PDF'
print(json.dumps(dict(pages=len(a.pages),published_and_regenerated_pdf_text_identical=True)))
"""
        stage('pdf_equivalence',[executable('pdf_python'),'-c',pdf_code,location('paper_output')/'block_point_estimation.pdf',paper/'block_point_estimation.pdf'])
        report.update(json.loads((output/'pdf_equivalence.log').read_text().splitlines()[-1]))
        stage('render_all_pages',[executable('pdftoppm'),'-scale-to','1100','-png',paper/'block_point_estimation.pdf',output/'report/qa/full-report'])
        report.update(status='numerical_and_regeneration_checks_passed',visual_qa='pending',pdf=portable_path(paper/'block_point_estimation.pdf'),
                      isolated_config=portable_path(cfg),published_pdf_sha256=digest(location('paper_output')/'block_point_estimation.pdf'),
                      regenerated_pdf_sha256=digest(paper/'block_point_estimation.pdf'))
    except Exception:
        report.update(status='failed',error=traceback.format_exc())
        raise
    finally:
        changes=[name for name,old in frozen.items() if digest(artifact_path(name))!=old]
        report['protected_inputs_checked']=len(frozen)
        report['published_inputs_unchanged']=not changes
        report['changed_inputs']=changes
        save()
        if changes:raise AssertionError(('Published inputs changed',changes))
    print(json.dumps({k:v for k,v in report.items() if k!='stages'},indent=2))


if __name__=='__main__':main()

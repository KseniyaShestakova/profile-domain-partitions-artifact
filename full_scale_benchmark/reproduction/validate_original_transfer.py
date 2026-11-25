"""Audit original-source model populations and immutable algorithm files."""
import argparse,hashlib,json,pickle,sys,subprocess,io,tarfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from common import full

def main():
 p=argparse.ArgumentParser();p.add_argument('result',type=Path);p.add_argument('--previous',type=Path);a=p.parse_args();d=json.loads(a.result.read_text());root=a.result.parent
 source=root/'source';sys.path.insert(0,str(source))
 evidence={'source_result_sha256':hashlib.sha256(a.result.read_bytes()).hexdigest(),'dataset':d['dataset'],'method':d['method']}
 prov=json.loads((root/'source_provenance.json').read_text())
 for name,digest in prov['files'].items():assert hashlib.sha256((source/name).read_bytes()).hexdigest()==digest,name
 evidence['verified_source_files']=len(prov['files']);evidence['compatibility_patches']=prov['patches']
 if d['method']=='factorjoin':
  import numpy as np
  import pandas as pd
  sys.path.insert(0,str(ROOT/'full_scale_benchmark/reproduction/deps_factorjoin'))
  pin=json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())['FactorJoin']
  archive=subprocess.check_output(['git','-C',str(ROOT/pin['path']),'archive',pin['commit']])
  checked=0
  with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
   for member in tar:
    if member.isfile():
     assert (source/member.name).read_bytes()==tar.extractfile(member).read(),member.name
     checked+=1
  assert not prov['patches']
  assert not subprocess.check_output(['git','-C',str(ROOT/pin['path']),'diff',pin['commit'],'--','*.py']), 'Vendor Python source changed'
  evidence.update(upstream_commit=pin['commit'],byte_identical_upstream_files=checked)
  if d['metrics'].get('adapter_policy')=='factorjoin_return_one_pair_views_v1' and not d['configuration'].get('skip_execution'):
   assert d['status']=='complete' and len(d['rows'])==d['total_query_count']
   for row in d['rows']:
    assert row.get('estimate') is not None and row['error'] is None
    assert len(row['estimation_timings'])==d['configuration']['repeats']
    assert len(row['end_to_end'])==d['configuration']['execution_repeats']
    assert all(e['status']=='ok' and not e['unsupported_subplans'] for e in row['end_to_end'])
   evidence.update(complete_ce_and_e2e_queries=len(d['rows']),all_optimizer_subplans_supported=True,
                   execution_limit_seconds=d['configuration']['query_timeout'])
  views_path=root/'pair_bucket_views.pkl'
  if views_path.exists():
   views=pickle.loads(views_path.read_bytes());audit=pickle.loads((root/'pair_view_build_audit.pkl').read_bytes())
   for (table,pair),view in views.items():
    keys=view.id_attributes
    raw=audit[table]['raw'][keys].copy().fillna(-1)
    raw[raw<0]=-1
    raw+=1
    ids=audit[table]['prepared'][keys]
    # Independent grouped counts, rather than calling the upstream generator.
    for key in keys:
     frame=pd.DataFrame({'b0':ids[keys[0]],'b1':ids[keys[1]],'value':raw[key]})
     grouped=frame.groupby(['b0','b1','value']).size().groupby(level=[0,1]).max()
     expected=np.zeros_like(view.twod_bin_modes[key])
     for (b0,b1),count in grouped.items():
      if 0<=b0<expected.shape[0] and 0<=b1<expected.shape[1]:expected[int(b0),int(b1)]=count
     np.testing.assert_array_equal(expected,view.twod_bin_modes[key])
   evidence['independently_verified_pair_views']=len(views)
  if a.previous:
   old=json.loads(a.previous.read_text());new={r['index']:r for r in d['rows']};count=0
   for row in old['rows']:
    if row.get('estimate') is not None:
     current=new[row['index']]
     assert (row['sql'],row['truth'],row['estimate'])==(current['sql'],current['truth'],current['estimate']),row['index']
     count+=1
   evidence.update(previous_result_sha256=hashlib.sha256(a.previous.read_bytes()).hexdigest(),previous_successful_estimates_identical=count)
 if d['method']=='bayescard' and d['metrics'].get('attribute_type_policy'):
  commit=d['metrics']['source_commit'];vendor=ROOT/'multidataset_study/BayesCard'
  names=subprocess.check_output(['git','-C',str(vendor),'ls-tree','-r','--name-only',commit],text=True).splitlines()
  checked=[]
  for name in names:
   if not name.endswith('.py'):continue
   expected=subprocess.check_output(['git','-C',str(vendor),'show',commit+':'+name])
   assert (source/name).read_bytes()==expected,name
   checked.append(name)
  assert not prov['patches']
  for i,detail in enumerate(d['metrics']['models']):
   bn=pickle.loads((root/'models'/f'{i}_chow-liu_1.pkl').read_bytes())
   assert bn.attr_type==detail['explicit_attribute_types']
   bn.legitimacy_check()
   if 'tablea.colac' in bn.attr_type:assert bn.attr_type['tablea.colac']=='continuous'
  evidence.update(upstream_commit=commit,byte_identical_upstream_python_files=len(checked),explicit_types_and_model_consistency_verified=True)
 if d['method']=='deepdb':
  from ensemble_compilation.spn_ensemble import read_ensemble
  model=read_ensemble(str(root/'models/ensemble_relationships_supplied_1000000.pkl'),build_reverse_dict=True)
  transport=json.loads((root/'transport.json').read_text());tables,_,_,_,*_=full.bench.study.load(d['dataset'])
  named={transport['tables'][t]:frame.rename(columns=transport['columns'][t]) for t,frame in tables.items()}
  checks=[]
  for rel in model.schema_graph.relationships:
   pk=named[rel.end][rel.end_attr];fk=named[rel.start][rel.start_attr]
   assert pk.notna().all() and pk.is_unique
   exact=len(fk)+int((~pk.isin(fk)).sum())
   spn=next(s for s in model.spns if s.relationship_set=={rel.identifier})
   assert abs(spn.full_join_size-exact)<1e-6*max(1,exact),(rel.identifier,spn.full_join_size,exact)
   checks.append(dict(relationship=rel.identifier,exact_outer=exact,stored=spn.full_join_size))
  evidence['normalization_checks']=checks
 (root/'original_validation.json').write_text(json.dumps(evidence,indent=2)+'\n')
 print(json.dumps(evidence),flush=True)
if __name__=='__main__':
 main()
 from upstream_cleanup import close_training_pools
 close_training_pools()

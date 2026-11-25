"""Fresh upstream BayesCard pairwise-join ensemble; generic schema adapter.
Reconstructs query-planning metadata on these data (never uses full-IMDb pickles).
"""
import os
for k in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMBA_NUM_THREADS']:os.environ[k]='1'
from pathlib import Path
import sys,json,time,pickle,traceback,statistics,random
R=Path(__file__).resolve().parent;sys.path.insert(0,str(R/'BayesCard'))
import numpy as np,pandas as pd
np.random.seed(0);random.seed(0)
from Schemas.graph_representation import SchemaGraph,Table
from DataPrepare.prepare_single_tables import prepare_all_tables
from DataPrepare.join_data_preparation import JoinDataPreparator
from Models.Bayescard_BN import Bayescard_BN,build_meta_info
from Models.BN_ensemble_model import BN_ensemble
from Evaluation.parse_query_imdb import generate_factors,factor_refine,prepare_single_query
from DeepDBUtils.ensemble_compilation.spn_ensemble import SPNEnsemble
from DeepDBUtils.ensemble_compilation.probabilistic_query import IndicatorExpectation
from DeepDBUtils.evaluation.utils import parse_query
from DeepDBUtils.aqp_spn.aqp_spn import AQPSPN
from spn.structure.StatisticalTypes import MetaType
# Empty evidence has probability one. The JIT routine returns zero for it.
original_query=Bayescard_BN.query
def query_compatible(self,query,*args,**kwargs):
 if query == {}:
  return (1.0,self.nrows) if kwargs.get('return_prob',False) else self.nrows
 return original_query(self,query,*args,**kwargs)
Bayescard_BN.query=query_compatible
name=sys.argv[1];d=R/'baseline_data'/name;m=json.loads((d/'manifest.json').read_text());out=R/'baseline_results';out.mkdir(exist_ok=True);models=out/(name+'_bayescard_models');models.mkdir(exist_ok=True)
res=dict(dataset=name,method='BayesCard',config=dict(algorithm='chow-liu',max_parents=1,structure_sample=200000,n_bins=60,n_mcv=30,seed=0,ensemble_selection='greedy without RDC',inference='exact-jit',type_alignment_repair=True,empty_evidence_repair=True,empty_numerator_floor=1),rows=[]);p=out/(name+'_bayescard.json');start=time.perf_counter()
try:
 s=SchemaGraph();raw=models/'raw';raw.mkdir(exist_ok=True);hdf=models/'hdf';hdf.mkdir(exist_ok=True)
 for t,cols in m['columns'].items():
  df=pd.read_csv(d/(t+'.csv'));pk=sorted(set(r[3] for r in m['relationships'] if r[2]==t))
  if not pk:df['__rowid']=np.arange(len(df));pk=['__rowid']
  df.to_csv(raw/(t+'.csv'),header=False,index=False)
  s.add_table(Table(t,attributes=list(df.columns),table_size=len(df),primary_key=pk,csv_file_location=str(raw/(t+'.csv'))))
 for r in m['relationships']:s.add_relationship(*r)
 meta=prepare_all_tables(s,str(hdf));res['preprocessing_seconds']=time.perf_counter()-start
 prep=JoinDataPreparator(str(hdf/'meta_data.pkl'),s);ens=BN_ensemble(s,bns={});planner=SPNEnsemble(s);starttrain=time.perf_counter();res['relations']=[]
 for i,rel in enumerate(s.relationships):
  tick=time.perf_counter();df,types,nulls,size=prep.generate_n_samples(10000000,relationship_list=[rel.identifier],post_sampling_factor=10)
  info=build_meta_info(df.columns,nulls)
  # Preserve upstream IMDb discretization metadata; irrelevant keys do not affect other schemas.
  bn=Bayescard_BN(rel.identifier,info,size)
  # Align the declared types with the upstream discretizer's len/30 rule.
  # Its independent type detector uses len/20 and otherwise mislabels some histograms.
  import numbers
  types_bn=bn.get_attr_type(df)
  for col in df:
   if df[col].nunique()>=len(df)/30 and isinstance(df[col].iloc[0],numbers.Number):types_bn[col]='continuous'
  bn.build_from_data(df,attr_type=types_bn,algorithm='chow-liu',max_parents=1,sample_size=200000,n_jobs=1)
  path=models/(str(i)+'.pkl');pickle.dump(bn,path.open('wb'),pickle.HIGHEST_PROTOCOL)
  bn.init_inference_method('exact-jit');ens.bns[i]=bn
  planner.add_spn(AQPSPN([MetaType[t.name] for t in types],nulls,size,s,[rel.identifier],column_names=list(df.columns),table_meta_data=meta))
  res['relations'].append(dict(relation=rel.identifier,full_join_size=size,training_rows=len(df),seconds=time.perf_counter()-tick));print('trained',name,rel.identifier,flush=True)
 res['training_seconds']=time.perf_counter()-starttrain;res['model_bytes']=sum((models/(str(i)+'.pkl')).stat().st_size for i in range(len(s.relationships)));pickle.dump(planner,(models/'planner.pkl').open('wb'));res['planner_bytes']=(models/'planner.pkl').stat().st_size
 def estimate(sql):
  query=parse_query(sql,s)
  first,rels,tabs=planner._greedily_select_first_cardinality_spn(query,rdc_spn_selection=False)
  factors=factor_refine(generate_factors(planner,query,first,rels,tabs,rdc_spn_selection=False,merge_indicator_exp=True,exploit_incoming_multipliers=True,prefer_disjunct=False))
  parsed=[]
  for f in factors:
   if isinstance(f,IndicatorExpectation):
    ranges=f.spn._parse_conditions(f.conditions);q,fanout=prepare_single_query(ranges,f)
    parsed.append(dict(bn_index=planner.spns.index(f.spn),inverse=f.inverse,query=q,expectation=fanout))
   elif isinstance(f,(float,int,np.number)):parsed.append(f)
   else:raise NotImplementedError(type(f))
  decoded=ens.parse_query_all([parsed])[0]
  if any(f['query'] is None and not f['inverse'] for f in decoded[1:]):return 1.0
  return float(ens.cardinality(decoded))
 for q in m['queries']:
  row=dict(query=q['query'],sql=q['sql'],encoded_sql=q['encoded_sql'],truth=q['truth']);ts=[]
  try:
   for rep in range(3):
    tick=time.perf_counter();v=estimate(q['encoded_sql']);ts.append(time.perf_counter()-tick)
   row.update(estimate=v,seconds=statistics.median(ts),timings=ts,error=None)
  except Exception:row.update(estimate=None,error=traceback.format_exc())
  res['rows'].append(row);p.write_text(json.dumps(res,indent=2));print(name,q['query'],row.get('estimate'),row.get('error'),flush=True)
except Exception:res['training_error']=traceback.format_exc();print(res['training_error'],flush=True)
res['total_seconds']=time.perf_counter()-start;p.write_text(json.dumps(res,indent=2))

if res.get('training_error'):raise SystemExit(1)

"""Independent grouped FLAT Eq. (1) checks and restricted-tree SQL counts."""
import sys,json,itertools,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from adapters.flat_reimplementation_grouped import *
import duckdb

def validate():
 tables={'a':pd.DataFrame({'k':np.arange(1.,31.),'f':np.arange(30)%2}),'b':pd.DataFrame({'k':np.repeat(np.arange(1.,31.),2),'g':np.tile([0.,1.],30)})};edge=('a','b',('k',),('k',));model=build_grouped_model(tables,('a','b'),(edge,),n=20000,rdc_sample=512)
 assert len(model.groups)==2,model.edge_scores
 checks=[]
 for af,bf in itertools.product([False,True],repeat=2):
  atoms=[('a',['k'],[0],[('f',np.equal,1.)] if af else []),('b',['k'],[0],[('g',np.equal,1.)] if bf else [])];got=model.estimate(atoms);truth=60/(2 if af else 1)/(2 if bf else 1);assert abs(got/truth-1)<.04,(got,truth);checks.append(dict(filter_a=af,filter_b=bf,truth=truth,estimate=got))
 for t,truth in [('a',30),('b',60)]:assert math.isclose(model.estimate([(t,[],[],[])]),truth,rel_tol=1e-10)
 # Restricted directed messages/populations, using distinct columns and orphan rows.
 tables={'a':pd.DataFrame({'k':[1.,1.,2.,np.nan]}),'b':pd.DataFrame({'k':[1.,2.,3.],'j':[10.,20.,20.]}),'c':pd.DataFrame({'j':[10.,10.,30.,np.nan]})};edges=(('a','b',('k',),('k',)),('b','c',('j',),('j',)));context=TreeContext(tables,tuple(tables),edges);db=duckdb.connect();counts=[]
 for t,df in tables.items():db.register('frame',df);db.execute('CREATE TABLE '+t+' AS SELECT * FROM frame');db.unregister('frame')
 for mask in range(1,8):
  ns=tuple(t for i,t in enumerate(tables) if mask&(1<<i));es=[e for e in edges if e[0] in ns and e[1] in ns]
  if len(components(ns,es))!=1:continue
  view=context.view(ns);source=view.root
  for t in view.order[1:]:
   p=view.parent[t];e=next(e for e in es if {e[0],e[1]}=={t,p});source+=' FULL OUTER JOIN '+t+' ON '+e[0]+'.'+e[2][0]+'='+e[1]+'.'+e[3][0]
  truth=db.execute('SELECT COUNT(*) FROM '+source).fetchone()[0];assert view.population==truth,(ns,view.population,truth);counts.append(dict(tables=ns,population=truth))
 db.close();return dict(status='passed',equation='FLAT Eq. (1)',independent_filters_complete_join_checks=checks,singleton_normalization=True,restricted_tree_outer_counts=counts,group_count=len(model.groups),edge_scores=model.edge_scores,note='Independence is an estimator assumption; arbitrary correlated filters across groups need not equal exact SQL counts.')
if __name__=='__main__':
 d=validate();print(json.dumps(d,indent=2))
 if len(sys.argv)>1:save_json(sys.argv[1],d)

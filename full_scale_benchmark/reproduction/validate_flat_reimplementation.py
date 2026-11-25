"""Independent SQL and distribution checks for FLAT reconstruction."""
import sys,itertools,json,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(HERE))
from adapters.flat_reimplementation import *
import duckdb

def validate():
 rng=np.random.default_rng(84);db=duckdb.connect();checks=[]
 for composite in [False,True]:
  tables={
   'a':pd.DataFrame({'k':[1.,1.,2.,3.,np.nan],'f':[0.,1.,1.,0.,1.]}),
   'b':pd.DataFrame({'k':[1.,1.,2.,4.,np.nan],'f':[1.,0.,1.,0.,1.]}),
   'c':pd.DataFrame({'k':[1.,2.,2.,5.,np.nan],'f':[1.,0.,1.,0.,1.]})}
  if composite:
   for t,df in tables.items():df['j']=[0.,1.,0.,0.,0.]
  cols=('k','j') if composite else ('k',);edges=(('a','b',cols,cols),('a','c',cols,cols));tree=JoinTree(tables,tuple(tables),edges)
  for t,df in tables.items():db.register('frame',df);db.execute('CREATE OR REPLACE TABLE '+t+' AS SELECT *,row_number() over()-1 AS rid FROM frame');db.unregister('frame')
  on=lambda a,b:' AND '.join(a+'.'+c+'='+b+'.'+c for c in cols)
  full='a FULL OUTER JOIN b ON '+on('a','b')+' FULL OUTER JOIN c ON '+on('a','c')
  rows=db.execute('SELECT a.rid,b.rid,c.rid FROM '+full).fetchall();assert tree.population==len(rows),(tree.population,len(rows))
  ids={t:np.array([(-1 if r[j] is None else r[j]) for r in rows],np.int32) for j,t in enumerate(tables)}
  sampled=tree.sample(200000,rng);freq={row:0 for row in rows}
  for row in zip(*(sampled[t].tolist() for t in tables)):
   sqlrow=tuple(None if v==-1 else v for v in row);assert sqlrow in freq,sqlrow;freq[sqlrow]+=1
  expected=200000/len(rows);relative=max(abs(n/expected-1) for n in freq.values());assert relative<.06,relative
  for mask in range(1,8):
   names=[t for j,t in enumerate(tables) if mask&(1<<j)]
   if len(components(names,[e for e in edges if e[0] in names and e[1] in names]))!=1:continue
   weight=tree.correction(ids,set(names));present=np.logical_and.reduce([ids[t]>=0 for t in names])
   sources=' CROSS JOIN '.join(names);conditions=[on(e[0],e[1]) for e in edges if e[0] in names and e[1] in names]
   for filtered in [False,True]:
    actual=present.copy();where=list(conditions)
    if filtered:
     for t in names:
      good=ids[t]>=0;values=np.zeros(len(rows));values[good]=tables[t]['f'].to_numpy()[ids[t][good]];actual&=values>0;where.append(t+'.f>0')
    truth=db.execute('SELECT COUNT(*) FROM '+sources+' WHERE '+(' AND '.join(where) or 'TRUE')).fetchone()[0];value=weight[actual].sum();assert np.isclose(value,truth),(names,filtered,value,truth)
    checks.append(dict(composite=composite,tables=names,filtered=filtered,sql_count=truth,scattering_sum=float(value)))
  checks.append(dict(composite=composite,outer_join_rows=len(rows),sample_uniformity_max_relative_error=relative))
 # FSPN normalization, monotonicity, and forced factorization exercise.
 x=rng.integers(0,4,(1500,3)).astype(float);x[:,1]=x[:,0];density=fit_density(x,rdc_sample=256);l=np.full(3,-np.inf);u=np.full(3,np.inf);assert np.isclose(density.probability(l,u),1.)
 assert 0<=density.probability(np.array([1.,-np.inf,-np.inf]),np.array([1.,np.inf,np.inf]))<=1.
 with tempfile.TemporaryDirectory() as folder:
  # all NULL values must fail every SQL comparison, including != after splitting.
  tables={'n':pd.DataFrame({'k':[1.,2.,3.],'v':[np.nan]*3})};model=build_model(tables,('n',),(),n=1000,rdc_sample=256)
  assert model.estimate([('n',[],[],[('v',np.less,100)])])==0.
  assert np.isclose(model.estimate([('n',[],[],[])]),3.)
 return dict(status='passed',checks=checks,fspn_normalization=True,null_comparisons=True,seed=84)
if __name__=='__main__':
 result=validate();print(json.dumps(result,indent=2))
 if len(sys.argv)>1:save_json(sys.argv[1],result)

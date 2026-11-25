"""Four-table chain check independent of the model's density approximation."""
import sys,json,itertools
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from adapters.flat_reimplementation import *
import duckdb

def validate():
 tables={
 'a':pd.DataFrame({'k':[1.,1.,2.,6.,np.nan],'f':[0.,1.,1.,1.,0.]}),
 'b':pd.DataFrame({'k':[1.,2.,3.,np.nan],'j':[10.,10.,20.,30.],'f':[1.,0.,1.,1.]}),
 'c':pd.DataFrame({'j':[10.,10.,20.,40.,np.nan],'m':[100.,200.,300.,400.,500.],'f':[1.,0.,1.,1.,0.]}),
 'd':pd.DataFrame({'m':[100.,100.,300.,500.,900.,np.nan],'f':[1.,0.,1.,1.,0.,1.]})}
 names=tuple(tables);edges=(('a','b',('k',),('k',)),('b','c',('j',),('j',)),('c','d',('m',),('m',)));tree=JoinTree(tables,names,edges);db=duckdb.connect()
 for t,df in tables.items():db.register('frame',df);db.execute('CREATE TABLE '+t+' AS SELECT *,row_number() over()-1 AS rid FROM frame');db.unregister('frame')
 parent=tree.parent;source=tree.root
 def condition(a,b):
  e=next(e for e in edges if {e[0],e[1]}=={a,b});return e[0]+'.'+e[2][0]+'='+e[1]+'.'+e[3][0]
 for t in tree.order[1:]:source+=' FULL OUTER JOIN '+t+' ON '+condition(parent[t],t)
 rows=db.execute('SELECT '+','.join(t+'.rid' for t in names)+' FROM '+source).fetchall();assert tree.population==len(rows)
 ids={t:np.array([-1 if r[j] is None else r[j] for r in rows],np.int32) for j,t in enumerate(names)};checks=[]
 for mask in range(1,1<<len(names)):
  selected=[t for i,t in enumerate(names) if mask&(1<<i)];links=[e for e in edges if e[0] in selected and e[1] in selected]
  if len(components(selected,links))!=1:continue
  weight=tree.correction(ids,set(selected));base=np.logical_and.reduce([ids[t]>=0 for t in selected]);clauses=[condition(e[0],e[1]) for e in links]
  for filtered in [False,True]:
   keep=base.copy();where=list(clauses)
   if filtered:
    for t in selected:
     v=np.zeros(len(rows));valid=ids[t]>=0;v[valid]=tables[t]['f'].to_numpy()[ids[t][valid]];keep&=v>0;where.append(t+'.f>0')
   truth=db.execute('SELECT COUNT(*) FROM '+','.join(selected)+' WHERE '+(' AND '.join(where) or 'TRUE')).fetchone()[0];got=float(weight[keep].sum());assert np.isclose(got,truth),(selected,got,truth);checks.append(dict(tables=selected,filtered=filtered,sql=truth,corrected_sum=got))
 sampled=tree.sample(250000,np.random.default_rng(41));frequencies={tuple(-1 if v is None else v for v in r):0 for r in rows}
 for row in zip(*(sampled[t] for t in names)):assert row in frequencies;frequencies[row]+=1
 expected=250000/len(rows);maximum=max(abs(n/expected-1) for n in frequencies.values());assert maximum<.08,maximum
 db.close();return dict(status='passed',shape='four-table chain with different key columns, SQL NULLs, orphans and duplicates',outer_join_population=len(rows),sample_uniformity_max_relative_error=maximum,checks=checks)
if __name__=='__main__':
 result=validate();print(json.dumps(result,indent=2))
 if len(sys.argv)>1:save_json(sys.argv[1],result)

"""Independent recursive reference for the optimized FSPN evaluator."""
import sys,math,itertools,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from adapters.flat_reimplementation import *

def reference(node,l,u):
 if np.any(l>u):return 0.
 if isinstance(node,Histogram):
  good=np.ones(len(node.values),bool)
  for j,c in enumerate(node.scope):good&=(node.values[:,j]>=l[c])&(node.values[:,j]<=u[c])
  return float(node.probabilities[good].sum())
 if node.kind=='product':return math.prod(reference(c,l,u) for c in node.children)
 if node.kind=='sum':return math.fsum(w*reference(c,l,u) for w,c in zip(node.weights,node.children))
 return math.fsum(reference(node.children[0],np.maximum(l,a),np.minimum(u,b))*reference(leaf,l,u) for a,b,leaf in node.bounds)

def validate():
 rng=np.random.default_rng(31);base=rng.normal(size=1800);x=np.column_stack([base,base+rng.normal(0,.04,len(base)),base+rng.normal(0,2.,len(base))]);density=fit_density(x,rdc_sample=512)
 records=[]
 for i in range(80):
  a,b=rng.normal(size=(2,3));l=np.minimum(a,b);u=np.maximum(a,b)
  if i%4==0:l[0]=-np.inf;u[0]=np.inf
  if i==0:l[:]=-np.inf;u[:]=np.inf
  got=density.probability(l,u);expected=reference(density,l,u);assert math.isclose(got,expected,rel_tol=1e-11,abs_tol=1e-12),(got,expected)
  records.append(abs(got-expected))
 assert math.isclose(reference(density,np.full(3,-np.inf),np.full(3,np.inf)),1.)
 # Empirical leaf equality must retain an arbitrary original categorical value.
 leaf=histogram(np.arange(150.).reshape(-1,1),[0]);assert math.isclose(leaf.probability(np.array([71.]),np.array([71.])),1/150)
 return dict(status='passed',queries=80,max_absolute_error=max(records),root_kind=getattr(density,'kind','histogram'),normalization_verified_without_shortcut=True,discrete_equality_support=True)
if __name__=='__main__':
 d=validate();print(json.dumps(d,indent=2))
 if len(sys.argv)>1:save_json(sys.argv[1],d)

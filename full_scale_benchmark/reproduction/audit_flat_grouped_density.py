"""Uncached recursive reference for every grouped FSPN node kind."""
import sys,json,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from adapters.flat_reimplementation_grouped import *
from audit_flat_density import reference

def kinds(node):
 if isinstance(node,Histogram):return {'histogram'}
 out={node.kind}
 for child in node.children:out|=kinds(child)
 for _,_,leaf in node.bounds or []:out|=kinds(leaf)
 return out

def validate():
 rng=np.random.default_rng(31);base=rng.normal(size=1800);cases=[np.column_stack([base,base+rng.normal(0,.04,len(base)),base+rng.normal(0,2.,len(base))]),rng.multivariate_normal([0,0],[[1,.45],[.45,1]],1800),rng.normal(size=(1800,3))];records=[];seen=set()
 for x in cases:
  density=fit_density(x,rdc_sample=512);seen|=kinds(density);errors=[]
  for i in range(40):
   a,b=rng.normal(size=(2,x.shape[1]));l=np.minimum(a,b);u=np.maximum(a,b)
   if i==0:l[:]=-np.inf;u[:]=np.inf
   value=density.probability(l,u);expected=reference(density,l,u);assert math.isclose(value,expected,rel_tol=1e-11,abs_tol=1e-12),(value,expected);errors.append(abs(value-expected))
  assert math.isclose(reference(density,np.full(x.shape[1],-np.inf),np.full(x.shape[1],np.inf)),1.)
  records.append(dict(root=getattr(density,'kind','histogram'),node_kinds=sorted(kinds(density)),queries=40,max_absolute_error=max(errors)))
 assert {'factorize','sum','product','histogram'}<=seen,seen
 return dict(status='passed',queries=120,all_node_kinds=sorted(seen),normalization_verified_without_shortcut=True,records=records)
if __name__=='__main__':
 d=validate();print(json.dumps(d,indent=2))
 if len(sys.argv)>1:save_json(sys.argv[1],d)

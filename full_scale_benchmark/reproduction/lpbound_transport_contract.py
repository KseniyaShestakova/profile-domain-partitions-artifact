"""LpBound-only schema/query transport without ML benchmark imports.

Serializer and identifier helpers copied verbatim from their canonical modules;
AST-parity tests protect the transport contract. No estimator equations change.
"""

import numpy as np

OPS = {np.equal:'=', np.not_equal:'!=', np.less:'<', np.less_equal:'<=', np.greater:'>', np.greater_equal:'>='}

def quote(s):
    return '"'+s.replace('"','""')+'"'

def sql(query, order=None):
    atoms, _, _ = query
    order = list(range(len(atoms))) if order is None else order
    seen, sources, conditions = {}, [], []
    for i in order:
        t, cols, axes, preds = atoms[i]
        alias = 'a'+str(i)
        sources.append(quote(t)+' AS '+alias)
        for col,v in zip(cols,axes):
            ref=alias+'.'+quote(col)
            if v in seen: conditions.append(ref+'='+seen[v])
            else: seen[v]=ref
        for col,op,value in preds:
            if not np.isfinite(float(value)): raise ValueError('Nonfinite predicate literal')
            conditions.append(alias+'.'+quote(col)+' '+OPS[op]+' '+repr(float(value)))
    return 'SELECT COUNT(*) FROM '+', '.join(sources)+' WHERE '+(' AND '.join(conditions) or 'TRUE')

class Names:
    """Reversible identifier mapping for legacy parsers (reserved words, dates)."""
    def __init__(self,tables):
        self.tables={t:'table'+chr(97+i) for i,t in enumerate(tables)}
        self.columns={t:{c:'col'+chr(97+i//26)+chr(97+i%26) for i,c in enumerate(df)} for t,df in tables.items()}
    def data(self,tables,domains):
        return ({self.tables[t]:df.rename(columns=self.columns[t]) for t,df in tables.items()},
                {d:[(self.tables[t],self.columns[t][c]) for t,c in roles] for d,roles in domains.items()})
    def query(self,q):
        atoms,domains,degrees=q
        return ([(self.tables[t],[self.columns[t][c] for c in cols],axes,
                  [(self.columns[t][c],op,v) for c,op,v in preds]) for t,cols,axes,preds in atoms],domains,degrees)

def relationships(tables, domains):
    result=[]
    for roles in domains.values():
        unique=[(t,c) for t,c in roles if tables[t][c].notna().all() and tables[t][c].is_unique]
        if not unique: raise NotImplementedError('Schema adapter requires a verified primary-key role for each join domain')
        parent=unique[0]
        for child in roles:
            if child!=parent: result.append((*child,*parent))
    return result

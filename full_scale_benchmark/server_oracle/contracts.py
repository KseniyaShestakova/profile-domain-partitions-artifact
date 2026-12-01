"""Pure protocol, predicate identity, and exact-count SQL contracts."""
import hashlib
import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
VARIANTS=('oracle','conditional','duckdb')


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(8<<20),b''):h.update(block)
    return h.hexdigest()


def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');tmp.replace(path)


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def quote(value):return '"'+value.replace('"','""')+'"'


def number(value):
    value=float(value)
    if not math.isfinite(value):raise ValueError('Nonfinite literal')
    return repr(value)


def query_identity(query):
    """Alias/order-independent identity, including equality closure and filters."""
    from common import OPS
    tables=[];groups={};predicates=[]
    for table,columns,axes,filters in query[0]:
        table=table.lower();tables.append(table)
        for col,axis in zip(columns,axes):groups.setdefault(axis,[]).append((table,col.lower()))
        predicates.extend((table,c.lower(),OPS[op],number(v)) for c,op,v in filters)
    if len(set(tables))!=len(tables):raise ValueError('Oracle protocol excludes self joins')
    return dict(tables=sorted(tables),equalities=sorted(sorted(g) for g in groups.values() if len(g)>1),predicates=sorted(predicates))


def sql_identity(statement,selected=None):
    """Parse the published numeric/timestamp workload, rejecting other semantics."""
    import sqlglot
    from sqlglot import exp
    import numpy as np
    stmt=sqlglot.parse_one(statement,read='postgres')
    aliases={t.alias_or_name.lower():t.name.lower() for t in stmt.find_all(exp.Table)}
    if len(set(aliases.values()))!=len(aliases):raise ValueError('Self join')
    selected=set(aliases.values()) if selected is None else {t.lower() for t in selected}
    if not selected<=set(aliases.values()):raise ValueError('Unknown table subset')
    parent={};predicates=[]
    def ref(column):
        if not isinstance(column,exp.Column):raise ValueError('Expected a column')
        if column.table.lower() not in aliases:raise ValueError('Unqualified/unknown column')
        return aliases[column.table.lower()],column.name.lower()
    def find(x):
        parent.setdefault(x,x)
        if parent[x]!=x:parent[x]=find(parent[x])
        return parent[x]
    def literal(node):
        if isinstance(node,exp.Neg):return -literal(node.this)
        if isinstance(node,exp.Cast):
            if 'TIMESTAMP' not in node.to.sql().upper() and node.to.sql().upper()!='DATE':raise ValueError('Unsupported cast')
            return int(np.datetime64(node.this.this,'us').astype(np.int64))
        if isinstance(node,exp.Literal) and not node.is_string:return float(node.this)
        raise ValueError('Unsupported literal: '+node.sql())
    def terms(node):
        if isinstance(node,exp.And):return terms(node.this)+terms(node.expression)
        if isinstance(node,exp.Paren):return terms(node.this)
        return [node]
    operators={exp.EQ:'=',exp.NEQ:'!=',exp.GT:'>',exp.GTE:'>=',exp.LT:'<',exp.LTE:'<='}
    where=stmt.args.get('where')
    joins=[j.args.get('on') for j in stmt.args.get('joins',[]) if j.args.get('on') is not None]
    conditions=([where.this] if where is not None else [])+joins
    for condition in conditions:
        for term in terms(condition):
            if type(term) not in operators:raise ValueError('Unsupported condition: '+term.sql())
            left=ref(term.this)
            if isinstance(term.expression,exp.Column):
                if not isinstance(term,exp.EQ):raise ValueError('Non-equality join')
                a,b=find(left),find(ref(term.expression));parent[a]=b
            elif left[0] in selected:
                predicates.append((*left,operators[type(term)],number(literal(term.expression))))
    groups={}
    for column in parent:
        if column[0] in selected:groups.setdefault(find(column),[]).append(column)
    return dict(tables=sorted(selected),equalities=sorted(sorted(g) for g in groups.values() if len(g)>1),predicates=sorted(predicates))


def exact_integer(value):
    """The C injection ABI accepts doubles; refuse lossy 'true' cardinalities."""
    value=int(value)
    if value<0 or value>=2**63 or int(float(value))!=value:
        raise ValueError('Exact count cannot be represented by the injection ABI: '+str(value))
    return value


def join_tree(node):
    info=node.get('extra_info',{})
    if 'Table' in info:return info['Table']
    children=[join_tree(n) for n in node.get('children',[])]
    if len(children)==1:return children[0]
    return [node.get('name',node.get('operator_name','')).strip(),children]


def shape(nodes):
    return [dict(name=n.get('name',n.get('operator_name','')).strip(),extra_info={k:v for k,v in n.get('extra_info',{}).items() if k!='Estimated Cardinality'},children=shape(n.get('children',[]))) for n in nodes]


def execution_value(sample):
    if sample.get('status')=='ok':return sample['execution_seconds']
    if sample.get('timed_out'):return 120.0
    return None

"""Validated published labels and persistent exact bag-cardinality cache."""
import gzip
import json
from pathlib import Path
import threading
import time

from contracts import digest,exact_integer,number,query_identity,quote,save,sha


class ExactCounts:
    def __init__(self,db,directory,fingerprint,published,count_timeout=900):
        self.db=db;self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        self.fingerprint=fingerprint;self.published=published;self.timeout=count_timeout
        self.factors={};self.receipts=[]

    def bounded(self,statement):
        self.db.install({});timer=threading.Timer(self.timeout,self.db.interrupt);timer.start()
        try:return self.db.query(statement)
        finally:timer.cancel();timer.join()

    def factor(self,atom):
        from common import OPS
        table,columns,axes,predicates=atom
        identity=dict(table=table,columns=columns,predicates=sorted((c,OPS[o],number(v)) for c,o,v in predicates))
        key=digest(identity)
        if key not in self.factors:
            name='oracle_factor_'+key[:24]
            projection=[quote(c)+' AS k'+str(i) for i,c in enumerate(columns)]+['COUNT(*)::HUGEINT AS multiplicity']
            filters=[quote(c)+' '+OPS[o]+' '+number(v) for c,o,v in predicates]
            # Every remaining join binding has an equality partner. NULLs cannot
            # participate in an SQL equality join; singleton queries have none.
            filters += [quote(c)+' IS NOT NULL' for c in columns]
            sql='CREATE TEMP TABLE '+quote(name)+' AS SELECT '+', '.join(projection)+' FROM '+quote(table)+' WHERE '+(' AND '.join(filters) or 'TRUE')
            if columns:sql+=' GROUP BY '+', '.join(quote(c) for c in columns)
            tick=time.perf_counter();self.bounded(sql)
            self.factors[key]=dict(name=name,sql=sql,seconds=time.perf_counter()-tick)
        return self.factors[key]

    def count(self,query,expected_root=None):
        identity=query_identity(query);key=digest(dict(data=self.fingerprint,query=identity));path=self.directory/(key+'.json')
        if path.exists():
            checksum=path.with_suffix('.sha256')
            if not checksum.exists() or sha(path)!=checksum.read_text().strip():raise ValueError('Count-cache integrity failure: '+str(path))
            record=json.loads(path.read_text())
            if record['query']!=json.loads(json.dumps(identity)) or record['data_fingerprint']!=self.fingerprint:raise ValueError('Count cache belongs to different data/SQL')
            value=exact_integer(record['value'])
            if expected_root is not None and value!=expected_root:raise ValueError('Cached root disagrees with frozen truth')
            return value,dict(path=str(path),sha256=sha(path),source=record['source'],cache_hit=True)
        tick=time.perf_counter();factors=[self.factor(a) for a in query[0]];conditions=[];seen={};weights=[]
        for i,atom in enumerate(query[0]):
            weights.append('f'+str(i)+'.multiplicity')
            for j,axis in enumerate(atom[2]):
                ref='f'+str(i)+'.k'+str(j)
                if axis in seen:conditions.append(ref+'='+seen[axis])
                else:seen[axis]=ref
        statement='SELECT COALESCE(SUM('+ '*'.join(weights)+'),0)::HUGEINT FROM '+', '.join(quote(f['name'])+' f'+str(i) for i,f in enumerate(factors))+' WHERE '+(' AND '.join(conditions) or 'TRUE')
        exact=exact_integer(self.bounded(statement)[0][0])
        if expected_root is not None and exact!=expected_root:raise ValueError(('Exact root differs from frozen SQL/truth',exact,expected_root))
        # Independently use ordinary SQL for cheap cases. Larger outputs are
        # checked by exact integer factorization plus the preverified root truth.
        direct=None
        if len(query[0])==1 or exact<=100000:
            from common import sql
            direct=exact_integer(self.bounded(sql(query))[0][0])
            if direct!=exact:raise ValueError('Factorized count differs from ordinary SQL')
        candidates=self.published.get(digest(identity),[])
        matches=[c for c in candidates if c['value']==exact]
        source='published_validated' if matches else 'recomputed_inconsistent_published' if candidates else 'recomputed_missing_published'
        value=matches[0]['value'] if matches else exact
        record=dict(value=value,query=identity,data_fingerprint=self.fingerprint,source=source,published_matches=matches,
            rejected_published=[c for c in candidates if c['value']!=exact],validation=dict(method='Exact filtered join-key frequency tables, SQL equality semantics, HUGEINT products/sum',factorized_sql=statement,
            factors=factors,ordinary_sql_count=direct,frozen_root_truth=expected_root),validation_seconds=time.perf_counter()-tick,
            offline_cost='Exact validation/count collection is outside all query execution measurements')
        save(path,record);path.with_suffix('.sha256').write_text(sha(path)+'\n')
        self.receipts.append(record)
        return value,dict(path=str(path),sha256=sha(path),source=source,cache_hit=False)

    def close(self):
        for factor in self.factors.values():self.db.query('DROP TABLE '+quote(factor['name']))
        self.factors.clear()


def load_published(path):
    with gzip.open(path,'rt') as stream:return json.load(stream)

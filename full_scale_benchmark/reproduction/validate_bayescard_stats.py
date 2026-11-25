"""Verify untouched upstream code, notebook/API parity, and SQL bridge semantics."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time

from bayescard_stats import OriginalStatsBayesCard, HERE
from common import full,subset,sql
from optimizer import connected

ROOT=HERE.parent


def main():
    p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);p.add_argument('--result',type=Path);a=p.parse_args();root=a.artifact.resolve()
    tables,domains,queries,compiled,*_=full.bench.study.load('stats')
    estimator=OriginalStatsBayesCard(tables,domains,None,root,{},root,True)
    from DataPrepare import query_prepare_BayesCard as upstream
    commit='9a0b6abf3041cd43dc7db22353993287344496f3'
    names=subprocess.check_output(['git','-C',str(ROOT/'multidataset_study/BayesCard'),'ls-tree','-r','--name-only',commit],text=True).splitlines()
    hashes={}
    for name in names:
        if not name.endswith(('.py','.ipynb')):continue
        expected=subprocess.check_output(['git','-C',str(ROOT/'multidataset_study/BayesCard'),'show',commit+':'+name])
        assert (root/'source'/name).read_bytes()==expected,name
        hashes[name]=hashlib.sha256(expected).hexdigest()
    # Deduplicate SQL, not query predictions. Preserve every optimizer scope.
    unique={}
    for query in compiled:
        for mask in range(1,1<<len(query[0])):
            if connected(query,mask):
                q=subset(query,mask);unique.setdefault(sql(q),q)
    statements=[estimator.statement_for(q) for q in unique.values()]
    path=root/'notebook_validation_queries.sql';path.write_text('\n'.join(statements)+'\n')
    # Invoke the original on-disk notebook entry point without the wrapper's IO substitution.
    parsed,_=upstream.prepare_join_queries(estimator.schema,estimator.models,None,str(path),False,False)
    reference=upstream.load_ensemble(estimator.schema,estimator.models)
    decoded=reference.parse_query_all(parsed)
    checks=[]
    for (original,q),statement,decoded_q in zip(unique.items(),statements,decoded):
        native=float(reference.cardinality(decoded_q));wrapped=float(estimator.estimate(q))
        assert math.isclose(native,wrapped,rel_tol=1e-12,abs_tol=1e-8),(original,native,wrapped)
        checks.append(dict(common_sql=original,upstream_sql=statement,original_estimate=native,wrapper_estimate=wrapped))
    # Verify model scopes, including the fresh-set constructor correction.
    for bn in reference.bns:
        expected=set()
        for rid in bn.relationship_set:
            r=estimator.schema.relationship_dictionary[rid];expected.update([r.start,r.end])
        assert bn.table_set==expected,(bn.table_set,expected)
    # Independent SQL check for all 146 full queries, using grouped exact joins.
    sys.path.insert(0,str(ROOT/'real_ce_benchmark'))
    import benchmark
    db,_=benchmark.load()
    truths=[]
    for i,(q,metadata) in enumerate(zip(compiled,queries)):
        statement=estimator.statement_for(q)
        actual=db.execute(benchmark.grouped(statement)).fetchone()[0]
        assert actual==metadata['truth'],(i,actual,metadata['truth'])
        truths.append(dict(index=i,truth=int(actual)))
    db.close()
    max_difference=0.
    if a.result:
        d=json.loads(a.result.read_text())
        for r,q in zip(d['rows'],compiled):
            estimate=float(estimator.estimate(q));difference=abs(estimate-r['estimate'])/max(1.,abs(estimate));max_difference=max(max_difference,difference)
            assert math.isclose(estimate,r['estimate'],rel_tol=1e-12,abs_tol=1e-8)
    out=dict(source_commit=commit,unchanged_source_files=len(hashes),source_hashes=hashes,
        original_entrypoint='DataPrepare.query_prepare_BayesCard.prepare_join_queries + BN_ensemble.parse_query_all/cardinality',
        query_subquery_checks=len(checks),checks=checks,full_query_sql_checks=truths,
        result_max_relative_difference=max_difference,referential_integrity=estimator.integrity,
        constructor_note='Each original BN constructor receives a fresh table_set=set(), avoiding its shared mutable default. No upstream source code is patched.')
    (root/'validation.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Validated',len(checks),'original/wrapper estimates,',len(truths),'SQL truths and',len(hashes),'unchanged source files.',flush=True)

if __name__=='__main__':main()

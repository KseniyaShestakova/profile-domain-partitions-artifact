"""Validate source provenance, native evaluator parity, and STATS SQL semantics."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import types

from deepdb_stats import OriginalStatsDeepDB, HERE
from common import full, subset, sql
from optimizer import connected

ROOT = HERE.parent
COMMIT = '655ada13a043a4226a239b0c0a65bcdefef87a02'


def main():
    p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True)
    p.add_argument('--result',type=Path);a=p.parse_args();root=a.artifact.resolve()
    tables,domains,queries,compiled,*_=full.bench.study.load('stats')
    estimator=OriginalStatsDeepDB(tables,domains,None,root,{},root)
    from evaluation.cardinality_evaluation import evaluate_cardinalities
    from ensemble_compilation.spn_ensemble import read_ensemble
    models=[]
    for spn in estimator.ensemble.spns:
        expected=set()
        for relationship in spn.relationship_set:
            r=estimator.ensemble.schema_graph.relationship_dictionary[relationship]
            expected.update([r.start,r.end])
        if expected:assert expected==spn.table_set
        models.append(dict(tables=sorted(spn.table_set),relationships=sorted(spn.relationship_set),
            columns=len(spn.column_names),sample_rows=spn.full_sample_size,full_join_size=spn.full_join_size))
    names=subprocess.check_output(['git','-C',str(HERE/'vendor/DeepDB'),'ls-tree','-r','--name-only',COMMIT],text=True).splitlines()
    hashes={};patches=[]
    for name in names:
        if not name.endswith('.py'):continue
        original=subprocess.check_output(['git','-C',str(HERE/'vendor/DeepDB'),'show',COMMIT+':'+name])
        actual=(root/'source'/name).read_bytes()
        expected=original
        if name=='data_preparation/join_data_preparation.py':
            for key in ('left_attribute','right_attribute'):
                old=('df_samples.merge(next_table_data, right_index=True, left_on='+key+')').encode()
                new=('df_samples.rename_axis(None).merge(next_table_data, right_index=True, left_on='+key+')').encode()
                expected=expected.replace(old,new)
            patches.append(name)
        assert actual==expected,name
        hashes[name]=hashlib.sha256(actual).hexdigest()
    unique={}
    for query in compiled:
        for mask in range(1,1<<len(query[0])):
            if connected(query,mask):
                q=subset(query,mask);unique.setdefault(sql(q),q)
    # The file evaluator follows the published cardinality-evaluation function.
    # Its reference truth is used only to compute diagnostics, never by inference.
    path=root/'native_validation.sql'
    path.write_text('\n'.join(estimator.statement_for(q) for q in unique.values())+'\n')
    truth_path=root/'native_validation_truth.csv'
    with truth_path.open('w') as f:
        w=csv.writer(f);w.writerow(['query_no','cardinality_true'])
        w.writerows((i,1) for i in range(len(unique)))
    # The stock batch evaluator retains expectation answers across queries.
    # Match the benchmark's declared no-answer-cache policy in the native
    # evaluator too, without changing its parser, planning or inference code.
    # Keep the stock cached batch output as a separate diagnostic artifact.
    cached_path=root/'native_predictions_cached.csv'
    if not cached_path.exists():
        prior=root/'native_predictions.csv'
        if prior.exists():prior.rename(cached_path)
        else:
            evaluate_cardinalities(str(estimator.model),None,str(path),str(cached_path),
                estimator.ensemble.schema_graph,True,str(estimator.rdc),
                true_cardinalities_path=str(truth_path),max_variants=1,
                merge_indicator_exp=True,exploit_overlapping=True)
    reference_ensemble=read_ensemble(str(estimator.model),build_reverse_dict=True)
    scope=dict(evaluate_cardinalities.__globals__)
    original_parse=scope['parse_query']
    def parse_without_previous_answers(*args,**kwargs):
        reference_ensemble.cached_expecation_vals.clear()
        return original_parse(*args,**kwargs)
    scope['read_ensemble']=lambda *args,**kwargs:reference_ensemble
    scope['parse_query']=parse_without_previous_answers
    native_evaluator=types.FunctionType(evaluate_cardinalities.__code__,scope,
        evaluate_cardinalities.__name__,evaluate_cardinalities.__defaults__)
    native_evaluator(str(estimator.model),None,str(path),str(root/'native_predictions.csv'),
        estimator.ensemble.schema_graph,True,str(estimator.rdc),
        true_cardinalities_path=str(truth_path),max_variants=1,
        merge_indicator_exp=True,exploit_overlapping=True)
    with (root/'native_predictions.csv').open() as f:reference=list(csv.DictReader(f))
    with cached_path.open() as f:cached=list(csv.DictReader(f))
    assert len(cached)==len(reference)
    cache_differences=[]
    for i,(old,new) in enumerate(zip(cached,reference)):
        x=float(old['cardinality_predict']);y=float(new['cardinality_predict'])
        if not math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-7):
            cache_differences.append(dict(index=i,query=new['query'],cached=x,uncached=y))
    cache_collisions=[]
    if cache_differences:
        # Diagnose the first differing prefix without changing the values
        # returned by the original cache or any source files.
        from ensemble_compilation.probabilistic_query import IndicatorExpectation, Expectation
        diagnostic=read_ensemble(str(estimator.model),build_reverse_dict=True)
        current={};origins={};model_ids={id(s):i for i,s in enumerate(diagnostic.spns)}
        class TracedCache(dict):
            def get(self,key,default=None):
                if key in self and origins.get(key)!=current.get('model'):
                    cache_collisions.append(dict(query_index=current['query_index'],
                        cached_model=origins.get(key),requested_model=current.get('model')))
                return super().get(key,default)
            def __setitem__(self,key,value):
                origins[key]=current.get('model')
                return super().__setitem__(key,value)
        diagnostic.cached_expecation_vals=TracedCache()
        originals={cls:cls.__hash__ for cls in (IndicatorExpectation,Expectation)}
        def traced_hash(original):
            def call(factor):
                current['model']=model_ids.get(id(factor.spn))
                return original(factor)
            return call
        try:
            for cls,original in originals.items():cls.__hash__=traced_hash(original)
            for i,statement in enumerate(path.read_text().splitlines()):
                current['query_index']=i
                parsed=original_parse(statement,diagnostic.schema_graph)
                value=diagnostic.cardinality(parsed,rdc_spn_selection=True,pairwise_rdc_path=str(estimator.rdc),
                    merge_indicator_exp=True,max_variants=1,exploit_overlapping=True,
                    return_factor_values=True,gen_code_stats=estimator.GenCodeStats())[2]
                assert math.isclose(float(value),float(cached[i]['cardinality_predict']),rel_tol=1e-10,abs_tol=1e-7)
                if i==cache_differences[0]['index']:break
        finally:
            for cls,original in originals.items():cls.__hash__=original
        assert cache_collisions, 'Cache explanation needs further diagnosis'
    checks=[]
    for r,(statement,q) in zip(reference,unique.items()):
        native=float(r['cardinality_predict']);wrapped=estimator.estimate(q)
        assert math.isclose(native,wrapped,rel_tol=1e-10,abs_tol=1e-7),(statement,native,wrapped)
        checks.append(dict(common_sql=statement,estimate=wrapped))
    assert len(reference)==len(unique)
    import duckdb
    sys.path.insert(0,str(ROOT/'real_ce_benchmark'))
    import benchmark
    db=duckdb.connect(str(root/'training_counts.duckdb'),read_only=True);db.execute('SET threads=1')
    truths=[]
    for i,(q,metadata) in enumerate(zip(compiled,queries)):
        actual=int(db.execute(benchmark.grouped(estimator.statement_for(q))).fetchone()[0])
        assert actual==metadata['truth'],(i,actual,metadata['truth'])
        truths.append(dict(index=i,truth=actual))
    # Audit a normalization assumption in the literal upstream training path.
    # Retain the requested original model, rather than silently correcting it.
    rid='postLinks.RelatedPostId = posts.Id'
    target=next(s for s in estimator.ensemble.spns if s.relationship_set=={rid})
    inner=int(db.execute('SELECT COUNT(*) FROM posts p JOIN postLinks l ON l.RelatedPostId=p.Id').fetchone()[0])
    outer=int(db.execute('SELECT COUNT(*) FROM posts p FULL OUTER JOIN postLinks l ON l.RelatedPostId=p.Id').fetchone()[0])
    statement='SELECT COUNT(*) FROM posts p, postLinks l WHERE l.RelatedPostId = p.Id;'
    estimator.ensemble.cached_expecation_vals.clear()
    estimate=float(estimator.ensemble.cardinality(original_parse(statement,estimator.ensemble.schema_graph),
        rdc_spn_selection=True,pairwise_rdc_path=str(estimator.rdc),merge_indicator_exp=True,
        max_variants=1,exploit_overlapping=True,return_factor_values=True,gen_code_stats=estimator.GenCodeStats())[2])
    normalization=dict(relationship=rid,stored_full_join_size=target.full_join_size,
        training_sample_rows=target.full_sample_size,exact_inner_join=inner,exact_full_outer_join=outer,
        unfiltered_original_estimate=estimate,inner_squared_over_outer=inner*inner/outer,
        note='Original candidate_evaluation executes an inner COUNT and stores it as full_join_size for a model learned on full-outer rows. No correction is applied in the reported original-artifact run.')
    assert target.full_join_size==inner and outer!=inner
    assert math.isclose(estimate,inner*inner/outer,rel_tol=1e-10,abs_tol=1e-7)
    db.close()
    difference=0.
    if a.result:
        d=json.loads(a.result.read_text())
        for r,q in zip(d['rows'],compiled):
            if r.get('estimate') is None:continue
            estimate=estimator.estimate(q)
            difference=max(difference,abs(estimate-r['estimate'])/max(1.,abs(estimate)))
            assert math.isclose(estimate,r['estimate'],rel_tol=1e-10,abs_tol=1e-7)
    out=dict(source_commit=COMMIT,verified_source_files=len(hashes),source_hashes=hashes,
        compatibility_files=patches,models=models,query_subquery_checks=len(checks),checks=checks,
        native_evaluator_policy='Original evaluator bytecode with loaded-model reuse and cross-query expectation cache cleared at each parse; same policy as timed wrapper',
        stock_batch_cache_differences=cache_differences,
        observed_cross_model_cache_hits=cache_collisions,
        normalization_audit=normalization,
        full_query_sql_checks=truths,result_max_relative_difference=difference,
        referential_integrity=estimator.integrity)
    (root/'validation.json').write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({k:v for k,v in out.items() if k not in ('source_hashes','checks','full_query_sql_checks')}),flush=True)

if __name__=='__main__':main()

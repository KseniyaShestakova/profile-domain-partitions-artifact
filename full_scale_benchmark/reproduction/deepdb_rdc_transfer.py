"""Original RDC construction on supplied schemas, retaining upstream COUNT semantics.

The exact training COUNT callback executes the original SQL in DuckDB. No
normalization correction, ensemble-selection change, or reduced samples is used.
An optional scoped training context supports caller-audited schema transport
edge cases; existing callers retain the original default path.
"""
import argparse
import json
import logging
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from original_transfer import ROOT, Transport, export_source, run_one


class OriginalRDC(Transport):
    def __init__(self,tables,domains,training,directory,config,training_context=None):
        start=time.perf_counter();stages={};stage='source_and_transport';tick=start
        def finish(name):
            nonlocal tick
            now=time.perf_counter();stages[name]=now-tick;tick=now
            (directory/'build_stages.json').write_text(json.dumps(stages,indent=2)+'\n')
        try:
            export_source('deepdb',directory)
            from ensemble_compilation.graph_representation import SchemaGraph,Table
            from data_preparation.prepare_single_tables import prepare_all_tables
            from data_preparation.join_data_preparation import prepare_sample_hdf
            from ensemble_creation.rdc_based import candidate_evaluation
            import ensemble_creation.rdc_based as rdc_module
            from ensemble_compilation.spn_ensemble import read_ensemble
            from ensemble_compilation.physical_db import DBConnection
            from evaluation.utils import parse_query
            from evaluation.cardinality_evaluation import GenCodeStats
            named,_=self.setup(tables,domains,directory,SchemaGraph,Table)
            hdf=directory/'hdf';hdf.mkdir();models=directory/'models';models.mkdir()
            finish(stage);stage='prepare'
            prepare_all_tables(self.schema,str(hdf),csv_seperator=',',max_table_data=100000000)
            finish(stage);stage='rdc_samples'
            prepare_sample_hdf(self.schema,str(hdf),100000000,10000)
            finish(stage);stage='rdc_selection_and_training'
            import duckdb
            db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='4GB'")
            for name,frame in named.items():db.register(name,frame)
            previous=DBConnection.get_result
            def exact_count(connection,statement):
                assert statement.strip().upper().startswith('SELECT COUNT(*) FROM ')
                t=time.perf_counter();count=int(db.execute(statement).fetchone()[0])
                with (directory/'training_counts.jsonl').open('a') as f:
                    f.write(json.dumps(dict(sql=statement,count=count,seconds=time.perf_counter()-t))+'\n')
                return count
            DBConnection.get_result=exact_count
            self.rdc=models/'pairwise_rdc.pkl'
            try:
                with training_context(self, rdc_module) if training_context else nullcontext():
                    candidate_evaluation(self.schema,str(hdf),10000,
                        [10000000,10000000,1000000,1000000,1000000],100000000,
                        str(models),'supplied',[10,10,5,1,1],5,3,.3,str(self.rdc))
            finally:DBConnection.get_result=previous;db.close()
            finish(stage);stage='load_inference_state'
            path=models/'ensemble_join_3_budget_5_10000000.pkl'
            self.ensemble=read_ensemble(str(path),build_reverse_dict=True)
            self.parse=parse_query;self.GenCodeStats=GenCodeStats
            finish(stage)
            self.metrics=dict(preprocessing_seconds=sum(stages.values()),preprocessing_stages=stages,
                serialized_state_bytes=sum(p.stat().st_size for p in (path,self.rdc,directory/'transport.json',directory/'schema.pkl')),
                implementation='Original candidate_evaluation RDC ensemble and interpreted inference; supplied schema; original exact COUNT SQL executed in DuckDB',
                config='Public README RDC strategy: budget5/max3joins/10000 RDC rows/10000 candidates; samples10m,10m,1m,1m,1m; postsampling10,10,5,1,1; learning threshold0.3',
                normalization='Unmodified upstream database branch: inner COUNT assigned to full_join_size even for outer-join training samples; known normalization mismatch retained',
                source_schema='Supplied canonical numeric schema; reversible identifiers; no target-query training',
                inference_policy='Original RDC selection/max_variants1/overlap/indicator merging; cross-query expectation cache cleared',
                model_populations=[dict(tables=sorted(s.table_set),relationships=sorted(s.relationship_set),population=float(s.full_join_size)) for s in self.ensemble.spns])
            (directory/'build_metrics.json').write_text(json.dumps(self.metrics,indent=2)+'\n')
        except Exception:
            (directory/'build_failure_stage.json').write_text(json.dumps(dict(stage=stage,completed_stages=stages,elapsed_seconds=time.perf_counter()-start),indent=2)+'\n')
            raise

    def estimate(self,query):
        parsed=self.parse(self.statement(query),self.schema)
        self.ensemble.cached_expecation_vals.clear()
        return float(self.ensemble.cardinality(parsed,rdc_spn_selection=True,pairwise_rdc_path=str(self.rdc),
            merge_indicator_exp=True,max_variants=1,exploit_overlapping=True,return_factor_values=True,
            gen_code_stats=self.GenCodeStats())[2])



class ComponentRDC:
    """Dispatch independent schema components to independent upstream pipelines.

    No edge is added or removed within a component. This avoids the upstream
    sampler's nonterminating traversal on a disconnected whole-schema input.
    Cross-component queries are rejected, rather than assigned custom estimates.
    """
    def __init__(self,tables,domains,training,directory,config):
        from adapters.learned import relationships
        import networkx as nx
        graph=nx.Graph();graph.add_nodes_from(tables)
        graph.add_edges_from((child,parent) for child,fk,parent,pk in relationships(tables,domains))
        components=sorted((sorted(c) for c in nx.connected_components(graph)))
        self.models=[]
        start=time.perf_counter()
        if len(components)==1:
            model=OriginalRDC(tables,domains,training,directory,config)
            self.models=[(set(tables),model)];self.metrics=model.metrics
            return
        for i,component in enumerate(components):
            part=directory/('component_'+str(i));part.mkdir()
            component_tables={t:frame for t,frame in tables.items() if t in component}
            component_domains={d:[(t,c) for t,c in roles if t in component] for d,roles in domains.items() if any(t in component for t,c in roles)}
            model=OriginalRDC(component_tables,component_domains,training,part,config)
            self.models.append((set(component),model))
        self.metrics=dict(preprocessing_seconds=time.perf_counter()-start,
            serialized_state_bytes=sum(m.metrics['serialized_state_bytes'] for _,m in self.models),
            implementation='Original RDC pipeline independently per disconnected schema component; query dispatch only; unchanged upstream algorithms',
            normalization='Unmodified upstream inner COUNT/full-outer training normalization mismatch retained',
            config=self.models[0][1].metrics['config'],components=components,
            component_metrics=[m.metrics for _,m in self.models],
            inference_policy='Route to the unique containing component; original RDC selection; reject cross-component queries')
        (directory/'components.json').write_text(json.dumps(components,indent=2)+'\n')
        self.metrics['serialized_state_bytes']+=(directory/'components.json').stat().st_size
        (directory/'build_metrics.json').write_text(json.dumps(self.metrics,indent=2)+'\n')
    def estimate(self,query):
        tables={atom[0] for atom in query[0]}
        for component,model in self.models:
            if tables<=component:return model.estimate(query)
        raise NotImplementedError('Cross-component RDC queries are unsupported')


def main():
    p=argparse.ArgumentParser();p.add_argument('dataset');p.add_argument('--output',required=True);a=p.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s')
    run_one.adapter=lambda _:ComponentRDC
    args=argparse.Namespace(dataset=a.dataset,method='deepdb',output=a.output,repeats=3,execution_repeats=3,
        query_timeout=60.,limit=0,skip_execution=False,allow_inference_policy_change=False,reuse_result=None,
        walks=1000,seed=17,training_rows=10000000,exit_after_final_save=True)
    try:code=run_one.run(args)
    finally:
        from upstream_cleanup import close_training_pools
        close_training_pools()
    raise SystemExit(code)
if __name__=='__main__':main()

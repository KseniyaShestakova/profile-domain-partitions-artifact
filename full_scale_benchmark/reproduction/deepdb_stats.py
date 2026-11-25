"""Minimal SQL/E2E wrapper for an original RDC-trained DeepDB STATS ensemble."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import run_one
from common import OPS
from deepdb_stats_schema import RELATIONSHIPS


class OriginalStatsDeepDB:
    def __init__(self, tables, domains, training, directory, config, artifact):
        self.artifact = artifact
        sys.path.insert(0, str(artifact / 'source'))
        from ensemble_compilation.spn_ensemble import read_ensemble
        from evaluation.utils import parse_query
        from evaluation.cardinality_evaluation import GenCodeStats
        self.parse, self.GenCodeStats = parse_query, GenCodeStats
        self.model = artifact / 'models/ensemble_join_3_budget_5_10000000.pkl'
        self.rdc = artifact / 'models/pairwise_rdc.pkl'
        self.ensemble = read_ensemble(str(self.model), build_reverse_dict=True)
        self.parents = {}; self.integrity = []
        for child, fk, parent, pk in RELATIONSHIPS:
            self.parents[child, fk] = (parent, pk)
            self.parents[parent, pk] = (parent, pk)
            primary = tables[parent][pk]; foreign = tables[child][fk]
            missing = int((foreign.notna() & ~foreign.isin(primary)).sum())
            assert primary.notna().all() and primary.is_unique and missing == 0
            self.integrity.append(dict(child=[child,fk],parent=[parent,pk],missing=missing,pk_unique=True))
        (directory / 'referential_integrity.json').write_text(json.dumps(self.integrity,indent=2)+'\n')
        stages = {s:json.loads((artifact/(s+'.json')).read_text())['seconds'] for s in ('prepare','rdc_samples','train')}
        self.metrics = dict(preprocessing_seconds=sum(stages.values()), preprocessing_stages=stages,
            serialized_state_bytes=self.model.stat().st_size+self.rdc.stat().st_size,
            state_size_kind='Original serialized RDC ensemble and pairwise RDC metadata; training HDFs excluded',
            implementation='Original DeepDB RDC ensemble, interpreted inference, max_variants=1, overlap and indicator merging enabled',
            source_commit='655ada13a043a4226a239b0c0a65bcdefef87a02',
            preprocessing_note='Includes CSV/date transport, training-count database creation, original HDF/fanout and RDC sample construction, RDC selection, join sampling, training, exact COUNTs and serialization. Imports and online model loading excluded.',
            compatibility='Pandas index-name ambiguity fix in two sample-merge branches; values and join keys unchanged',
            timing_scope='SQL serialization/parsing, RDC selection, factor construction/evaluation; cross-call expectation cache cleared',
            schema_note='STATS schema supplied because the original DeepDB release has no STATS pipeline; published JOB-light RDC hyperparameters used without query tuning')
        train = json.loads((artifact / 'train.json').read_text())
        if train.get('normalization') == 'upstream estimated full-outer join size':
            self.metrics['normalization'] = train['normalization']
            self.metrics['preprocessing_note'] = 'Original preparation and RDC training with physical_db_name=None; no exact training COUNT override. Preparation includes CSV/date transport and auxiliary count database construction.'

    def statement_for(self, query):
        sources = []; predicates = []; groups = {}; refs = {}
        for i, (table, columns, axes, filters) in enumerate(query[0]):
            assert table not in refs, 'Upstream self-join support not assumed'
            # The original parser accepts implicit aliases, not the SQL AS token.
            alias = 'q'+chr(97+i); refs[table] = alias; sources.append(table+' '+alias)
            for column, axis in zip(columns, axes):
                groups.setdefault(axis, []).append((table,column,alias+'.'+column))
            for column, op, value in filters:
                value = float(value)
                if column.endswith('Date'):
                    value = value/1e6 - 1279497600  # 2010-07-19 UTC
                literal = str(int(value)) if value.is_integer() else repr(value)
                predicates.append(alias+'.'+column+' '+OPS[op]+' '+literal)
        for members in groups.values():
            parents = {self.parents[t,c] for t,c,_ in members}
            assert len(parents) == 1
            parent, column = next(iter(parents))
            if parent in refs and not any(t==parent and c==column for t,c,_ in members):
                raise NotImplementedError('A distinct parent alias would be required')
            if parent not in refs:
                alias = 'bridge'+chr(97+len(refs)); refs[parent]=alias
                sources.append(parent+' '+alias)
            anchor = refs[parent]+'.'+column
            for _, _, reference in members:
                if reference != anchor:
                    predicates.append(reference+' = '+anchor)
        return 'SELECT COUNT(*) FROM '+', '.join(sources)+(' WHERE '+' AND '.join(predicates) if predicates else '')+';'

    def estimate(self, query):
        parsed = self.parse(self.statement_for(query), self.ensemble.schema_graph)
        self.ensemble.cached_expecation_vals.clear()
        _, _, value, _ = self.ensemble.cardinality(parsed,
            rdc_spn_selection=True, pairwise_rdc_path=str(self.rdc),
            merge_indicator_exp=True, max_variants=1, exploit_overlapping=True,
            return_factor_values=True, gen_code_stats=self.GenCodeStats())
        return float(value)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact', type=Path, required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--skip-execution',action='store_true')
    p.add_argument('--execution-repeats',type=int,default=3)
    a = p.parse_args()
    run_one.adapter = lambda method:lambda *args:OriginalStatsDeepDB(*args,artifact=a.artifact.resolve())
    settings = argparse.Namespace(dataset='stats',method='deepdb',output=a.output,
        repeats=3,execution_repeats=a.execution_repeats,query_timeout=60.,limit=a.limit,
        skip_execution=a.skip_execution,allow_inference_policy_change=False,reuse_result=None,
        walks=1000,seed=17,training_rows=10000000)
    raise SystemExit(run_one.run(settings))

if __name__ == '__main__':
    main()

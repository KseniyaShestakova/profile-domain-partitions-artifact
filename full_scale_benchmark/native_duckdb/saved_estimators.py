"""Reload additional published-cohort states; never reload saved predictions."""
import importlib.util
import json
import os
from pathlib import Path
import pickle
import sys
import builtins
import io
import types


def transport(estimator, source):
    from adapters.learned import Names
    document = json.loads((source / 'transport.json').read_text())
    estimator.names = Names({})
    estimator.names.tables, estimator.names.columns = document['tables'], document['columns']
    estimator.parents = {}
    for r in document.get('integrity', []):
        child, parent = tuple(r['child']), tuple(r['parent'])
        estimator.parents[child] = parent
        estimator.parents[parent] = parent
    estimator.invalid_parents = {tuple(r['child']) for r in document.get('integrity', []) if r['missing']}
    return estimator

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / 'full_scale_benchmark/results'


def load(kind, tables, domains, training, directory, config):
    dataset = config.get('dataset', 'imdb_full')
    selections = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    meta = selections[dataset]['sources'].get(kind)
    selected = Path(meta['source']).parent if meta and meta.get('source') else None
    args = (tables, domains, training, directory, config)
    if kind == 'duckdb':
        from adapters.local import DuckDB
        return DuckDB(*args)
    if kind == 'factorjoin_stats100':
        from factorjoin_stats import OriginalFactorJoin
        from factorjoin_progressive import Progressive
        artifact = RESULTS / 'factorjoin_paper_pipeline_20261125/stats/artifact'
        return Progressive(OriginalFactorJoin(*args, artifact=artifact, model_name='model_stats_greedy_100.pkl',
            implementation='Original STATS greedy 100-bin BN; query-local 2D progressive reuse'))
    if kind == 'factorjoin_job_sampling':
        from factorjoin_job_sampling import JobSampling
        estimator = JobSampling.reload(RESULTS / f'factorjoin_paper_pipeline_20261125/{dataset}', directory)
        accepted = RESULTS / f'factorjoin_paper_pipeline_native_20261125/{dataset}/result.json'
        import hashlib
        estimator.metrics.update(accepted_inference_reference=str(accepted),
            accepted_inference_reference_sha256=hashlib.sha256(accepted.read_bytes()).hexdigest(),
            preserved_original_numerical_failure='Full IMDb query index 16: original routine returns NaN; no substituted estimate',
            configuration_note='Requested 100 bins; actual full-IMDb title.id bins 39; 1% fixed Bernoulli samples, n_dim_dist=1, fixed_start_key; released title.id=800 default differs')
        return estimator
    if kind in ('factorjoin', 'bayescard', 'deepdb', 'deepdb_python', 'lpbound'):
        return primary_model(kind, dataset, selected, args)
    if kind == 'tkhist':
        from adapters.tkhist import imports
        imports()
        source = RESULTS / f'tkhist_authorpaths_20261123/{dataset}/tkhist'
        estimator = pickle.loads((source / 'estimator.pkl').read_bytes())
    elif kind == 'deepdb_relationship':
        source = selected
        sys.path.insert(0, str(source / 'source'))
        from original_transfer import DeepDB
        from adapters.learned import Names
        from ensemble_compilation.spn_ensemble import read_ensemble
        from evaluation.utils import parse_query
        from evaluation.cardinality_evaluation import GenCodeStats
        estimator = DeepDB.__new__(DeepDB)
        estimator.schema = pickle.loads((source / 'schema.pkl').read_bytes())
        transport = json.loads((source / 'transport.json').read_text())
        estimator.names = Names({})
        estimator.names.tables, estimator.names.columns = transport['tables'], transport['columns']
        estimator.parents = {}
        for r in transport['integrity']:
            child, parent = tuple(r['child']), tuple(r['parent'])
            estimator.parents[child] = parent
            estimator.parents[parent] = parent
        estimator.invalid_parents = {tuple(r['child']) for r in transport['integrity'] if r['missing']}
        estimator.ensemble = read_ensemble(str(source / 'models/ensemble_relationships_supplied_1000000.pkl'),
                                         build_reverse_dict=True)
        estimator.parse, estimator.GenCodeStats = parse_query, GenCodeStats
        estimator.rdc = None
    elif kind == 'postgres':
        import psycopg2
        from adapters.postgres import Estimator
        source = RESULTS / f'postgres_native_fixed_20261125/{dataset}/postgres'
        old = json.loads((source / 'result.json').read_text())
        estimator = Estimator.__new__(Estimator)
        estimator.directory, estimator.trace = directory, {}
        estimator.schema = old['metrics']['schema']
        estimator.pg = psycopg2.connect(os.environ.get('CARDEST_POSTGRES_PG_DSN',
                                                      'dbname=postgres host=/tmp port=55432'))
        estimator.pg.autocommit = True
        with estimator.pg.cursor() as cur:
            cur.execute('SET search_path TO ' + estimator.schema + ',pg_catalog')
            cur.execute('SET max_parallel_workers_per_gather=0')
            cur.execute('SET jit=off')
            cur.execute("SET statement_timeout='60s'")
            cur.execute("SELECT row_to_json(s) FROM pg_stats s WHERE schemaname=%s ORDER BY tablename,attname",
                        (estimator.schema,))
            estimator.initial_statistics = [r[0] for r in cur.fetchall()]
            estimator.initial_relations = estimator.relations(cur)
            verify_populations(cur, tables)
    elif kind == 'price':
        import torch
        import psycopg2
        from adapters.price_original_shared import Estimator
        source = selected
        old = json.loads((source / 'result.json').read_text())
        vendor = ROOT / 'full_scale_benchmark/vendor/PRICE'
        upstream = source / 'original_source'
        sys.path[:0] = [str(upstream), str(upstream / 'setup')]
        spec = importlib.util.spec_from_file_location('reloaded_price_features', upstream / 'setup/features_tool.py')
        feature_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(feature_module)
        from model.encoder import RegressionModel
        from utils.model.padding import features_padding
        estimator = Estimator.__new__(Estimator)
        torch.set_num_threads(1)
        estimator.torch, estimator.dataset = torch, dataset
        name = 'imdb' if dataset == 'imdb_full' else dataset
        estimator.features, estimator.padding = feature_module.Sql2Feature(name, 40, 'test'), features_padding
        meta = pickle.loads((upstream / f'datas/statistics/test/{name}/abbrev_col_type.pkl').read_bytes())
        estimator.alias = meta['abbrev']
        estimator.table_names = {t: t.lower() for t in tables}
        estimator.columns = {t: {c: c.lower() for c in frame} for t, frame in tables.items()}
        if dataset == 'financial':
            estimator.table_names['orders'] = 'order1'
            estimator.columns['district']['A1'] = 'district_id'
        estimator.model = RegressionModel(1, 2, 2, 1, 40, 4, 43, 512, 1024, 1, 256, 6, 8, .2)
        weights = torch.load(vendor / 'results/model_params.pth', map_location='cpu')
        estimator.model.load_state_dict({k.removeprefix('module.'): v for k, v in weights.items()}, strict=True)
        estimator.model.eval()
        estimator.pg = psycopg2.connect(dbname=old['postgres_database'], host='/tmp', port=55435)
        estimator.pg.autocommit = True
        with estimator.pg.cursor() as cur:
            cur.execute('SET max_parallel_workers_per_gather=0')
            cur.execute("SET statement_timeout='300s'")
            verify_populations(cur, tables, estimator.table_names)
    elif kind == 'wanderjoin':
        import psycopg2
        from xdb_common import XDB
        source = selected
        old = json.loads((source / 'result.json').read_text())
        estimator = XDB.__new__(XDB)
        estimator.pg = None
        estimator.db = psycopg2.connect(dbname='postgres', host='/tmp', port=55433)
        estimator.db.autocommit = True
        estimator.schema = old['metrics']['schema']
        estimator.budget_ms = old['metrics']['budget_ms']
        estimator.initial_samples = old['metrics']['initial_samples']
        with estimator.db.cursor() as cur:
            cur.execute('SET search_path TO ' + estimator.schema)
            verify_populations(cur, tables)
    else:
        raise ValueError(kind)
    old = json.loads((source / 'result.json').read_text())
    estimator.metrics = dict(old['metrics'], source_result=str(source / 'result.json'),
                             preprocessing_attribution='Reloaded historical state; fresh online inference')
    return estimator


def verify_populations(cursor, tables, names=None):
    for table, frame in tables.items():
        cursor.execute('SELECT COUNT(*) FROM "' + (names or {}).get(table, table) + '"')
        count = int(cursor.fetchone()[0])
        if count != len(frame):
            raise AssertionError(('Saved estimator database population mismatch', table, count, len(frame)))


def primary_model(kind, dataset, source, args):
    tables, domains, training, directory, config = args
    if kind == 'factorjoin' and dataset in ('stats', 'imdb_full'):
        from factorjoin_stats import OriginalFactorJoin
        artifact = RESULTS / ('factorjoin_original_20261105_v2' if dataset == 'stats' else 'factorjoin_original_imdb_20261109')
        model = 'model_stats_greedy_200.pkl' if dataset == 'stats' else 'model_imdb-light_fixed_start_key_200.pkl'
        return OriginalFactorJoin(*args, artifact=artifact, model_name=model)
    if kind == 'bayescard' and dataset == 'stats':
        from bayescard_stats import OriginalStatsBayesCard
        return OriginalStatsBayesCard(*args, artifact=RESULTS / 'bayescard_stats_original_20261110', isolated_table_sets=True)
    if kind == 'bayescard' and dataset == 'imdb_full':
        from bayescard_imdb import OriginalBayesCard
        from native_duckdb.pk_bridge import ImdbPKBridge
        return ImdbPKBridge(OriginalBayesCard(*args, artifact=RESULTS / 'bayescard_original_20261105'), tables)
    if kind in ('deepdb', 'deepdb_python') and dataset == 'imdb_full':
        from deepdb_imdb import OriginalDeepDB
        from native_duckdb.pk_bridge import ImdbPKBridge
        return ImdbPKBridge(OriginalDeepDB(*args, artifact=RESULTS / 'deepdb_original_20261105', generated=kind == 'deepdb'), tables)
    if kind == 'deepdb' and dataset == 'stats':
        from deepdb_stats import OriginalStatsDeepDB
        return OriginalStatsDeepDB(*args, artifact=RESULTS / 'deepdb_stats_original_20261110')
    if kind == 'lpbound':
        if dataset in ('stats', 'imdb_full'):
            from lpbound_common import OriginalLpBound
            artifact = RESULTS / ('lpbound_original_stats_20261105' if dataset == 'stats' else 'lpbound_original_imdb_20261109')
            return OriginalLpBound(*args, artifact=artifact)
        from native_duckdb.reload_lpbound import ReloadedLpBound
        return ReloadedLpBound(source, directory)
    sys.path.insert(0, str(source / 'source'))
    if kind == 'factorjoin':
        sys.path.insert(0, str(ROOT / 'full_scale_benchmark/reproduction/deps_factorjoin'))
        import Join_scheme.data_prepare
        from original_transfer import FactorJoin
        model = FactorJoin.__new__(FactorJoin)
        transport(model, source)
        files = list((source / 'models').glob('model_*.pkl'))
        if len(files) != 1:
            raise ValueError(('Ambiguous FactorJoin model', files))
        model.model = pickle.loads(files[0].read_bytes())
        model.pair_views = pickle.loads((source / 'pair_bucket_views.pkl').read_bytes()) if (source / 'pair_bucket_views.pkl').exists() else {}
        for bn in model.model.bns.values():
            bn.init_inference_method()
    elif kind == 'bayescard':
        from original_transfer import BayesCard
        from DataPrepare import query_prepare_BayesCard as parser
        model = BayesCard.__new__(BayesCard)
        transport(model, source)
        model.schema = pickle.loads((source / 'schema.pkl').read_bytes())
        model.models = str(source / 'models') + '/'
        model.ensemble = parser.load_ensemble(model.schema, model.models)
        scope = dict(parser.prepare_join_queries.__globals__)
        scope['load_ensemble'] = lambda *a, **kw: model.ensemble
        scope['open'] = lambda path, *a, **kw: io.StringIO(model.sql_text) if path == '<online-query>' else builtins.open(path, *a, **kw)
        model.prepare = types.FunctionType(parser.prepare_join_queries.__code__, scope, parser.prepare_join_queries.__name__, parser.prepare_join_queries.__defaults__)
    elif kind == 'deepdb':
        from deepdb_rdc_transfer import OriginalRDC
        from ensemble_compilation.spn_ensemble import read_ensemble
        from evaluation.utils import parse_query
        from evaluation.cardinality_evaluation import GenCodeStats
        model = OriginalRDC.__new__(OriginalRDC)
        transport(model, source)
        model.schema = pickle.loads((source / 'schema.pkl').read_bytes())
        model.ensemble = read_ensemble(str(source / 'models/ensemble_join_3_budget_5_10000000.pkl'), build_reverse_dict=True)
        model.rdc = source / 'models/pairwise_rdc.pkl'
        model.parse, model.GenCodeStats = parse_query, GenCodeStats
    else:
        raise ValueError((kind, dataset))
    model.metrics = dict(json.loads((source / 'result.json').read_text())['metrics'],
                         source_result=str(source / 'result.json'),
                         preprocessing_attribution='Reloaded saved model; historical construction attributed')
    return model

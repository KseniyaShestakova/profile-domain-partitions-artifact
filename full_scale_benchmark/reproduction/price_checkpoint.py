"""Evaluate the published PRICE checkpoint on its bundled, original workloads.

Uses upstream SQL features, padding, model and q-error. CPU placement and bounded
batching are the only inference adaptations; no feature/schema adapter is used.
Bundled statistics and PostgreSQL estimates are reused, not rebuilt by this run.
"""
import argparse
import hashlib
import json
import pickle
from pathlib import Path
import sys
import time


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--datasets', nargs='+', choices=['imdb', 'stats', 'ergastf1', 'genome'], default=['imdb', 'stats'])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--batch-size', type=int, default=64)
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--source', type=Path, help='Isolated PRICE source with rebuilt statistics, otherwise the pinned vendor checkout')
    parser.add_argument('--workload', type=Path, help='Explicit workload for a single dataset; original feature/model pipeline retained')
    args = parser.parse_args()
    if args.batch_size < 1 or args.threads < 1:
        parser.error('batch-size and threads must be positive')
    if args.workload and len(args.datasets) != 1:
        parser.error('--workload requires exactly one dataset')
    root = Path(__file__).resolve().parents[2]
    source = args.source.resolve() if args.source else root / 'full_scale_benchmark/vendor/PRICE'
    args.output.mkdir(parents=True, exist_ok=False)
    sys.path[:0] = [str(source), str(source / 'setup')]
    import numpy as np
    import torch
    from features_tool import Sql2Feature
    from features_generate import lower_except_quotes
    from utils.model.padding import features_padding
    from utils.model.qerror import get_qerror
    from model.encoder import RegressionModel

    torch.set_num_threads(args.threads)
    torch.manual_seed(42)
    np.random.seed(42)
    checkpoint = source / 'results/model_params.pth'
    weights = torch.load(checkpoint, map_location='cpu')
    weights = {k.removeprefix('module.'): v for k, v in weights.items()}
    manifest = {
        'method': 'PRICE', 'track': 'published-checkpoint/original-workload',
        'checkpoint_sha256': sha256(checkpoint), 'torch': torch.__version__,
        'device': 'cpu', 'threads': args.threads, 'batch_size': args.batch_size,
        'training': 'published checkpoint; pretraining not rerun (user authorized)',
        'database_preprocessing_seconds': None,
        'statistics': 'explicit source override; inspect source construction manifest' if args.source else 'published artifacts; construction time unknown',
        'source_directory': str(source),
        'postgres_estimates': 'published workload fields; online EXPLAIN not timed',
        'e2e_seconds': None, 'datasets': {},
    }
    for dataset in args.datasets:
        workload = args.workload.resolve() if args.workload else source / 'datas/workloads/test' / dataset / 'workloads.sql'
        statistics = source / 'datas/statistics/test' / dataset
        extractor = Sql2Feature(dataset, 40, 'test')
        features, records, counts = [], [], []
        for index, line in enumerate(workload.read_text().splitlines()):
            sql, truth, pg, *_ = line.split('||')
            record = {'line': index + 1, 'sql': sql, 'truth': float(truth), 'postgres': float(pg)}
            records.append(record)
            if float(truth) <= 0 or float(pg) <= 0:
                record['status'] = 'excluded_by_upstream_nonpositive_cardinality_rule'
                continue
            start = time.perf_counter()
            try:
                result = extractor.create_sql_features(lower_except_quotes(sql))
                record['feature_seconds'] = time.perf_counter() - start
                if result is None:
                    record['status'] = 'unsupported_by_upstream_features'
                    continue
                feature, *dimensions = result
                features.append(feature)
                counts.append(dimensions)
                record['status'] = 'featured'
            except Exception as error:
                record['status'] = 'feature_error'
                record['error'] = repr(error)
        selected = [r for r in records if r['status'] == 'featured']
        if not selected:
            raise RuntimeError('No upstream features for ' + dataset)
        dimensions = list(zip(*counts))
        maxima = [max(d) for d in dimensions]
        start = time.perf_counter()
        padded, masks = features_padding(40, 4, 43, features, *dimensions)
        padding_seconds = time.perf_counter() - start
        model = RegressionModel(*maxima, hist_dim=40, table_dim=4, filter_dim=43,
                                query_hidden_dim=512, final_hidden_dim=1024,
                                output_dim=1, n_embd=256, n_layers=6,
                                n_heads=8, dropout_rate=.2)
        model.load_state_dict(weights, strict=True)
        model.eval()
        x = torch.stack(padded).float()
        mask = torch.stack(masks)
        pg = torch.log(torch.tensor([[r['postgres']] for r in selected], dtype=torch.float) + 1) + 1
        dims = [torch.tensor(d, dtype=torch.float).view(-1, 1) for d in dimensions]
        predictions, batch_seconds = [], []
        with torch.no_grad():
            model(x[:1], pg[:1], mask[:1], *[d[:1] for d in dims])
            for begin in range(0, len(selected), args.batch_size):
                end = begin + args.batch_size
                start = time.perf_counter()
                prediction = model(x[begin:end], pg[begin:end], mask[begin:end], *[d[begin:end] for d in dims])
                batch_seconds.append(time.perf_counter() - start)
                predictions.append(prediction.flatten())
            outputs = torch.cat(predictions)
            # Verify batching does not change the inference calculation.
            single = torch.cat([model(x[i:i+1], pg[i:i+1], mask[i:i+1], *[d[i:i+1] for d in dims]).flatten() for i in range(min(8, len(selected)))])
            torch.testing.assert_close(outputs[:len(single)], single, rtol=1e-5, atol=1e-5)
        labels = torch.log(torch.tensor([r['truth'] for r in selected], dtype=torch.float) + 1) + 1
        percentiles = [50, 90, 95, 99, 100]
        qerrors = get_qerror(outputs, labels, cuda=True, do_scale=True, percentile_list=percentiles)
        for record, prediction in zip(selected, outputs.tolist()):
            record['log_prediction'] = prediction
            record['estimate'] = float(np.exp(prediction - 1) - 1)
            record['status'] = 'ok'
        summary = {
            'queries': len(records), 'succeeded': len(selected),
            'workload_sha256': sha256(workload),
            'statistics_sha256': {p.name: sha256(p) for p in sorted(statistics.glob('*.pkl'))},
            'checkpoint_bytes': checkpoint.stat().st_size,
            'statistics_bytes': sum(p.stat().st_size for p in statistics.glob('*.pkl')),
            'feature_seconds': sum(r.get('feature_seconds', 0) for r in records),
            'padding_seconds': padding_seconds,
            'neural_batch_seconds': batch_seconds,
            'neural_amortized_ms': 1000 * sum(batch_seconds) / len(selected),
            'latency_scope': 'CPU batch forward pass only; not end-to-end online CE latency',
            'upstream_qerror_plus_one': dict(zip(map(str, percentiles), qerrors)),
            'batch_parity_checked_queries': len(single),
        }
        (args.output / (dataset + '.json')).write_text(json.dumps({'summary': summary, 'queries': records}, indent=2))
        manifest['datasets'][dataset] = summary
        (args.output / 'manifest.json').write_text(json.dumps(manifest, indent=2))
        print(json.dumps({dataset: summary}), flush=True)


if __name__ == '__main__':
    main()

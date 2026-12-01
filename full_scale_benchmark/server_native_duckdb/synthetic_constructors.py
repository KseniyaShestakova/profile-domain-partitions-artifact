"""Shared private PRICE server setup; no benchmark coordinator is invoked."""
import os
import sys
from protocol import ROOT


def price_model(job, tables, domains, directory, config, stack):
    from harness import skew_helpers
    baselines, _ = skew_helpers()
    from adapters.price_original_shared import Estimator
    dsn = stack.enter_context(baselines.price_server(directory))
    os.environ['PRICE_SHARED_DATASET'] = job['dataset']
    os.environ['PRICE_SHARED_PG_DSN'] = dsn
    metadata = job['reference_metrics'].get('column_metadata_source')
    if metadata:
        config = dict(config, column_metadata=str(ROOT / metadata))
    return Estimator(tables, domains, {}, directory, config)

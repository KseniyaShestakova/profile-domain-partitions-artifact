"""Original DeepDB preparation and RDC ensemble selection on STATS-CEB.

Only schema/data transport and exact-count DB backend are supplied here.
Parameters follow the public README's RDC-based JOB-light reproduction.
"""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import random
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
from deepdb_stats_schema import TABLES, schema_for


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact', type=Path, required=True)
    p.add_argument('--stage', choices=['prepare', 'rdc_samples', 'train'], required=True)
    p.add_argument('--estimated-join-size', action='store_true',
                   help='Use the unchanged upstream physical_db_name=None branch')
    a = p.parse_args(); root = a.artifact.resolve()
    sys.path[:0] = [str(root / 'source'), str(ROOT / 'full_scale_benchmark/deps_legacy')]
    import numpy as np
    import pandas as pd
    import duckdb
    from data_preparation.prepare_single_tables import prepare_all_tables
    from data_preparation.join_data_preparation import prepare_sample_hdf
    from ensemble_creation.rdc_based import candidate_evaluation
    from ensemble_compilation.physical_db import DBConnection
    random.seed(17); np.random.seed(17)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    for name in ('data', 'hdf', 'models'):
        (root / name).mkdir(parents=True, exist_ok=True)
    schema = schema_for(root / 'data')
    details = []; start = time.perf_counter()
    if a.stage == 'prepare':
        db = duckdb.connect(str(root / 'training_counts.duckdb'))
        db.execute('SET threads=1')
        for name, (rows, columns) in TABLES.items():
            source = ROOT / 'real_ce_benchmark/data' / (name + '.csv')
            frame = pd.read_csv(source)
            assert list(frame.columns) == columns.split() and len(frame) == rows
            for col in frame:
                if col.endswith('Date'):
                    frame[col] = (pd.to_datetime(frame[col])-pd.Timestamp('2010-07-19')).dt.total_seconds()
            frame.to_csv(root / 'data' / (name + '.csv'), index=False, header=False)
            db.execute('CREATE OR REPLACE TABLE "' + name + '" AS SELECT * FROM frame')
            details.append(dict(table=name, rows=rows, source_sha256=hashlib.sha256(source.read_bytes()).hexdigest()))
        db.close()
        prepare_all_tables(schema, str(root / 'hdf'), csv_seperator=',', max_table_data=100000000)
    elif a.stage == 'rdc_samples':
        prepare_sample_hdf(schema, str(root / 'hdf'), 100000000, 10000)
    else:
        db = None if a.estimated_join_size else duckdb.connect(str(root / 'training_counts.duckdb'), read_only=True)
        if db is not None:
            db.execute('SET threads=1'); db.execute("SET memory_limit='4GB'")
        def exact_count(self, statement):
            assert statement.strip().upper().startswith('SELECT COUNT(*) FROM ')
            t = time.perf_counter(); value = int(db.execute(statement).fetchone()[0])
            row = dict(sql=statement, count=value, seconds=time.perf_counter()-t)
            with (root / 'training_counts.jsonl').open('a') as f:
                f.write(json.dumps(row)+'\n')
            return value
        if db is not None:
            DBConnection.get_result = exact_count
        candidate_evaluation(schema, str(root / 'hdf'), 10000,
            [10000000,10000000,1000000,1000000,1000000], 100000000,
            str(root / 'models'), None if a.estimated_join_size else 'stats', [10,10,5,1,1], 5, 3, .3,
            str(root / 'models/pairwise_rdc.pkl'))
        if db is not None:
            db.close()
    result = dict(stage=a.stage, seconds=time.perf_counter()-start, details=details,
        source_commit='655ada13a043a4226a239b0c0a65bcdefef87a02', seed=17,
        settings='Public README RDC strategy: budget 5, max 3 joins, 10000 RDC samples, 10000 candidates, learning threshold .3',
        physical_db_name=None if a.estimated_join_size else 'stats',
        transport='Headerless CSV, dates in seconds since 2010-07-19; source algorithms unchanged',
        normalization='upstream estimated full-outer join size' if a.estimated_join_size else 'upstream database COUNT branch')
    (root / (a.stage+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result), flush=True)

if __name__ == '__main__':
    main()

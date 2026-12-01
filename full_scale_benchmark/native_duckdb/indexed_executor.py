"""Opt-in physical index treatment; leaves the existing no-index runner untouched."""
import hashlib
import time
from pathlib import Path

from common import quote

PRIMARY_KEYS = {
    'stats': {t: 'Id' for t in ('users', 'posts', 'comments', 'postHistory', 'votes', 'badges', 'postLinks', 'tags')},
    'financial': dict(account='account_id', card='card_id', client='client_id', disp='disp_id',
                      district='A1', loan='loan_id', orders='order_id', trans='trans_id'),
    # The common JOB-light projection retains no fact-table row identifiers.
    # Do not synthesize keys or change the common schema/population.
    'imdb_full': {'title': 'id'},
}
FOREIGN_KEYS = {
    'stats': {
        'comments': ['PostId', 'UserId'], 'badges': ['UserId'], 'tags': ['ExcerptPostId'],
        'postLinks': ['PostId', 'RelatedPostId'], 'postHistory': ['PostId', 'UserId'],
        'votes': ['PostId', 'UserId'], 'posts': ['OwnerUserId', 'LastEditorUserId'],
    },
    'financial': {'account': ['district_id'], 'client': ['district_id'],
                  'disp': ['client_id', 'account_id'], 'card': ['disp_id'],
                  'loan': ['account_id'], 'orders': ['account_id'], 'trans': ['account_id']},
    'imdb_full': {t: ['movie_id'] for t in
                  ('cast_info', 'movie_companies', 'movie_info', 'movie_info_idx', 'movie_keyword')},
}


def definitions(dataset, mode):
    if mode not in ('none', 'pk', 'pk_fk'):
        raise ValueError(mode)
    if dataset not in PRIMARY_KEYS:
        raise ValueError(dataset)
    rows = []
    if mode != 'none':
        rows += [dict(table=t, column=c, unique=True, role='pk') for t, c in PRIMARY_KEYS[dataset].items()]
    if mode == 'pk_fk':
        rows += [dict(table=t, column=c, unique=False, role='fk')
                 for t, columns in FOREIGN_KEYS[dataset].items() for c in columns]
    for row in rows:
        row['name'] = 'cardest_' + row['role'] + '_' + row['table'] + '_' + row['column']
        row['sql'] = ('CREATE UNIQUE INDEX ' if row['unique'] else 'CREATE INDEX ') + quote(row['name']) + \
            ' ON ' + quote(row['table']) + '(' + quote(row['column']) + ')'
    return rows


def build_indexes(db, dataset, mode):
    tick = time.perf_counter()
    indexes = definitions(dataset, mode)
    for index in indexes:
        if index['unique']:
            table, column = quote(index['table']), quote(index['column'])
            n, valid, distinct = map(int, db.query(
                f'SELECT COUNT(*), COUNT({column}), COUNT(DISTINCT {column}) FROM {table}')[0])
            if n != valid or valid != distinct:
                raise AssertionError(('Invalid primary key', index, n, valid, distinct))
        db.query(index['sql'])
    actual = db.query('SELECT index_name, table_name, is_unique FROM duckdb_indexes() ORDER BY index_name')
    expected = sorted((x['name'], x['table'], str(x['unique']).lower()) for x in indexes)
    if actual != expected:
        raise AssertionError(('Index catalog mismatch', expected, actual))
    return dict(mode=mode, index_type='ART', indexes=indexes, catalog_verified=True,
                build_and_validation_seconds=time.perf_counter()-tick,
                timing='Index construction and key validation excluded from online E2E',
                constraints='Unique PK indexes and nonunique FK-column indexes; no added FK constraints',
                projected_schema_note=('Only title.id is retained as a PK; fact-table id columns are absent'
                                       if dataset == 'imdb_full' else None))


def configure(dataset, mode):
    import native_optimizer
    original_connection = native_optimizer.connection

    def connection(original):
        db = original_connection(original)
        if 'index_treatment' not in db.metadata:
            db.metadata['index_treatment'] = build_indexes(db, dataset, mode)
            path = Path(__file__)
            db.metadata['index_integration_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        if db.metadata['index_treatment']['mode'] != mode:
            raise AssertionError('Mixed index treatments in one process')
        return db

    native_optimizer.connection = connection
    return native_optimizer

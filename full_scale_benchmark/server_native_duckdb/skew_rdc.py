"""Interpreted upstream RDC with an audited, lossless SKEW key dictionary."""
from contextlib import contextmanager
import math


def bridge_tables(tables, domains):
    import numpy as np
    import pandas as pd
    if set(tables) != {'r', 's', 't'} or domains != {'key': [(t, 'k') for t in tables]}:
        raise ValueError('SKEW RDC requires the original r/s/t repeated-key schema')
    if any(frame.k.isna().any() for frame in tables.values()):
        raise ValueError('SKEW key dictionary requires non-NULL join keys')
    keys = np.unique(np.concatenate([frame.k.to_numpy() for frame in tables.values()]))
    dictionary = pd.DataFrame({'k': keys})
    if not dictionary.k.is_unique or any(not frame.k.isin(keys).all() for frame in tables.values()):
        raise ValueError('Key dictionary does not preserve the source population')
    extended = dict(tables, keydict=dictionary)
    roles = {'key': [('keydict', 'k'), *domains['key']]}
    return extended, roles


def transport_for(tables, domains):
    """Build only the existing identifier/SQL transport, before model training."""
    from adapters.learned import Names, relationships
    from original_transfer import Transport
    transport = Transport.__new__(Transport)
    transport.names = Names(tables)
    named, mapped_domains = transport.names.data(tables, domains)
    transport.parents = {}
    for child, fk, parent, pk in relationships(named, mapped_domains):
        transport.parents[child, fk] = (parent, pk)
        transport.parents[parent, pk] = (parent, pk)
    transport.invalid_parents = set()
    return transport, named


def weighted_sql(statement):
    """Evaluate the actual transported SQL over multiplicity-preserving groups."""
    import sqlglot
    from sqlglot import exp
    if not statement.startswith('SELECT COUNT(*) FROM '):
        raise ValueError('Expected canonical cardinality SQL')
    parsed = sqlglot.parse_one(statement)
    tables = list(parsed.find_all(exp.Table))
    terms = [f'CAST({table.alias_or_name}.cardest_weight AS HUGEINT)' for table in tables]
    if not terms:
        raise ValueError('Missing transported tables')
    return statement.replace('SELECT COUNT(*)', 'SELECT COALESCE(SUM(' + '*'.join(terms) + '),0)', 1)


def independent_count(tables, query):
    """Python integer dot product of independently filtered per-key frequencies."""
    import numpy as np
    factors = []
    for table, _, _, predicates in query[0]:
        frame = tables[table]
        selected = np.ones(len(frame), dtype=bool)
        for column, op, value in predicates:
            selected &= op(frame[column].to_numpy(), value)
        keys, counts = np.unique(frame.k.to_numpy()[selected], return_counts=True)
        factors.append(dict(zip(keys.tolist(), counts.tolist())))
    common = set(factors[0])
    for factor in factors[1:]:
        common.intersection_update(factor)
    return sum(math.prod(factor[key] for factor in factors) for key in common)


def validate_transport(tables, domains, queries, directory):
    """Audit every candidate subset, not just the chosen plan or full query."""
    import duckdb
    from common import subset
    from optimizer import connected
    from protocol import save
    extended, roles = bridge_tables(tables, domains)
    transport, named = transport_for(extended, roles)
    rows = []
    with duckdb.connect() as db:
        db.execute('SET threads=1')
        for table, frame in named.items():
            grouped = frame.groupby(list(frame.columns), dropna=False).size().reset_index(name='cardest_weight')
            db.register(table, grouped)
        for index, query in enumerate(queries):
            for mask in range(1, 1 << len(query[0])):
                if not connected(query, mask):
                    continue
                part = subset(query, mask)
                statement = transport.statement(part)
                actual = int(db.execute(weighted_sql(statement)).fetchone()[0])
                expected = independent_count(tables, part)
                if actual != expected:
                    raise AssertionError(('SKEW RDC bridge changed cardinality', index, mask, actual, expected))
                rows.append(dict(query=index, mask=mask, sql=statement, exact_count=actual, verified=True))
    audit = dict(status='passed', queries=len(queries), connected_subplans=len(rows),
        dictionary_rows=len(extended['keydict']), dictionary_unique=True, source_keys_covered=True,
        verification='Actual upstream SQL over multiplicity-preserving grouped rows versus independent Python key-count products',
        use='Validation only; exact answers never supplied to estimator training or inference', rows=rows)
    save(directory / 'rdc_bridge_validation.json', audit)
    return extended, roles, transport, audit


@contextmanager
def empty_dictionary_rdc(model, rdc_module, audit):
    """Zero candidate correlation only for a verified attribute-free dictionary."""
    dictionary = model.names.tables['keydict']
    table = model.schema.table_dictionary[dictionary]
    if set(table.attributes) - set(table.primary_key):
        raise ValueError('RDC dictionary has non-key features; empty-feature compatibility is inapplicable')
    original = rdc_module.max_rdc
    def compatible(schema, left, right, *args, **kwargs):
        if dictionary in (left, right):
            audit.append(dict(left=left, right=right, rdc=0.0,
                reason='Dictionary has no modeled non-key attributes: empty cross-feature comparison'))
            return 0.0
        return original(schema, left, right, *args, **kwargs)
    rdc_module.max_rdc = compatible
    try:
        yield
    finally:
        rdc_module.max_rdc = original


class SkewRDC:
    def __init__(self, tables, domains, queries, directory, config):
        from deepdb_rdc_transfer import OriginalRDC
        from protocol import save
        extended, roles, transport, bridge_audit = validate_transport(tables, domains, queries, directory)
        exceptions = []
        def training_context(model, module):
            return empty_dictionary_rdc(model, module, exceptions)
        self.base = OriginalRDC(extended, roles, {}, directory, config,
                                training_context=training_context)
        # Construction must retain the exact transport checked before training.
        from common import subset
        for row in bridge_audit['rows']:
            if self.base.statement(subset(queries[row['query']], row['mask'])) != row['sql']:
                raise ValueError('RDC model changed the audited bridge transport')
        self.metrics = dict(self.base.metrics,
            skew_schema_transport='Lossless unique keydict bridge for estimation only; original r/s/t executor unchanged',
            skew_dictionary_rows=bridge_audit['dictionary_rows'],
            skew_bridge_connected_subplans_verified=bridge_audit['connected_subplans'],
            rdc_empty_feature_pairs=exceptions,
            rdc_configuration='Original RDC selection/training and interpreted inference; separate from relationship ensemble',
            timing_note='Dictionary SQL transport, original parse/RDC inference included online; bridge truth audit excluded')
        save(directory / 'rdc_dictionary_compatibility.json', dict(empty_feature_pairs=exceptions))

    def estimate(self, query):
        return self.base.estimate(query)

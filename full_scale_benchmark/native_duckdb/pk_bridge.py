"""Semantics-preserving IMDb PK bridge for original relationship-only parsers."""
class ImdbPKBridge:
    def __init__(self, base, tables):
        self.base = base
        primary = tables['title']['id']
        if not primary.notna().all() or not primary.is_unique:
            raise ValueError('IMDb bridge requires a unique, non-NULL title.id')
        audit = {}
        for table, frame in tables.items():
            if table == 'title':
                continue
            foreign = frame['movie_id']
            missing = int((foreign.notna() & ~foreign.isin(primary)).sum())
            if missing:
                raise ValueError(('IMDb PK bridge would change cardinality', table, missing))
            audit[table] = dict(missing_foreign_keys=missing, rows=len(frame))
        self.metrics = dict(base.metrics,
            native_subplan_transport='For fact-only joins of at least two tables, add unfiltered unique title as an equivalent PK bridge; original model/parser/inference unchanged',
            native_bridge_integrity=audit)

    def __getattr__(self, name):
        return getattr(self.base, name)

    @staticmethod
    def bridged(query):
        atoms, domains, degrees = query
        if len(atoms) < 2 or any(a[0] == 'title' for a in atoms):
            return query
        if len(domains) != 1 or any(a[1] != ['movie_id'] or a[2] != [0] for a in atoms):
            raise ValueError('IMDb bridge expects the single movie_id equijoin domain')
        return ([*atoms, ('title', ['id'], [0], [])], list(domains), [degrees[0] + 1])

    def estimate(self, query):
        bridged = self.bridged(query)
        if bridged is query:
            return self.base.estimate(query)
        # The original adapters choose full-query SQL by table count. A bridge
        # can have that same count while requiring different SQL and filters.
        old_size = getattr(self.base, 'query_size', None)
        self.base.query_size = None
        try:
            return self.base.estimate(bridged)
        finally:
            self.base.query_size = old_size

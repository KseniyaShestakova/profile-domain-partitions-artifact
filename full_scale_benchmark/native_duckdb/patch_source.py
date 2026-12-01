"""Apply the small research bridge to an unmodified DuckDB v1.4.5 tree."""
import argparse
import difflib
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    a = p.parse_args()
    source = a.source.resolve()
    here = Path(__file__).resolve().parent
    changes = []

    def edit(name, old, new):
        path = source / name
        before = path.read_text()
        if before.count(old) != 1:
            raise ValueError(f'Expected one original anchor in {name}: {old[:80]}')
        after = before.replace(old, new)
        path.write_text(after)
        changes.extend(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                           fromfile='a/' + name, tofile='b/' + name))

    base = 'src/optimizer/join_order/'
    header = 'src/include/duckdb/optimizer/join_order/'
    for name, destination in [('cardest_override.hpp', header), ('cardest_override.cpp', base)]:
        content = (here / name).read_text()
        (source / destination / name).write_text(content)
        changes.extend(difflib.unified_diff([], content.splitlines(True), fromfile='/dev/null',
                                           tofile='b/' + destination + name))
    edit(base + 'CMakeLists.txt', '  query_graph.cpp\n', '  cardest_override.cpp\n  query_graph.cpp\n')
    edit(header + 'cardinality_estimator.hpp', '#pragma once\n',
         '#pragma once\n#include "duckdb/optimizer/join_order/cardest_override.hpp"\n')
    edit(base + 'cardinality_estimator.cpp',
         'double CardinalityEstimator::EstimateCardinalityWithSet(JoinRelationSet &new_set) {\n',
         '''double CardinalityEstimator::EstimateCardinalityWithSet(JoinRelationSet &new_set) {
    std::vector<std::string> names;
    for (idx_t i = 0; i < new_set.count; i++) {
        names.push_back(relation_stats.at(new_set.relations[i]).table_name);
    }
    double injected;
    if (CardestLookup(names, injected)) return injected;
''')
    edit(base + 'cardinality_estimator.cpp',
         'void CardinalityEstimator::AddRelationNamesToTdoms(vector<RelationStats> &stats) {\n',
         'void CardinalityEstimator::AddRelationNamesToTdoms(vector<RelationStats> &stats) {\n\t relation_stats = stats;\n')
    # Apply filtered-singleton estimates after all native filter selectivities,
    # before leaf plans are enumerated. The same value reaches the scan/filter
    # logical nodes and hence downstream physical planning.
    edit(base + 'relation_manager.cpp',
         'void RelationManager::AddRelation(LogicalOperator &op, optional_ptr<LogicalOperator> parent,\n'
         '                                  const RelationStats &stats) {\n',
         '''void RelationManager::AddRelation(LogicalOperator &op, optional_ptr<LogicalOperator> parent,
                                  const RelationStats &original_stats) {
    auto stats = original_stats;
    double injected;
    auto names = CardestTables(op);
    if (CardestLookup(names, injected)) {
        stats.table_name.clear();
        for (auto &name : names) {
            if (!stats.table_name.empty()) stats.table_name += ",";
            stats.table_name += name;
        }
        stats.cardinality = (idx_t)injected;
        auto *leaf = &op;
        while (true) {
            leaf->SetEstimatedCardinality(stats.cardinality);
            if (leaf->children.size() != 1) break;
            leaf = leaf->children[0].get();
        }
    }
''')
    (here / 'duckdb-v1.4.5.patch').write_text(''.join(changes))
    print('Patched', source)


if __name__ == '__main__':
    main()

#pragma once
#include "duckdb/common/common.hpp"
#include <string>
#include <vector>

// Research-only, thread-local bridge. The caller installs one query's complete
// table-subset map and clears it before any unrelated statement. Table names
// must be unique within the query (the JOB-light workload has no self joins).
extern "C" {
DUCKDB_API void duckdb_cardest_clear();
DUCKDB_API int duckdb_cardest_add(const char *tables, double cardinality);
DUCKDB_API const char *duckdb_cardest_trace();
}
namespace duckdb {
class LogicalOperator;
std::vector<std::string> CardestTables(LogicalOperator &op);
bool CardestLookup(const std::vector<std::string> &tables, double &cardinality);
}

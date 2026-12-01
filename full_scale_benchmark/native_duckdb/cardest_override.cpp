#include "duckdb/optimizer/join_order/cardest_override.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/catalog/catalog_entry/table_catalog_entry.hpp"
#include "duckdb/planner/operator/logical_get.hpp"
#include <algorithm>
#include <cmath>
#include <iomanip>
#include <map>
#include <sstream>

namespace {
thread_local std::map<std::string, double> overrides;
thread_local std::string trace;
std::string Key(std::vector<std::string> tables) {
    std::vector<std::string> expanded;
    for (auto &table : tables) {
        std::stringstream input(table);
        std::string name;
        while (std::getline(input, name, ',')) expanded.push_back(name);
    }
    tables = std::move(expanded);
    std::sort(tables.begin(), tables.end());
    std::string key;
    for (auto &table : tables) {
        if (!key.empty()) key += ",";
        key += table;
    }
    return key;
}
}
extern "C" {
void duckdb_cardest_clear() { overrides.clear(); trace.clear(); }
int duckdb_cardest_add(const char *tables, double cardinality) {
    if (!tables || !*tables || !std::isfinite(cardinality) || cardinality < 0) return 1;
    std::vector<std::string> names;
    std::stringstream input(tables);
    std::string name;
    while (std::getline(input, name, ',')) names.push_back(name);
    overrides[Key(names)] = cardinality;
    return 0;
}
const char *duckdb_cardest_trace() { return trace.c_str(); }
}
namespace duckdb {
std::vector<std::string> CardestTables(LogicalOperator &op) {
    std::vector<std::string> tables;
    if (op.type == LogicalOperatorType::LOGICAL_GET) {
        auto table = op.Cast<LogicalGet>().GetTable();
        if (table) tables.push_back(table->name);
    }
    for (auto &child : op.children) {
        auto names = CardestTables(*child);
        tables.insert(tables.end(), names.begin(), names.end());
    }
    return tables;
}
bool CardestLookup(const std::vector<std::string> &tables, double &cardinality) {
    if (overrides.empty()) return false;
    auto key = Key(tables);
    auto entry = overrides.find(key);
    if (entry == overrides.end()) {
        throw InvalidInputException("Missing injected cardinality for table subset: %s", key);
    }
    cardinality = entry->second;
    std::ostringstream event;
    event << key << '\t' << std::setprecision(17) << cardinality << '\n';
    trace += event.str();
    return true;
}
}

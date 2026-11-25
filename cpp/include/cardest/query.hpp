#pragma once
#include "partition.hpp"
#include <string>
#include <variant>

namespace cardest {
using Variable = std::size_t;
enum class Comparison { Equal, NotEqual, Less, LessEqual, Greater, GreaterEqual };
struct Predicate {
    std::string column;
    Comparison comparison;
    std::variant<Key, double> value;
};
// Exact ordering without rounding an int64 value through double.
int compare_key_literal(Key, const std::variant<Key, double> &);
struct KeyBinding {
    std::string column;
    Variable variable;
};
struct TableAtom {
    std::string table;
    std::vector<KeyBinding> keys;
    std::vector<Predicate> predicates;
};
struct PreparedQuery {
    std::vector<std::string> domains; // Variable index -> shared join domain.
    std::vector<TableAtom> atoms;     // Each entry is a separate table alias.
};
}

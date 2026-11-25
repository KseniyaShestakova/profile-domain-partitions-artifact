#pragma once
#include "sample.hpp"
#include "query.hpp"
#include "config.hpp"

namespace cardest {
struct Factor {
    std::vector<Variable> variables; // Sorted, unique; entry keys follow this order.
    std::map<std::vector<Key>, double> entries; // Missing entries mean zero.
};
class FactorBuilder {
public:
    Factor build(const TableAtom&, const PreparedQuery&, const Synopsis&,
                 const InferenceConfig&) const;
};
class FactorEvaluator {
public:
    double evaluate(std::vector<Factor>, const InferenceConfig&) const;
};
}

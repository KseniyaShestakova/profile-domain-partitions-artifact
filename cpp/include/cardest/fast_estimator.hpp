#pragma once
#include "estimator.hpp"
#include <memory>
#include <tuple>
namespace cardest {
// The synopsis must outlive the engine; the engine must outlive its plans.
// Neither may be mutated while evaluating. Encoded block
// columns are shared across plans, not duplicated for each query. Plan creation
// includes schema/predicate resolution; evaluate includes filtering and counts.
class FastEstimator {
  public:
    struct AtomPlan {
        const TableSample *table;
        const ConditionalCounts *conditional = nullptr;
        std::vector<Predicate> summary_predicates;
        std::vector<std::pair<const Column *, Predicate>> predicates;
        std::vector<const std::vector<std::int32_t> *> blocks;
        std::vector<Variable> variables;
        std::vector<std::size_t> dimensions;
    };
    struct Plan {
        PreparedQuery query;
        InferenceConfig config;
        const Synopsis *synopsis;
        bool dense = false;
        std::vector<std::size_t> dimensions;
        std::vector<std::vector<double>> normalizers;
        std::vector<AtomPlan> atoms;
        double evaluate() const;
    };
    explicit FastEstimator(const Synopsis &synopsis) : synopsis_(synopsis) {}
    Plan prepare(const PreparedQuery &, const InferenceConfig & = {});
    std::size_t encoded_bytes() const;

  private:
    const Synopsis &synopsis_;
    std::map<std::tuple<std::string, std::string, std::string>, std::vector<std::int32_t>> encoded_;
};
// Shared predicate semantics with the sparse reference, including exact mixed
// int64/double comparison and SQL NULL rejection.
bool matches_predicate(const Column &, std::size_t, const Predicate &);
void apply_predicate_mask(const Column &, const Predicate &, std::vector<std::uint8_t> &);
} // namespace cardest

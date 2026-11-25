#pragma once
#include "partition.hpp"
#include "sampling_plan.hpp"
#include <string>
#include <memory>
#include <variant>

namespace cardest {
// Integer keys and microsecond timestamps never pass through floating point.
struct Column {
    std::variant<std::vector<Key>, std::vector<double>> values;
    std::vector<bool> valid;
    std::size_t size() const;
    long double number(std::size_t row) const;
    Key key(std::size_t row) const;
};
struct TableSample {
    std::map<std::string, Column> columns;
    std::vector<double> weights; // Inverse row inclusion probabilities.
    std::size_t population = 0;
    void validate() const;
};
struct ConditionalCounts;
struct Synopsis {
    std::map<std::string, PartitionMap> partitions;
    std::map<std::string, TableSample> tables;
    std::map<std::string, std::shared_ptr<const ConditionalCounts>> conditional;
    void validate() const;
};
enum class SamplingStrategy { Uniform, Stratified };
struct SampleConfig {
    SamplingStrategy strategy = SamplingStrategy::Uniform;
    std::size_t budget = 8192;
    std::uint64_t seed = 17;
    Allocation allocation = Allocation::Proportional;
    bool portable_selection = false;
};
class SampleBuilder {
  public:
    // Input must be a complete, unweighted table. Stratification labels are
    // supplied by the caller, so sampling does not depend on a partitioner.
    TableSample build(const TableSample &, const SampleConfig &,
                      const std::vector<Key> &strata = {}) const;
};
} // namespace cardest

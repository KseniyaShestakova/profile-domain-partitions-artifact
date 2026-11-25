#pragma once
#include "query.hpp"
#include "sample.hpp"
#include "spectral_partition.hpp"

namespace cardest {
// Preserve schema role/domain order: it also determines sampling tuple order.
using DomainColumns =
    std::vector<std::pair<std::string, std::vector<std::pair<std::string, std::string>>>>;
using TrainingFilters = std::map<std::string, std::vector<std::vector<Predicate>>>;
enum class PartitionStrategy { Frequency, AdjustedSpectral };
enum class SamplingContext { Uniform, Block, NestedBlock, BlockAttribute, WorkloadBlock };
struct PreprocessingConfig {
    PartitionStrategy partition = PartitionStrategy::AdjustedSpectral;
    // Optional literature-derived strategy; empty preserves the existing API.
    std::string historical_partition;
    SpectralOptions spectral;
    SamplingContext context = SamplingContext::Block;
    std::size_t rows_per_table = 8192;
    // Per-table caps override rows_per_table; small tables are kept in full.
    std::map<std::string, std::size_t> table_rows;
    std::uint64_t seed = 17;
    std::size_t nested_anchor = 8192;
    bool collect_sampling_audit = false;
    std::size_t max_retained_bytes = 0; // zero: no additional byte cap
    // Optional source projection order for exact cross-language profile parity.
    // Absent entries use the table's sorted column names.
    std::map<std::string, std::vector<std::string>> attribute_order;
};
struct PreprocessingResult {
    Synopsis synopsis;
    // Optional experimental evidence; never part of the inference synopsis.
    std::map<std::string, std::vector<std::size_t>> sampled_rows, stratum_counts, stratum_take;
    // Logical retained bytes, including validity masks and the block-column
    // cache used by FastEstimator. Allocator headers/workspaces are additional.
    std::size_t retained_bytes = 0;
};
class Preprocessor {
  public:
    // Source tables must be full, unweighted numeric/encoded tables. Domain
    // roles are ordered; source table names determine sampling stream order.
    // Workload filters must come from the caller's TRAINING split, not queries
    // selected after observing their estimation errors.
    PreprocessingResult build(const std::map<std::string, TableSample> &source,
                              const DomainColumns &, const PreprocessingConfig & = {},
                              const TrainingFilters & = {},
                              // Optional wall-clock stage totals; cleared on entry.
                              std::map<std::string, double> *timings = nullptr) const;
};
} // namespace cardest

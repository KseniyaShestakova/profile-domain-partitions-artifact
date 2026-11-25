#pragma once
#include "preprocessor.hpp"
#include <filesystem>

namespace cardest {
// Exact joint counts of integral attributes conditional on one join-key block.
// NULL attribute values have a reserved code; NULL join keys occupy the final
// slot and are included only for atoms without a join binding.
struct MarginalCounts {
    std::vector<Key> values;
    std::vector<std::uint64_t> counts; // dense: value x (blocks plus NULL)
};
struct ConditionalCounts {
    std::string join_column, domain;
    bool marginal_only = false; // conjunctions across attributes fall back to samples
    std::vector<std::string> attributes;
    std::vector<Key> tuples; // lexicographic, row-major attribute tuples
    std::vector<std::uint32_t> offsets, blocks;
    std::vector<std::uint64_t> counts, totals;
    // Data-only acceleration: non-leading attributes with at most 256 values.
    std::map<std::string, MarginalCounts> marginals;
    std::size_t rows() const {
        return attributes.empty() ? 1 : tuples.size() / attributes.size();
    }
    bool supports(const TableAtom &, const std::vector<std::string> &) const;
    std::vector<double> estimate(const std::vector<Predicate> &, bool joined) const;
    void validate() const;
};
// Retain assignments only for sampled keys; preserve full-domain block sizes.
// Supply every declared role, including roles absent from the evaluated queries.
void compact_sample_mappings(Synopsis &, const DomainColumns &);
// Uses data/schema only, never workload predicates. Unsupported table schemas
// retain their ordinary sample. Removes unused key mappings only after counts
// are built; full distinct-key block sizes are preserved.
void build_conditional_counts(Synopsis &, const std::map<std::string, TableSample> &,
                              const DomainColumns &);
// Greedy data-only allocation: prefer the lowest bytes per represented row.
// Keeps samples/partitions fixed; whole-table candidates that do not fit fall back.
std::size_t conditional_counts_bytes(const Synopsis &);
void fit_conditional_budget(Synopsis &, std::size_t max_bytes);
void save_conditional_counts(const Synopsis &, const std::filesystem::path &);
void load_conditional_counts(Synopsis &, const std::filesystem::path &);
}

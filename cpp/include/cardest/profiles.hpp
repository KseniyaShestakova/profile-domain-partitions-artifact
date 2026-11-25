#pragma once
#include "partition.hpp"
#include <span>

namespace cardest {
// Row-major matrices; rows follow the sorted domain keys. Full source counts,
// not sampled counts, are used when fitting partitions.
struct Matrix {
    std::size_t rows = 0, cols = 0;
    std::vector<double> values;
    double &operator()(std::size_t i, std::size_t j) {
        return values[i * cols + j];
    }
    double operator()(std::size_t i, std::size_t j) const {
        return values[i * cols + j];
    }
};
// Source values are numeric encodings, with NaN representing NULL. Quantiles
// use NumPy's default linear interpolation and left insertion at boundaries.
std::vector<double> quantile_edges(std::span<const double> values);
std::vector<std::uint32_t> context_categories(const Matrix &columns,
                                              std::size_t categorical_limit = 256);
// Replace observed unsigned codes by ascending consecutive labels.
void compress_codes(std::vector<std::uint32_t> &codes);
struct NumericPredicate {
    std::size_t column, comparison;
    double value;
};
std::vector<std::uint32_t>
workload_context(const Matrix &columns,
                 const std::vector<std::vector<NumericPredicate>> &conjunctions);
Matrix key_profiles(std::span<const Key> sorted_keys, std::span<const Key> row_keys,
                    const Matrix &context_columns, std::vector<double> &degrees);

struct Column;
Matrix column_profiles(std::span<const std::uint32_t> key_indices,
                       std::span<const std::size_t> source_rows,
                       std::span<const Column *const> attributes, std::size_t key_count);
} // namespace cardest

#pragma once
#include "partition.hpp"
#include <span>

namespace cardest {
enum class Allocation { Proportional, SquareRoot };
struct SamplingPlan {
    std::vector<std::size_t> order, offsets, counts, take;
    std::size_t coarsening_shift = 0;
};
std::vector<std::size_t> allocate_sample(std::span<const std::size_t> counts, std::size_t budget,
                                         Allocation);
// blocks: row-major tuples, -1 means NULL; context codes must be nonnegative.
SamplingPlan plan_sample(std::span<const std::int32_t> blocks, std::size_t rows,
                         std::size_t columns, std::span<const std::uint32_t> context,
                         std::size_t budget, Allocation = Allocation::SquareRoot);
struct SampleSelection {
    std::vector<std::size_t> rows;
    std::vector<double> weights;
};
// Portable SplitMix64 + rejection-bounded partial shuffle. The Python
// reference implements exactly the same draws, including their order.
SampleSelection draw_sample(const SamplingPlan &, std::uint64_t seed);
// Keep the anchor allocation, then add seats by sqrt(population)/(take+1).
// Every stratum allocation is nondecreasing as the budget grows.
std::vector<std::size_t> allocate_nested(std::span<const std::size_t> counts,
                                         std::size_t budget, std::size_t anchor_budget);
// Reproduce the ordinary anchor draw, then extend each partial shuffle using
// a separate deterministic stream. Weights are population/current allocation.
SampleSelection draw_nested(const SamplingPlan &, std::uint64_t seed,
                            std::size_t anchor_budget);
} // namespace cardest

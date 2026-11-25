#pragma once
#include "profiles.hpp"
#include <string_view>

namespace cardest {
// See full_scale_benchmark/HISTORICAL_PARTITIONS.md for source algorithms and
// explicit relational/profile-space adaptations. These are offline partitioners;
// the point estimator, normalization and local-count provider are unchanged.
bool historical_partition(std::string_view name);
bool historical_needs_profiles(std::string_view name);
PartitionMap fit_historical_partition(std::span<const Key> keys,
                                     std::span<const std::uint64_t> frequencies,
                                     const Matrix &degrees, const Matrix &profiles,
                                     std::string_view name, std::size_t blocks,
                                     std::uint64_t seed = 17);
} // namespace cardest

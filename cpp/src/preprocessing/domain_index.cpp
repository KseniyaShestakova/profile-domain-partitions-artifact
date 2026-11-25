#include "cardest/domain_index.hpp"
#include <algorithm>
#include <limits>
#include <stdexcept>

namespace cardest {
namespace {
constexpr auto missing = std::numeric_limits<std::uint32_t>::max();
constexpr std::uint64_t max_dense_span = 8 * 1024 * 1024;
} // namespace
DomainIndex::DomainIndex(std::span<const Column *const> columns) {
    Key low = std::numeric_limits<Key>::max(), high = std::numeric_limits<Key>::min();
    std::uint64_t occurrences = 0;
    for (auto column : columns)
        for_each_key(*column, [&](auto, Key key) {
            low = std::min(low, key);
            high = std::max(high, key);
            ++occurrences;
        });
    if (!occurrences)
        return;
    minimum_ = low;
    // Unsigned subtraction handles INT64_MIN/MAX without signed overflow.
    const auto distance = std::uint64_t(high) - std::uint64_t(low);
    const bool use_dense = distance < max_dense_span && distance / 4 < occurrences;
    if (use_dense) {
        std::vector<std::uint64_t> counts(distance + 1);
        for (auto column : columns)
            for_each_key(*column,
                         [&](auto, Key key) { ++counts[std::uint64_t(key) - std::uint64_t(low)]; });
        positions_.assign(counts.size(), missing);
        for (std::size_t i = 0; i < counts.size(); ++i)
            if (counts[i]) {
                positions_[i] = static_cast<std::uint32_t>(keys_.size());
                keys_.push_back(low + static_cast<Key>(i));
                frequencies_.push_back(counts[i]);
            }
    } else {
        std::unordered_map<Key, std::uint64_t> counts;
        for (auto column : columns)
            for_each_key(*column, [&](auto, Key key) { ++counts[key]; });
        if (counts.size() >= missing)
            throw std::length_error("Too many distinct domain keys");
        keys_.reserve(counts.size());
        for (const auto &[key, count] : counts)
            keys_.push_back(key);
        std::sort(keys_.begin(), keys_.end());
        frequencies_.reserve(keys_.size());
        sparse_.reserve(keys_.size());
        for (std::size_t i = 0; i < keys_.size(); ++i) {
            frequencies_.push_back(counts.at(keys_[i]));
            sparse_.emplace(keys_[i], static_cast<std::uint32_t>(i));
        }
    }
}
std::uint32_t DomainIndex::at(Key key) const {
    if (positions_.empty())
        return sparse_.at(key);
    auto offset = std::uint64_t(key) - std::uint64_t(minimum_);
    if (offset >= positions_.size() || positions_[offset] == missing)
        throw std::out_of_range("Unknown domain key");
    return positions_[offset];
}
} // namespace cardest

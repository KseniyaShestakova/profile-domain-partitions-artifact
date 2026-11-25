#include "cardest/partition.hpp"
#include <algorithm>
#include <stdexcept>

namespace cardest {
BlockId PartitionMap::at(Key key) const {
    if (keys.empty())
        return assignments.at(key);
    auto it = std::lower_bound(keys.begin(), keys.end(), key);
    if (it == keys.end() || *it != key)
        throw std::out_of_range("Unknown domain key");
    return labels[it - keys.begin()];
}
void PartitionMap::compact() {
    if (!keys.empty()) {
        validate();
        return;
    }
    keys.reserve(assignments.size());
    labels.reserve(assignments.size());
    for (auto [key, block] : assignments) {
        if (block > UINT32_MAX)
            throw std::invalid_argument("Too many blocks");
        keys.push_back(key);
        labels.push_back((std::uint32_t)block);
    }
    assignments.clear();
}
// just check that counts in the partition map are valid
void PartitionMap::validate() const {
    std::vector<std::size_t> counts(block_sizes.size());
    if (keys.size() != labels.size() || (!keys.empty() && !assignments.empty()))
        throw std::invalid_argument("Ambiguous partition storage");
    if (!std::is_sorted(keys.begin(), keys.end()) ||
        std::adjacent_find(keys.begin(), keys.end()) != keys.end())
        throw std::invalid_argument("Domain keys must be sorted and unique");
    for (auto block : labels) {
        if (block >= counts.size())
            throw std::invalid_argument("Invalid compact block ID");
        ++counts[block];
    }
    for (const auto &[key, block] : assignments) {
        (void)key;
        if (block >= counts.size())
            throw std::invalid_argument("Invalid block ID");
        ++counts[block];
    }
    if ((!complete && !std::equal(counts.begin(), counts.end(), block_sizes.begin(),
                                  [](auto a, auto b) { return a <= b; })) ||
        (complete && counts != block_sizes))
        throw std::invalid_argument("Block sizes disagree with assignments");
}

PartitionMap FrequencyPartitioner::build(const DomainStatistics &stats,
                                         const PartitionConfig &config) const {
    std::vector<Key> keys;
    std::vector<std::uint64_t> counts;
    keys.reserve(stats.frequencies.size());
    counts.reserve(stats.frequencies.size());
    for (auto [key, count] : stats.frequencies) {
        keys.push_back(key);
        counts.push_back(count);
    }
    return build(keys, counts, config);
}
PartitionMap FrequencyPartitioner::build(std::span<const Key> keys,
                                         std::span<const std::uint64_t> counts,
                                         const PartitionConfig &config) const {
    if (keys.size() != counts.size())
        throw std::invalid_argument("Frequency length mismatch");
    if (!config.blocks || config.blocks - 1 > UINT32_MAX || config.singleton_blocks > config.blocks)
        throw std::invalid_argument("Invalid partition budget");
    PartitionMap result;
    result.keys.reserve(keys.size());
    result.labels.resize(keys.size());
    // Rank positions in the sorted key array, not separately allocated tree nodes.
    // Stable sorting preserves ascending-key order for equal frequencies.
    std::vector<std::pair<std::size_t, std::uint64_t>> ranked;
    ranked.reserve(keys.size());
    for (std::size_t pos = 0; pos < keys.size(); ++pos) {
        const auto key = keys[pos];
        const auto count = counts[pos];
        if (!count)
            throw std::invalid_argument("Domain frequency must be positive");
        ranked.emplace_back(result.keys.size(), count);
        result.keys.push_back(key);
    }
    std::stable_sort(ranked.begin(), ranked.end(),
                     [](const auto &a, const auto &b) { return a.second > b.second; });
    const auto head = std::min(config.singleton_blocks, ranked.size());
    const auto tail = ranked.size() - head;
    if (tail && head == config.blocks)
        throw std::invalid_argument("No blocks available for tail");
    result.block_sizes.resize(config.blocks);
    for (std::size_t i = 0; i < ranked.size(); ++i) {
        const auto block = i < head ? i : head + (i - head) * (config.blocks - head) / tail;
        result.labels[ranked[i].first] = static_cast<std::uint32_t>(block);
        ++result.block_sizes[block];
    }
    result.validate();
    return result;
}
} // namespace cardest

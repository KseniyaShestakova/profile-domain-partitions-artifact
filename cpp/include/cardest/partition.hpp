#pragma once
#include <cstddef>
#include <cstdint>
#include <map>
#include <span>
#include <vector>

namespace cardest {
using Key = std::int64_t;
using BlockId = std::size_t;
struct DomainStatistics {
    std::map<Key, std::uint64_t> frequencies; // number of occurrences of a key across the columns
                                              // belonging to a shared domain, before filters
};

struct PartitionConfig {
    std::size_t blocks = 256;
    std::size_t singleton_blocks = 64;
};

struct PartitionMap {
    std::map<Key, BlockId> assignments;
    std::vector<std::size_t> block_sizes;
    // Production representation: 8-byte keys + 4-byte labels, in key order.
    // assignments is retained for backward-compatible construction only.
    std::vector<Key> keys;
    std::vector<std::uint32_t> labels;
    BlockId at(Key) const;
    std::size_t size() const {
        return keys.empty() ? assignments.size() : keys.size();
    }
    // Deployment may retain only keys needed by fallback samples. Sizes still
    // count the complete domain, not these retained assignments.
    bool complete = true;
    void compact();
    void validate() const;
};

class Partitioner {
  public:
    virtual ~Partitioner() = default;
    virtual PartitionMap build(const DomainStatistics &, const PartitionConfig &) const = 0;
};

// Highest-frequency keys get singleton blocks; the remaining keys are divided
// into equally sized groups in descending frequency order (key breaks ties).
class FrequencyPartitioner final : public Partitioner {
  public:
    PartitionMap build(const DomainStatistics &, const PartitionConfig &) const override;
    PartitionMap build(std::span<const Key> sorted_keys, std::span<const std::uint64_t> frequencies,
                       const PartitionConfig &) const;
};
} // namespace cardest

#pragma once
#include <cstddef>
namespace cardest {
enum class KeyResolution { ExactValue, PartitionBlock };
struct InferenceConfig {
    KeyResolution key_resolution = KeyResolution::PartitionBlock;
    // Limit stored entries in any single intermediate factor. This is NOT a
    // byte/RSS limit: map-node and temporary-index overhead is additional.
    std::size_t max_factor_entries = 1000000;
};
}

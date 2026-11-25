#pragma once
#include "sample.hpp"
#include <span>
#include <unordered_map>

namespace cardest {
// Transient preprocessing index. Dense storage is bounded; sparse int64 domains
// use hashing. Neither representation is retained in the deployed synopsis.
class DomainIndex {
  public:
    explicit DomainIndex(std::span<const Column *const> columns);
    const std::vector<Key> &keys() const {
        return keys_;
    }
    const std::vector<std::uint64_t> &frequencies() const {
        return frequencies_;
    }
    std::uint32_t at(Key key) const;
    bool dense() const {
        return !positions_.empty();
    }

  private:
    Key minimum_ = 0;
    std::vector<Key> keys_;
    std::vector<std::uint64_t> frequencies_;
    std::vector<std::uint32_t> positions_;
    std::unordered_map<Key, std::uint32_t> sparse_;
};
// Dispatch integer storage once per column. Floating key columns retain the
// existing checked integral conversion, including range and NULL handling.
template <class F> void for_each_key(const Column &column, F visit) {
    if (const auto *values = std::get_if<std::vector<Key>>(&column.values)) {
        for (std::size_t i = 0; i < values->size(); ++i)
            if (column.valid[i])
                visit(i, (*values)[i]);
    } else {
        for (std::size_t i = 0; i < column.size(); ++i)
            if (column.valid[i])
                visit(i, column.key(i));
    }
}
} // namespace cardest

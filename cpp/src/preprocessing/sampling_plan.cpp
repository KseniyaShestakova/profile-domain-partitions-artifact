#include "cardest/sampling_plan.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <queue>
#include <stdexcept>
#include <unordered_map>

namespace cardest {
namespace {
class Random {
    std::uint64_t state;

  public:
    explicit Random(std::uint64_t seed) : state(seed) {}
    std::uint64_t next() {
        auto z = (state += 0x9e3779b97f4a7c15ULL);
        z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
        z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
        return z ^ (z >> 31);
    }
    std::size_t below(std::size_t n) {
        const auto threshold = -std::uint64_t(n) % n;
        for (;;) {
            auto r = next();
            if (r >= threshold)
                return r % n;
        }
    }
};
} // namespace

std::vector<std::size_t> allocate_sample(std::span<const std::size_t> counts, std::size_t budget,
                                         Allocation policy) {
    const auto total = std::accumulate(counts.begin(), counts.end(), std::size_t{});
    if (budget < counts.size() || budget > total)
        throw std::invalid_argument("Invalid sample budget");
    for (auto n : counts)
        if (!n)
            throw std::invalid_argument("Empty stratum");
    std::vector<std::size_t> take(counts.size(), 1);
    if (total == counts.size())
        return take;
    if (policy == Allocation::Proportional) {
        std::vector<double> fractions(counts.size());
        std::vector<std::size_t> order(counts.size());
        std::iota(order.begin(), order.end(), 0);
        for (std::size_t g = 0; g < counts.size(); ++g) {
            double a =
                double(budget - counts.size()) * (counts[g] - 1) / double(total - counts.size());
            take[g] += (std::size_t)a;
            fractions[g] = a - std::floor(a);
        }
        std::stable_sort(order.begin(), order.end(),
                         [&](auto a, auto b) { return fractions[a] > fractions[b]; });
        auto left = budget - std::accumulate(take.begin(), take.end(), std::size_t{});
        for (std::size_t i = 0; i < left; ++i)
            ++take[order[i]];
        return take;
    }
    auto used = counts.size();
    while (used < budget) {
        double sum = 0;
        for (std::size_t g = 0; g < counts.size(); ++g)
            if (take[g] < counts[g])
                sum += std::sqrt(double(counts[g]));
        auto left = budget - used, added = std::size_t{};
        std::vector<double> ideal(counts.size(), -1);
        for (std::size_t g = 0; g < counts.size(); ++g)
            if (take[g] < counts[g]) {
                ideal[g] = left * std::sqrt(double(counts[g])) / sum;
                auto a = std::min(counts[g] - take[g], (std::size_t)ideal[g]);
                take[g] += a;
                added += a;
            }
        if (!added) {
            std::vector<std::size_t> order(counts.size());
            std::iota(order.begin(), order.end(), 0);
            std::stable_sort(order.begin(), order.end(),
                             [&](auto a, auto b) { return ideal[a] > ideal[b]; });
            for (std::size_t i = 0; i < left; ++i)
                ++take[order[i]];
            added = left;
        }
        used += added;
    }
    return take;
}
SamplingPlan plan_sample(std::span<const std::int32_t> blocks, std::size_t rows,
                         std::size_t columns, std::span<const std::uint32_t> context,
                         std::size_t budget, Allocation policy) {
    if (blocks.size() != rows * columns || context.size() != rows || !budget || budget > rows)
        throw std::invalid_argument("Invalid sampling inputs");
    SamplingPlan plan;
    std::vector<std::uint64_t> codes(rows);
    const auto limit = std::max<std::size_t>(1, budget / 2);
    std::vector<std::uint64_t> unique;
    for (std::size_t shift = 0;; ++shift) {
        for (std::size_t i = 0; i < rows; ++i)
            codes[i] = shift > 8 ? context[i] % limit : context[i];
        if (shift <= 8)
            for (std::size_t j = 0; j < columns; ++j) {
                std::uint64_t radix = 1;
                for (std::size_t i = 0; i < rows; ++i) {
                    auto b = blocks[i * columns + j];
                    if (b < -1)
                        throw std::invalid_argument("Invalid block label");
                    radix = std::max(radix, ((std::uint64_t(std::int64_t(b) + 1) >> shift) + 1));
                }
                for (std::size_t i = 0; i < rows; ++i) {
                    if (codes[i] > (std::numeric_limits<std::uint64_t>::max() - radix) / radix)
                        throw std::overflow_error("Stratum code overflow");
                    codes[i] = codes[i] * radix +
                               (std::uint64_t(std::int64_t(blocks[i * columns + j]) + 1) >> shift);
                }
            }
        std::unordered_map<std::uint64_t, std::size_t> counts;
        for (auto c : codes) {
            ++counts[c];
            // Once the stratum cap is exceeded this resolution cannot be used;
            // avoid counting millions of remaining rows just to discard it.
            if (counts.size() > limit)
                break;
        }
        if (counts.size() > limit)
            continue;
        unique.clear();
        for (auto [c, n] : counts) {
            (void)n;
            unique.push_back(c);
        }
        std::sort(unique.begin(), unique.end());
        std::unordered_map<std::uint64_t, std::size_t> labels;
        plan.counts.clear();
        for (auto c : unique) {
            labels[c] = plan.counts.size();
            plan.counts.push_back(counts[c]);
        }
        plan.offsets = {0};
        for (auto n : plan.counts)
            plan.offsets.push_back(plan.offsets.back() + n);
        auto next = plan.offsets;
        plan.order.resize(rows);
        for (std::size_t i = 0; i < rows; ++i)
            plan.order[next[labels.at(codes[i])]++] = i;
        plan.coarsening_shift = shift;
        break;
    }
    plan.take = allocate_sample(plan.counts, budget, policy);
    return plan;
}
std::vector<std::size_t> allocate_nested(std::span<const std::size_t> counts,
                                         std::size_t budget, std::size_t anchor_budget) {
    const auto total = std::accumulate(counts.begin(), counts.end(), std::size_t{});
    if (budget < anchor_budget || budget > total)
        throw std::invalid_argument("Nested budget must be between anchor and population");
    auto take = allocate_sample(counts, anchor_budget, Allocation::SquareRoot);
    // Negative index gives a stable, smaller-index-first tie break.
    using Seat = std::pair<double, std::int64_t>;
    std::priority_queue<Seat> candidates;
    auto offer = [&](std::size_t g) {
        if (take[g] < counts[g])
            candidates.emplace(std::sqrt(double(counts[g])) / (take[g] + 1),
                               -static_cast<std::int64_t>(g));
    };
    for (std::size_t g = 0; g < counts.size(); ++g) offer(g);
    for (auto used = anchor_budget; used < budget; ++used) {
        auto g = static_cast<std::size_t>(-candidates.top().second);
        candidates.pop();
        ++take[g];
        offer(g);
    }
    return take;
}
namespace {
SampleSelection draw_impl(const SamplingPlan &plan, std::uint64_t seed,
                          std::size_t anchor_budget) {
    if (plan.counts.size() != plan.take.size() || plan.offsets.size() != plan.counts.size() + 1 ||
        plan.offsets.front() != 0 || plan.offsets.back() != plan.order.size())
        throw std::invalid_argument("Malformed sampling plan");
    for (std::size_t g = 0; g < plan.counts.size(); ++g)
        if (plan.offsets[g + 1] < plan.offsets[g] ||
            plan.offsets[g + 1] - plan.offsets[g] != plan.counts[g])
            throw std::invalid_argument("Invalid stratum offsets");
    SampleSelection out;
    const auto base = anchor_budget ? allocate_sample(plan.counts, anchor_budget,
                                                      Allocation::SquareRoot) : plan.take;
    Random random(seed);
    for (std::size_t g = 0; g < plan.counts.size(); ++g) {
        auto n = plan.counts[g], k = plan.take[g];
        if (!n && !k)
            continue;
        if (!k || k > n)
            throw std::invalid_argument("Invalid allocation");
        if (k < base[g]) throw std::invalid_argument("Allocation below nested anchor");
        Random extension(seed ^ (0xd1b54a32d192ed03ULL * (g + 1)));
        std::unordered_map<std::size_t, std::size_t> swaps;
        for (std::size_t j = 0; j < k; ++j) {
            std::size_t chosen = j;
            if (base[g] < n) {
                auto &stream = j < base[g] ? random : extension;
                auto at = j + stream.below(n - j);
                chosen = swaps.contains(at) ? swaps[at] : at;
                swaps[at] = swaps.contains(j) ? swaps[j] : j;
            }
            out.rows.push_back(plan.order.at(plan.offsets.at(g) + chosen));
            out.weights.push_back(double(n) / k);
        }
    }
    return out;
}
} // namespace
SampleSelection draw_sample(const SamplingPlan &plan, std::uint64_t seed) {
    return draw_impl(plan, seed, 0);
}
SampleSelection draw_nested(const SamplingPlan &plan, std::uint64_t seed,
                            std::size_t anchor_budget) {
    if (!anchor_budget) throw std::invalid_argument("Nested anchor must be positive");
    return draw_impl(plan, seed, anchor_budget);
}
} // namespace cardest

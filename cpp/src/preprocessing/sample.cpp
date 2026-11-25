#include "cardest/sample.hpp"
#include "cardest/conditional_counts.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <random>
#include <stdexcept>

namespace cardest {
std::size_t Column::size() const {
    return std::visit([](const auto &v) { return v.size(); }, values);
}
long double Column::number(std::size_t row) const {
    return std::visit([&](const auto &v) { return static_cast<long double>(v.at(row)); }, values);
}
Key Column::key(std::size_t row) const {
    if (!valid.at(row))
        throw std::invalid_argument("NULL cannot be a join key");
    if (const auto *v = std::get_if<std::vector<Key>>(&values))
        return v->at(row);
    const long double n = number(row);
    if (!std::isfinite(n) || std::trunc(n) != n || n < -9223372036854775808.0L ||
        n >= 9223372036854775808.0L)
        throw std::invalid_argument("Join keys must be integral; encode strings explicitly");
    return static_cast<Key>(n);
}
void TableSample::validate() const {
    if (population < weights.size())
        throw std::invalid_argument("Sample exceeds population");
    for (double w : weights)
        if (!std::isfinite(w) || w <= 0)
            throw std::invalid_argument("Invalid sampling weight");
    for (const auto &[name, col] : columns) {
        (void)name;
        if (col.size() != weights.size() || col.valid.size() != weights.size())
            throw std::invalid_argument("Column length mismatch");
        // Every int64 value is finite. Dispatch once, and scan only floating
        // columns instead of visiting the variant and widening every value.
        if (const auto *values = std::get_if<std::vector<double>>(&col.values))
            for (std::size_t i = 0; i < values->size(); ++i)
                if (col.valid[i] && !std::isfinite((*values)[i]))
                    throw std::invalid_argument("Nonfinite valid value");
    }
}
void Synopsis::validate() const {
    for (const auto &[name, p] : conditional) {
        if (!p || !tables.contains(name) || !partitions.contains(p->domain) ||
            p->totals.size()!=partitions.at(p->domain).block_sizes.size()+1)
            throw std::invalid_argument("Invalid conditional summary binding");
        p->validate();
    }
    for (const auto &[name, p] : partitions) {
        (void)name;
        p.validate();
    }
    for (const auto &[name, t] : tables) {
        (void)name;
        t.validate();
    }
}
TableSample SampleBuilder::build(const TableSample &input, const SampleConfig &config,
                                 const std::vector<Key> &strata) const {
    input.validate();
    const auto n = input.weights.size();
    if (input.population != n ||
        std::any_of(input.weights.begin(), input.weights.end(), [](double w) { return w != 1; }))
        throw std::invalid_argument("SampleBuilder requires an unweighted full table");
    if (n && !config.budget)
        throw std::invalid_argument("Nonempty input requires a positive budget");
    std::map<Key, std::vector<std::size_t>> groups;
    if (config.strategy == SamplingStrategy::Stratified && strata.size() != n)
        throw std::invalid_argument("One stratum label required per row");
    for (std::size_t i = 0; i < n; ++i)
        groups[config.strategy == SamplingStrategy::Uniform ? 0 : strata[i]].push_back(i);
    const auto budget = std::min(n, config.budget);
    if (budget < groups.size())
        throw std::invalid_argument("Budget cannot cover every stratum");
    if (config.portable_selection || config.allocation == Allocation::SquareRoot) {
        SamplingPlan plan;
        plan.offsets = {0};
        for (const auto &[label, ids] : groups) {
            (void)label;
            plan.counts.push_back(ids.size());
            plan.order.insert(plan.order.end(), ids.begin(), ids.end());
            plan.offsets.push_back(plan.order.size());
        }
        plan.take = allocate_sample(plan.counts, budget, config.allocation);
        const auto selected = draw_sample(plan, config.seed);
        TableSample result;
        result.population = n;
        result.weights = selected.weights;
        for (const auto &[name, col] : input.columns) {
            Column target;
            std::visit(
                [&](const auto &v) {
                    using Values = std::decay_t<decltype(v)>;
                    Values values;
                    values.reserve(selected.rows.size());
                    for (auto row : selected.rows)
                        values.push_back(v[row]);
                    target.values = std::move(values);
                },
                col.values);
            for (auto row : selected.rows)
                target.valid.push_back(col.valid[row]);
            result.columns.emplace(name, std::move(target));
        }
        result.validate();
        return result;
    }
    // Reserve one per stratum, then proportionally allocate remaining capacity.
    // Largest remainders enforce the global budget exactly.
    std::map<Key, std::size_t> allocation;
    std::vector<std::pair<double, Key>> remainder;
    std::size_t used = 0;
    for (const auto &[label, ids] : groups) {
        const double extra = n == groups.size()
                                 ? 0
                                 : double(budget - groups.size()) * double(ids.size() - 1) /
                                       double(n - groups.size());
        allocation[label] = 1 + static_cast<std::size_t>(std::floor(extra));
        used += allocation[label];
        remainder.emplace_back(extra - std::floor(extra), label);
    }
    std::sort(remainder.begin(), remainder.end(), [](auto a, auto b) {
        return a.first != b.first ? a.first > b.first : a.second < b.second;
    });
    for (std::size_t i = 0; used < budget; ++i, ++used)
        ++allocation.at(remainder.at(i).second);
    std::mt19937_64 rng(config.seed);
    std::vector<std::size_t> selected;
    TableSample result;
    result.population = n;
    for (auto &[label, ids] : groups) {
        std::shuffle(ids.begin(), ids.end(), rng);
        const auto take = allocation.at(label);
        for (std::size_t j = 0; j < take; ++j) {
            selected.push_back(ids[j]);
            result.weights.push_back(double(ids.size()) / double(take));
        }
    }
    for (const auto &[name, col] : input.columns) {
        Column target;
        std::visit(
            [&](const auto &values) {
                using Values = std::decay_t<decltype(values)>;
                Values output;
                for (auto row : selected)
                    output.push_back(values[row]);
                target.values = std::move(output);
            },
            col.values);
        for (auto row : selected)
            target.valid.push_back(col.valid[row]);
        result.columns.emplace(name, std::move(target));
    }
    result.validate();
    return result;
}
} // namespace cardest

#include "cardest/fast_estimator.hpp"
#include "cardest/conditional_counts.hpp"
#include <algorithm>
#include <cmath>
#include <numeric>
#include <set>
#include <stdexcept>
#include <unordered_map>

namespace cardest {
FastEstimator::Plan FastEstimator::prepare(const PreparedQuery &query,
                                           const InferenceConfig &config) {
    Plan plan;
    plan.query = query;
    plan.config = config;
    plan.synopsis = &synopsis_;
    if (!config.max_factor_entries)
        throw std::invalid_argument("Factor limit must be positive");
    // The two-dimensional dense kernel covers the relational benchmark paths.
    // Larger/cyclic scopes retain the general sparse evaluator's semantics.
    if (config.key_resolution != KeyResolution::PartitionBlock || query.domains.size() > 2)
        return plan;
    std::size_t cells = 1;
    for (auto &domain : query.domains) {
        auto n = synopsis_.partitions.at(domain).block_sizes.size();
        if (n && cells > config.max_factor_entries / n)
            return plan;
        cells *= n;
        plan.dimensions.push_back(n);
    }
    std::vector<std::size_t> degree(query.domains.size());
    std::set<std::string> seen;
    for (auto &atom : query.atoms) {
        const auto &table = synopsis_.tables.at(atom.table);
        if (!seen.insert(atom.table).second && table.weights.size() != table.population)
            throw std::invalid_argument("Sampled self-joins require inclusion probabilities");
        AtomPlan a;
        a.table = &table;
        const auto summary = synopsis_.conditional.find(atom.table);
        if (summary != synopsis_.conditional.end() &&
            summary->second->supports(atom, query.domains)) {
            a.conditional = summary->second.get();
            a.summary_predicates = atom.predicates;
        }
        for (auto &p : atom.predicates) {
            if (const auto *v = std::get_if<double>(&p.value); v && !std::isfinite(*v))
                throw std::invalid_argument("Nonfinite predicate");
            a.predicates.emplace_back(&table.columns.at(p.column), p);
        }
        auto bindings = atom.keys;
        std::sort(bindings.begin(), bindings.end(),
                  [](auto &a, auto &b) { return a.variable < b.variable; });
        for (auto &b : bindings) {
            if (b.variable >= degree.size() ||
                (!a.variables.empty() && a.variables.back() == b.variable))
                throw std::invalid_argument("Invalid binding");
            ++degree[b.variable];
            a.variables.push_back(b.variable);
            a.dimensions.push_back(plan.dimensions[b.variable]);
            const auto &domain = query.domains[b.variable];
            if (a.conditional) continue;
            auto identity = std::make_tuple(atom.table, b.column, domain);
            auto it = encoded_.find(identity);
            if (it == encoded_.end()) {
                const auto &mapping = synopsis_.partitions.at(domain);
                const auto &column = table.columns.at(b.column);
                std::vector<std::int32_t> ids(column.size(), -1);
                for (std::size_t row = 0; row < ids.size(); ++row)
                    if (column.valid[row])
                        ids[row] = (std::int32_t)mapping.at(column.key(row));
                it = encoded_.emplace(std::move(identity), std::move(ids)).first;
            }
            a.blocks.push_back(&it->second);
        }
        plan.atoms.push_back(std::move(a));
    }
    for (std::size_t v = 0; v < degree.size(); ++v) {
        if (!degree[v])
            throw std::invalid_argument("Unused variable");
        const auto &sizes = synopsis_.partitions.at(query.domains[v]).block_sizes;
        std::vector<double> values(sizes.size());
        for (std::size_t b = 0; b < sizes.size(); ++b)
            values[b] = sizes[b] ? std::pow(double(sizes[b]), 1. - double(degree[v])) : 0;
        plan.normalizers.push_back(std::move(values));
    }
    plan.dense = true;
    return plan;
}
std::size_t FastEstimator::encoded_bytes() const {
    std::size_t n = 0;
    for (auto &[key, ids] : encoded_) {
        (void)key;
        n += ids.size() * sizeof(ids[0]);
    }
    return n;
}
double FastEstimator::Plan::evaluate() const {
    if (!dense)
        return Estimator{}.estimate(query, *synopsis, config);
    auto n0 = dimensions.empty() ? 1 : dimensions[0],
         n1 = dimensions.size() < 2 ? 1 : dimensions[1];
    std::vector<double> joint(n0 * n1, 1.);
    for (const auto &atom : atoms) {
        std::size_t cells = 1;
        for (auto n : atom.dimensions)
            cells *= n;
        std::vector<double> counts(cells);
        if (atom.conditional) {
            counts = atom.conditional->estimate(atom.summary_predicates, !atom.variables.empty());
        } else {
            const auto &weights = atom.table->weights;
            std::vector<std::uint8_t> keep(weights.size(), 1);
            for (auto &[col, predicate] : atom.predicates)
                apply_predicate_mask(*col, predicate, keep);
            if (atom.blocks.empty()) {
                for (std::size_t row = 0; row < weights.size(); ++row)
                    if (keep[row])
                        counts[0] += weights[row];
            } else if (atom.blocks.size() == 1) {
                const auto &b = *atom.blocks[0];
                for (std::size_t row = 0; row < weights.size(); ++row)
                    if (keep[row] && b[row] >= 0)
                        counts[b[row]] += weights[row];
            } else {
                const auto &a = *atom.blocks[0];
                const auto &b = *atom.blocks[1];
                auto width = atom.dimensions[1];
                for (std::size_t row = 0; row < weights.size(); ++row)
                    if (keep[row] && a[row] >= 0 && b[row] >= 0)
                        counts[a[row] * width + b[row]] += weights[row];
            }
        }
        if (atom.variables.empty()) {
            for (auto &x : joint)
                x *= counts[0];
        } else if (atom.variables.size() == 2) {
            for (std::size_t i = 0; i < joint.size(); ++i)
                joint[i] *= counts[i];
        } else if (atom.variables[0] == 0) {
            for (std::size_t i = 0; i < n0; ++i)
                for (std::size_t j = 0; j < n1; ++j)
                    joint[i * n1 + j] *= counts[i];
        } else {
            for (std::size_t i = 0; i < n0; ++i)
                for (std::size_t j = 0; j < n1; ++j)
                    joint[i * n1 + j] *= counts[j];
        }
    }
    double result = 0;
    for (std::size_t i = 0; i < n0; ++i)
        for (std::size_t j = 0; j < n1; ++j) {
            double v = joint[i * n1 + j];
            if (!normalizers.empty())
                v *= normalizers[0][i];
            if (normalizers.size() > 1)
                v *= normalizers[1][j];
            result += v;
        }
    if (!std::isfinite(result))
        throw std::overflow_error("Nonfinite estimate");
    return result;
}
} // namespace cardest

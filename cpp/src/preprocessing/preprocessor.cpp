#include "cardest/preprocessor.hpp"
#include "cardest/domain_index.hpp"
#include "cardest/fast_estimator.hpp"
#include "cardest/historical_partition.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <numeric>
#include <set>
#include <stdexcept>

namespace cardest {
namespace {
using Clock = std::chrono::steady_clock;
void record(std::map<std::string, double> *timings, const char *stage, Clock::time_point &start) {
    const auto now = Clock::now();
    if (timings)
        (*timings)[stage] += std::chrono::duration<double>(now - start).count();
    start = now;
}

Matrix context_matrix(const TableSample &table, const std::vector<std::string> &names,
                      const std::vector<std::size_t> &rows) {
    Matrix result{rows.size(), names.size(), std::vector<double>(rows.size() * names.size())};
    for (std::size_t j = 0; j < names.size(); ++j) {
        const auto &c = table.columns.at(names[j]);
        for (std::size_t i = 0; i < rows.size(); ++i)
            result(i, j) = c.valid[rows[i]] ? double(c.number(rows[i])) : NAN;
    }
    return result;
}
PartitionMap fit_domain(const std::map<std::string, TableSample> &source,
                        const std::vector<std::pair<std::string, std::string>> &roles,
                        const PreprocessingConfig &config, const DomainIndex &index,
                        std::map<std::string, double> *timings) {
    auto tick = Clock::now();
    const auto &keys = index.keys();
    if (keys.empty())
        return {};
    auto k = std::min(config.spectral.blocks, keys.size());
    if (!k)
        throw std::invalid_argument("Positive block budget required");
    if (config.partition == PartitionStrategy::Frequency) {
        auto map = FrequencyPartitioner{}.build(keys, index.frequencies(), {k, k / 4});
        record(timings, "partition_fit", tick);
        return map;
    }
    const auto &historical = config.historical_partition;
    if (!historical.empty() && !historical_partition(historical))
        throw std::invalid_argument("Unknown historical partition: " + historical);
    if (historical == "serial_voptimal" || historical == "end_biased" ||
        historical == "compressed" || historical == "maxdiff") {
        auto map = fit_historical_partition(keys, index.frequencies(), {}, {}, historical, k, config.seed);
        record(timings, "partition_fit", tick);
        return map;
    }
    Matrix degrees{keys.size(), roles.size(), std::vector<double>(keys.size() * roles.size())};
    std::vector<Matrix> profiles;
    std::size_t width = 0;
    for (std::size_t j = 0; j < roles.size(); ++j) {
        const auto &[name, key] = roles[j];
        const auto &table = source.at(name);
        const auto &col = table.columns.at(key);
        std::vector<std::size_t> valid;
        std::vector<std::uint32_t> indices;
        valid.reserve(col.size());
        indices.reserve(col.size());
        for_each_key(col, [&](std::size_t row, Key value) {
            auto id = index.at(value);
            valid.push_back(row);
            indices.push_back(id);
            ++degrees(id, j);
        });
        if (!historical.empty() && !historical_needs_profiles(historical))
            continue;
        std::vector<std::string> attributes;
        for (const auto &[name, c] : table.columns) {
            (void)c;
            if (name != key)
                attributes.push_back(name);
        }
        if (auto it = config.attribute_order.find(name); it != config.attribute_order.end()) {
            attributes.clear();
            for (const auto &c : it->second)
                if (c != key) {
                    table.columns.at(c);
                    attributes.push_back(c);
                }
        }
        std::vector<const Column *> columns;
        for (const auto &name : attributes)
            columns.push_back(&table.columns.at(name));
        auto p = column_profiles(indices, valid, columns, keys.size());
        width += p.cols;
        profiles.push_back(std::move(p));
    }
    Matrix contexts{keys.size(), width, std::vector<double>(keys.size() * width)};
    std::size_t offset = 0;
    for (auto &p : profiles) {
        for (std::size_t i = 0; i < keys.size(); ++i)
            std::copy_n(p.values.data() + i * p.cols, p.cols,
                        contexts.values.data() + i * width + offset);
        offset += p.cols;
        p.values.clear();
        p.values.shrink_to_fit();
    }
    if (!width)
        contexts = degrees;
    record(timings, "profiles", tick);
    if (!historical.empty()) {
        auto map = fit_historical_partition(keys, index.frequencies(), degrees, contexts, historical, k, config.seed);
        record(timings, "partition_fit", tick);
        return map;
    }
    auto options = config.spectral;
    options.blocks = k;
    auto fitted = SpectralPartitioner{}.fit(degrees, contexts, options);
    PartitionMap map;
    map.keys = keys;
    map.labels = std::move(fitted.labels);
    map.block_sizes.resize(k);
    for (auto label : map.labels)
        ++map.block_sizes[label];
    map.validate();
    record(timings, "partition_fit", tick);
    return map;
}
std::vector<std::uint32_t> training_context(const TableSample &table,
                                            const std::vector<std::vector<Predicate>> &filters) {
    if (filters.size() > 24)
        throw std::invalid_argument("At most 24 training conjunctions per table");
    std::vector<std::uint32_t> signatures(table.weights.size());
    for (std::size_t j = 0; j < filters.size(); ++j) {
        std::vector<std::uint8_t> mask(signatures.size(), 1);
        for (const auto &predicate : filters[j])
            apply_predicate_mask(table.columns.at(predicate.column), predicate, mask);
        for (std::size_t i = 0; i < mask.size(); ++i)
            if (mask[i])
                signatures[i] |= std::uint32_t(1) << j;
    }
    compress_codes(signatures);
    return signatures;
}
TableSample gather(const TableSample &source, const SampleSelection &selection) {
    TableSample result;
    result.population = source.population;
    result.weights = selection.weights;
    for (const auto &[name, col] : source.columns) {
        Column out;
        std::visit(
            [&](const auto &values) {
                using Values = std::decay_t<decltype(values)>;
                Values selected;
                selected.reserve(selection.rows.size());
                for (auto row : selection.rows)
                    selected.push_back(values[row]);
                out.values = std::move(selected);
            },
            col.values);
        out.valid.reserve(selection.rows.size());
        for (auto row : selection.rows)
            out.valid.push_back(col.valid[row]);
        result.columns.emplace(name, std::move(out));
    }
    return result;
}
} // namespace
PreprocessingResult Preprocessor::build(const std::map<std::string, TableSample> &source,
                                        const DomainColumns &domains,
                                        const PreprocessingConfig &config,
                                        const TrainingFilters &training,
                                        std::map<std::string, double> *timings) const {
    if (timings)
        timings->clear();
    auto tick = Clock::now();
    if (!config.rows_per_table || !config.spectral.blocks)
        throw std::invalid_argument("Positive synopsis budgets required");
    for (const auto &[name, budget] : config.table_rows)
        if (!source.contains(name) || !budget)
            throw std::invalid_argument("Invalid per-table sample budget");
    for (auto &[name, table] : source) {
        (void)name;
        table.validate();
        if (table.population != table.weights.size() ||
            std::any_of(table.weights.begin(), table.weights.end(),
                        [](double w) { return w != 1; }))
            throw std::invalid_argument("Preprocessing requires full unweighted tables");
    }
    record(timings, "validation", tick);
    PreprocessingResult result;
    std::map<std::string, DomainIndex> indices;
    for (const auto &[domain, roles] : domains) {
        tick = Clock::now();
        std::vector<const Column *> columns;
        for (const auto &[table, column] : roles)
            columns.push_back(&source.at(table).columns.at(column));
        auto [it, inserted] = indices.try_emplace(domain, columns);
        if (!inserted)
            throw std::invalid_argument("Repeated domain definition");
        record(timings, "domain_statistics", tick);
        result.synopsis.partitions[domain] = fit_domain(source, roles, config, it->second, timings);
    }
    std::size_t table_index = 0;
    for (const auto &[name, table] : source) {
        const auto cap = config.table_rows.contains(name) ? config.table_rows.at(name)
                                                          : config.rows_per_table;
        auto n = table.weights.size(), budget = std::min(n, cap);
        std::vector<std::pair<std::string, std::string>> bindings;
        std::set<std::string> join_columns;
        for (const auto &[domain, roles] : domains)
            for (const auto &[t, c] : roles)
                if (t == name) {
                    bindings.emplace_back(domain, c);
                    join_columns.insert(c);
                }
        tick = Clock::now();
        SamplingPlan plan;
        const bool nested = config.context == SamplingContext::NestedBlock;
        const auto anchor = std::min(n, config.nested_anchor);
        if (nested && (!config.nested_anchor || budget < anchor))
            throw std::invalid_argument("Nested sample budget below fixed anchor");
        if (!n || (budget == n && (!nested || anchor == n)) || config.context == SamplingContext::Uniform) {
            plan.counts = {n};
            plan.take = {budget};
            plan.offsets = {0, n};
            plan.order.resize(n);
            std::iota(plan.order.begin(), plan.order.end(), 0);
        } else {
            std::vector<std::int32_t> blocks(n * bindings.size(), -1);
            for (std::size_t j = 0; j < bindings.size(); ++j) {
                const auto &[domain, key] = bindings[j];
                const auto &col = table.columns.at(key);
                const auto &map = result.synopsis.partitions.at(domain);
                const auto &index = indices.at(domain);
                for_each_key(col, [&](std::size_t i, Key key) {
                    blocks[i * bindings.size() + j] =
                        static_cast<std::int32_t>(map.labels[index.at(key)]);
                });
            }
            record(timings, "block_encoding", tick);
            std::vector<std::uint32_t> context(n);
            if (config.context == SamplingContext::BlockAttribute) {
                std::vector<std::string> names;
                for (auto &[c, col] : table.columns) {
                    (void)col;
                    if (!join_columns.contains(c))
                        names.push_back(c);
                }
                std::vector<std::size_t> rows(n);
                std::iota(rows.begin(), rows.end(), 0);
                context = context_categories(context_matrix(table, names, rows));
            } else if (config.context == SamplingContext::WorkloadBlock) {
                auto it = training.find(name);
                if (it != training.end())
                    context = training_context(table, it->second);
            }
            record(timings, "sampling_context", tick);
            plan = plan_sample(blocks, n, bindings.size(), context, nested ? anchor : budget);
        }
        record(timings, "sampling_plan", tick);
        if (nested && n) plan.take = allocate_nested(plan.counts, budget, anchor);
        const auto seed = config.seed + 1009 * table_index++;
        auto selection = nested && n ? draw_nested(plan, seed, anchor) : draw_sample(plan, seed);
        if (config.collect_sampling_audit) {
            result.sampled_rows[name] = selection.rows;
            result.stratum_counts[name] = plan.counts;
            result.stratum_take[name] = plan.take;
        }
        record(timings, "sampling_draw", tick);
        auto sample = gather(table, selection);
        record(timings, "materialization", tick);
        result.retained_bytes += sample.weights.size() * sizeof(double);
        for (const auto &[c, col] : sample.columns) {
            (void)c;
            result.retained_bytes += col.size() * 8 + (col.size() + 7) / 8;
        }
        result.retained_bytes += bindings.size() * sample.weights.size() * sizeof(std::int32_t);
        result.synopsis.tables.emplace(name, std::move(sample));
    }
    for (const auto &[domain, p] : result.synopsis.partitions) {
        (void)domain;
        result.retained_bytes += p.size() * 12 + p.block_sizes.size() * sizeof(std::size_t);
    }
    tick = Clock::now();
    result.synopsis.validate();
    record(timings, "validation", tick);
    if (config.max_retained_bytes && result.retained_bytes > config.max_retained_bytes)
        throw std::length_error("Retained synopsis exceeds configured byte budget");
    return result;
}
} // namespace cardest

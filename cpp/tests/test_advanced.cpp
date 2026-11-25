#include "cardest/advanced.hpp"
#include "cardest/domain_index.hpp"
#include "cardest/fast_estimator.hpp"
#include "cardest/preprocessor.hpp"
#include <cmath>
#include <iostream>
#include <limits>
#include <numeric>
#include <random>
#include <set>
#include <stdexcept>
using namespace cardest;
void require(bool ok, const char *message) {
    if (!ok)
        throw std::runtime_error(message);
}
template <class F> void rejects(F f) {
    bool failed = false;
    try {
        f();
    } catch (const std::exception &) {
        failed = true;
    }
    require(failed, "Expected rejection");
}
int main() {
    try {
        {
            Column integers{std::vector<Key>{-3, -1, -3, 7}, {true, true, true, false}};
            std::vector<const Column *> columns{&integers};
            DomainIndex dense(columns);
            require(dense.dense() && dense.keys() == std::vector<Key>({-3, -1}),
                    "Dense signed index");
            require(dense.frequencies() == std::vector<std::uint64_t>({2, 1}), "Occurrence counts");
            require(dense.at(-1) == 1, "Dense index lookup");
            rejects([&] { dense.at(-2); });
            Column extreme{std::vector<Key>{std::numeric_limits<Key>::min(),
                                            std::numeric_limits<Key>::max(), 9007199254740993LL},
                           {true, true, true}};
            columns = {&extreme};
            DomainIndex sparse(columns);
            require(!sparse.dense() && sparse.at(9007199254740993LL) == 1,
                    "Exact sparse int64 index");
            require(sparse.at(std::numeric_limits<Key>::max()) == 2,
                    "Unsigned span overflow fallback");
            rejects([&] { sparse.at(0); });
            Column fractional{std::vector<double>{1.5}, {true}};
            columns = {&fractional};
            rejects([&] { DomainIndex index(columns); });
            Column nulls{std::vector<Key>{7}, {false}};
            columns = {&nulls};
            require(DomainIndex(columns).keys().empty(), "Empty valid domain");
            Column contexts{std::vector<double>{2., NAN, 5., 9.}, {true, false, true, true}};
            std::vector<std::size_t> rows{0, 1, 2};
            std::vector<std::uint32_t> ids{0, 1, 0};
            std::vector<const Column *> attributes{&contexts};
            auto direct = column_profiles(ids, rows, attributes, 2);
            Matrix original{3, 1, {2., NAN, 5.}};
            std::vector<Key> row_keys{-3, -1, -3};
            std::vector<double> degree;
            auto reference = key_profiles(dense.keys(), row_keys, original, degree);
            require(direct.values == reference.values, "Columnar histogram parity with NULLs");
            for (auto codes : {std::vector<std::uint32_t>{7, 0, 7, 3},
                               std::vector<std::uint32_t>{UINT32_MAX, 0, UINT32_MAX, 1u << 24}}) {
                compress_codes(codes);
                require(codes == std::vector<std::uint32_t>({2, 0, 2, 1}),
                        "Signature compression order");
            }
        }
        std::mt19937 random(31);
        // Direct column profiles must reproduce the matrix-based reference,
        // including mixed storage, duplicate boundaries, and missing attributes.
        for (int trial = 0; trial < 12; ++trial) {
            std::vector<Key> keys(300), categories(300);
            std::vector<double> values(300);
            std::vector<bool> valid_keys(300), valid_attributes(300);
            for (std::size_t i = 0; i < keys.size(); ++i) {
                keys[i] = Key(random() % 23) - 11;
                categories[i] = random() % 4;
                values[i] = double(random() % 100) / 7;
                valid_keys[i] = random() % 5 != 0;
                valid_attributes[i] = random() % 4 != 0;
            }
            Column key{keys, valid_keys}, a{categories, valid_attributes},
                b{values, valid_attributes};
            std::vector<const Column *> source_keys{&key};
            DomainIndex index(source_keys);
            std::vector<std::size_t> rows;
            std::vector<std::uint32_t> indices;
            std::vector<Key> valid_values;
            for_each_key(key, [&](auto row, auto value) {
                rows.push_back(row);
                indices.push_back(index.at(value));
                valid_values.push_back(value);
            });
            Matrix matrix{rows.size(), 2, std::vector<double>(rows.size() * 2)};
            for (std::size_t i = 0; i < rows.size(); ++i) {
                matrix(i, 0) = a.valid[rows[i]] ? double(a.number(rows[i])) : NAN;
                matrix(i, 1) = b.valid[rows[i]] ? double(b.number(rows[i])) : NAN;
            }
            std::vector<const Column *> attributes{&a, &b};
            std::vector<double> degrees;
            auto expected = key_profiles(index.keys(), valid_values, matrix, degrees);
            auto actual = column_profiles(indices, rows, attributes, index.keys().size());
            require(expected.values == actual.values && expected.cols == actual.cols,
                    "Random column-profile parity");
        }
        for (int trial = 0; trial < 100; ++trial) {
            std::vector<std::size_t> counts(1 + random() % 30);
            for (auto &n : counts)
                n = 1 + random() % 100;
            auto total = std::accumulate(counts.begin(), counts.end(), std::size_t{});
            auto budget = counts.size() + random() % (total - counts.size() + 1);
            for (auto policy : {Allocation::SquareRoot, Allocation::Proportional}) {
                auto take = allocate_sample(counts, budget, policy);
                require(std::accumulate(take.begin(), take.end(), std::size_t{}) == budget,
                        "Allocation budget");
                for (std::size_t i = 0; i < counts.size(); ++i)
                    require(take[i] > 0 && take[i] <= counts[i], "Allocation capacity");
            }
        }
        rejects([] { allocate_sample(std::vector<std::size_t>{2, 3}, 1, Allocation::SquareRoot); });
        std::vector<std::int32_t> blocks(200);
        std::vector<std::uint32_t> context(100);
        for (std::size_t i = 0; i < 100; ++i) {
            blocks[2 * i] = i % 16;
            blocks[2 * i + 1] = i % 7;
            context[i] = i % 5;
        }
        auto plan = plan_sample(blocks, 100, 2, context, 20);
        auto draw = draw_sample(plan, 17);
        require(draw.rows.size() == 20, "Sample size");
        require(std::set(draw.rows.begin(), draw.rows.end()).size() == 20, "Without replacement");
        require(std::abs(std::accumulate(draw.weights.begin(), draw.weights.end(), 0.) - 100) <
                    1e-10,
                "Weight total");
        require(draw.rows == draw_sample(plan, 17).rows, "Portable determinism");
        // Fixed strata, anchor parity, monotone allocation, census and weights.
        for (std::uint64_t seed = 1; seed <= 20; ++seed) {
            auto fixed = plan;
            std::set<std::size_t> previous;
            for (std::size_t budget = 20; budget <= 100; ++budget) {
                fixed.take = allocate_nested(fixed.counts, budget, 20);
                auto nested = draw_nested(fixed, seed, 20);
                std::set<std::size_t> selected(nested.rows.begin(), nested.rows.end());
                require(selected.size() == budget, "Nested draw without replacement");
                for (auto row : previous)
                    require(selected.contains(row), "Nested inclusion");
                require(std::abs(std::accumulate(nested.weights.begin(), nested.weights.end(), 0.) - 100) < 1e-8,
                        "Nested population weights");
                if (budget == 20) {
                    auto ordinary = draw_sample(plan, seed);
                    require(nested.rows == ordinary.rows && nested.weights == ordinary.weights,
                            "Nested anchor reproduces current sampler");
                }
                previous = std::move(selected);
            }
        }
        rejects([&] { allocate_nested(plan.counts, 19, 20); });
        Matrix d{100, 2, std::vector<double>(200)}, p{100, 8, std::vector<double>(800)};
        for (auto &v : d.values)
            v = 1 + random() % 50;
        for (auto &v : p.values)
            v = random() % 20;
        SpectralOptions options;
        options.blocks = 8;
        options.rank = 4;
        options.protect_heavy = true;
        auto fit = SpectralPartitioner{}.fit(d, p, options);
        require(std::set(fit.labels.begin(), fit.labels.end()).size() == 8,
                "Nonempty spectral blocks");
        require(fit.labels == SpectralPartitioner{}.fit(d, p, options).labels, "Repeatable fit");
        DomainStatistics statistics;
        for (int i = 0; i < 100; ++i)
            statistics.frequencies[i] = 1;
        auto partition = SpectralPartitioner(d, p, options).build(statistics, {8, 2});
        partition.validate();
        // Compare dense counting/broadcasting to the general sparse evaluator on
        // randomized bags, NULLs, all comparison operators and reversed bindings.
        for (int trial = 0; trial < 100; ++trial) {
            Synopsis synopsis;
            synopsis.partitions["d"] = {{{0, 0}, {1, 0}, {2, 1}, {3, 2}}, {2, 1, 1, 0}};
            for (auto name : {"r", "s", "t"}) {
                auto &table = synopsis.tables[name];
                table.population = 30;
                table.weights.assign(30, 1.5);
                for (auto col : {"x", "y", "f"}) {
                    std::vector<Key> values(30);
                    std::vector<bool> valid(30, true);
                    for (std::size_t i = 0; i < 30; ++i) {
                        values[i] = random() % 4;
                        valid[i] = random() % 10 != 0;
                    }
                    table.columns[col] = {values, valid};
                }
            }
            PreparedQuery q{
                {"d", "d"},
                {{"r", {{"y", 1}, {"x", 0}}, {{"f", static_cast<Comparison>(trial % 6), Key{2}}}},
                 {"s", {{"x", 0}}, {}},
                 {"t", {{"y", 1}}, {}}}};
            FastEstimator engine(synopsis);
            auto dense = engine.prepare(q);
            double a = dense.evaluate(), b = Estimator{}.estimate(q, synopsis);
            require(std::abs(a - b) < 1e-8, "Dense/sparse mismatch");
            auto before = engine.encoded_bytes();
            engine.prepare(q);
            require(before == engine.encoded_bytes(), "Deduplicated column cache");
            InferenceConfig exact;
            exact.key_resolution = KeyResolution::ExactValue;
            require(std::abs(engine.prepare(q, exact).evaluate() -
                             Estimator{}.estimate(q, synopsis, exact)) < 1e-8,
                    "Exact fallback");
        }
        Synopsis big;
        auto &t = big.tables["t"];
        t.population = 3;
        t.weights = {1, 1, 1};
        t.columns["x"] = {std::vector<Key>{9007199254740993LL, 9007199254740992LL, 0},
                          std::vector<bool>{true, true, false}};
        FastEstimator engine(big);
        for (int op = 0; op < 6; ++op) {
            PreparedQuery q{{},
                            {{"t", {}, {{"x", static_cast<Comparison>(op), 9007199254740992.0}}}}};
            require(engine.prepare(q).evaluate() == Estimator{}.estimate(q, big),
                    "Mixed integer/double or NULL semantics");
        }
        std::map<std::string, TableSample> source;
        for (auto name : {"a", "b"}) {
            TableSample raw;
            raw.population = 100;
            raw.weights.assign(100, 1);
            std::vector<Key> keys(100), values(100);
            for (std::size_t i = 0; i < 100; ++i) {
                keys[i] = i % 20;
                values[i] = i % 7;
            }
            raw.columns["key"] = {keys, std::vector<bool>(100, true)};
            raw.columns["value"] = {values, std::vector<bool>(100, true)};
            source[name] = std::move(raw);
        }
        DomainColumns domains{{"d", {{"a", "key"}, {"b", "key"}}}};
        TrainingFilters training{{"a", {{{"value", Comparison::Equal, Key{1}}}}}};
        for (auto strategy : {PartitionStrategy::Frequency, PartitionStrategy::AdjustedSpectral})
            for (auto context : {SamplingContext::Uniform, SamplingContext::Block,
                                 SamplingContext::BlockAttribute, SamplingContext::WorkloadBlock}) {
                PreprocessingConfig config;
                config.partition = strategy;
                config.rows_per_table = 16;
                config.spectral.blocks = 4;
                config.spectral.rank = 3;
                config.context = context;
                auto built = Preprocessor{}.build(source, domains, config, training);
                require(built.synopsis.partitions.at("d").assignments.empty(),
                        "Compact deployed maps");
                for (auto &[name, t] : built.synopsis.tables) {
                    (void)name;
                    require(t.weights.size() == 16, "Pipeline budget");
                }
                PreparedQuery q{{"d"}, {{"a", {{"key", 0}}, {}}, {"b", {{"key", 0}}, {}}}};
                FastEstimator engine(built.synopsis);
                require(std::abs(engine.prepare(q).evaluate() -
                                 Estimator{}.estimate(q, built.synopsis)) < 1e-8,
                        "Pipeline inference");
                config.max_retained_bytes = 1;
                rejects([&] { Preprocessor{}.build(source, domains, config, training); });
            }
        PreprocessingConfig adaptive;
        adaptive.rows_per_table = 16;
        adaptive.table_rows = {{"a", 32}, {"b", 200}};
        adaptive.spectral.blocks = 4;
        auto varied = Preprocessor{}.build(source, domains, adaptive);
        require(varied.synopsis.tables.at("a").weights.size() == 32, "Table cap override");
        require(varied.synopsis.tables.at("b").weights.size() == 100, "Small-table census");
        for (const auto &[name, table] : varied.synopsis.tables) {
            double represented = 0;
            for (auto weight : table.weights) represented += weight;
            require(std::abs(represented - 100) < 1e-8, "Adaptive weights preserve population");
        }
        adaptive.table_rows = {{"a", 0}};
        rejects([&] { Preprocessor{}.build(source, domains, adaptive); });
        adaptive.table_rows = {{"missing", 32}};
        rejects([&] { Preprocessor{}.build(source, domains, adaptive); });
        std::cout << "Advanced tests passed\n";
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}

// Benchmark the complete native API from encoded in-memory tables to a synopsis.
// The simple binary fixture is local-host-only; all I/O is outside build timing.
#include "cardest/preprocessor.hpp"
#include "cardest/conditional_counts.hpp"
#include "cardest/historical_partition.hpp"
#include "cardest/synopsis_io.hpp"
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
using namespace cardest;
template <class T> T read(std::istream &in) {
    T value{};
    if (!in.read(reinterpret_cast<char *>(&value), sizeof(value)))
        throw std::runtime_error("Truncated benchmark fixture");
    return value;
}
std::string name(std::istream &in) {
    std::string s(read<std::uint64_t>(in), '\0');
    if (!in.read(s.data(), s.size()))
        throw std::runtime_error("Truncated name");
    return s;
}
template <class T> std::vector<T> array(std::istream &in, std::size_t n) {
    std::vector<T> a(n);
    if (!in.read(reinterpret_cast<char *>(a.data()), n * sizeof(T)))
        throw std::runtime_error("Truncated array");
    return a;
}
template <class T> void write(std::ostream &out, T v) {
    out.write(reinterpret_cast<const char *>(&v), sizeof(v));
}
void write_name(std::ostream &out, const std::string &s) {
    write<std::uint64_t>(out, s.size());
    out.write(s.data(), s.size());
}
template <class T> void write_array(std::ostream &out, const std::vector<T> &v) {
    out.write(reinterpret_cast<const char *>(v.data()), v.size() * sizeof(T));
}
void save(const Synopsis &s, const char *path) {
    std::ofstream out(path, std::ios::binary);
    write<std::uint64_t>(out, s.partitions.size());
    for (auto &[d, p] : s.partitions) {
        write_name(out, d);
        write<std::uint64_t>(out, p.size());
        write<std::uint64_t>(out, p.block_sizes.size());
        write_array(out, p.keys);
        write_array(out, p.labels);
        write_array(out, p.block_sizes);
    }
    write<std::uint64_t>(out, s.tables.size());
    for (auto &[t, a] : s.tables) {
        write_name(out, t);
        write<std::uint64_t>(out, a.weights.size());
        write<std::uint64_t>(out, a.population);
        write_array(out, a.weights);
        write<std::uint64_t>(out, a.columns.size());
        for (auto &[c, v] : a.columns) {
            write_name(out, c);
            write<std::uint64_t>(out, v.values.index());
            std::visit([&](auto &x) { write_array(out, x); }, v.values);
            for (bool ok : v.valid)
                write<std::uint8_t>(out, ok);
        }
    }
    if (!out)
        throw std::runtime_error("Cannot write benchmark synopsis");
}
int main(int argc, char **argv) {
    try {
        if (argc < 5)
            throw std::runtime_error("Usage: input.bin output.bin repeats seed [frequency|spectral|degree_preserved|heavy|rank32] [workload_block|block|nested_block|uniform] [rows_per_table] [table=rows ...]");
        std::ifstream in(argv[1], std::ios::binary);
        std::map<std::string, TableSample> source;
        PreprocessingConfig config;
        config.context = SamplingContext::WorkloadBlock;
        config.seed = std::stoull(argv[4]);
        config.collect_sampling_audit = true;
        const std::string strategy = argc >= 6 ? argv[5] : "degree_preserved";
        if (historical_partition(strategy))
            config.historical_partition = strategy;
        else if (strategy == "frequency")
            config.partition = PartitionStrategy::Frequency;
        else if (strategy == "spectral" || strategy == "heavy" || strategy == "rank32") {
            config.spectral.preserve_degrees = false;
            config.spectral.protect_heavy = strategy == "heavy";
            config.spectral.rank = strategy == "rank32" ? 32 : 16;
        } else if (strategy != "degree_preserved")
            throw std::invalid_argument("Unknown partition strategy: " + strategy);
        const std::string sampling = argc >= 7 ? argv[6] : "workload_block";
        const bool budgeted = sampling == "conditional_budget";
        const bool unlimited = sampling == "conditional_unlimited";
        const bool conditional = sampling == "conditional" || budgeted || unlimited;
        std::size_t synopsis_budget = 0;
        bool packed_output = false;
        bool partition_audit = false;
        if (sampling == "block" || conditional)
            config.context = SamplingContext::Block;
        else if (sampling == "nested_block")
            config.context = SamplingContext::NestedBlock;
        else if (sampling == "uniform")
            config.context = SamplingContext::Uniform;
        else if (sampling != "workload_block")
            throw std::invalid_argument("Unknown sampling strategy: " + sampling);
        auto positive_budget = [](const std::string &text) {
            if (text.empty() || text.find_first_not_of("0123456789") != std::string::npos)
                throw std::invalid_argument("Invalid sample budget: " + text);
            const auto value = std::stoull(text);
            if (!value) throw std::invalid_argument("Sample budgets must be positive");
            return static_cast<std::size_t>(value);
        };
        if (argc >= 8) config.rows_per_table = positive_budget(argv[7]);
        for (int i = 8; i < argc; ++i) {
            const std::string entry = argv[i];
            if (entry == "--partition-audit") { partition_audit = true; continue; }
            if (entry == "--packed-output") { packed_output = true; continue; }
            if (entry.starts_with("--byte-budget=")) {
                synopsis_budget = positive_budget(entry.substr(14));
                continue;
            }
            const auto split = entry.find('=');
            if (split == std::string::npos || split == 0)
                throw std::invalid_argument("Expected table=rows");
            if (!config.table_rows.emplace(entry.substr(0, split),
                    positive_budget(entry.substr(split + 1))).second)
                throw std::invalid_argument("Repeated table budget");
        }
        auto nt = read<std::uint64_t>(in);
        for (std::size_t i = 0; i < nt; ++i) {
            auto t = name(in);
            auto n = read<std::uint64_t>(in);
            auto nc = read<std::uint64_t>(in);
            auto &table = source[t];
            table.population = n;
            table.weights.assign(n, 1.);
            for (std::size_t j = 0; j < nc; ++j) {
                auto c = name(in);
                config.attribute_order[t].push_back(c);
                auto kind = read<std::uint64_t>(in);
                Column col;
                if (kind == 0)
                    col.values = array<Key>(in, n);
                else
                    col.values = array<double>(in, n);
                auto valid = array<std::uint8_t>(in, n);
                col.valid.assign(valid.begin(), valid.end());
                table.columns.emplace(c, std::move(col));
            }
        }
        DomainColumns domains;
        auto nd = read<std::uint64_t>(in);
        for (std::size_t i = 0; i < nd; ++i) {
            auto d = name(in);
            auto nr = read<std::uint64_t>(in);
            std::vector<std::pair<std::string, std::string>> roles;
            for (std::size_t j = 0; j < nr; ++j) {
                auto t = name(in);
                auto c = name(in);
                roles.emplace_back(t, c);
            }
            domains.emplace_back(d, std::move(roles));
        }
        TrainingFilters training;
        auto nf = read<std::uint64_t>(in);
        for (std::size_t i = 0; i < nf; ++i) {
            auto t = name(in);
            auto ng = read<std::uint64_t>(in);
            for (std::size_t j = 0; j < ng; ++j) {
                std::vector<Predicate> group;
                auto np = read<std::uint64_t>(in);
                for (std::size_t p = 0; p < np; ++p) {
                    auto c = name(in);
                    auto op = read<std::uint64_t>(in);
                    auto v = read<double>(in);
                    group.push_back({c, static_cast<Comparison>(op), v});
                }
                training[t].push_back(std::move(group));
            }
        }
        std::cout << std::setprecision(12);
        for (int repeat = -1; repeat < std::stoi(argv[3]); ++repeat) {
            std::map<std::string, double> timings;
            auto start = std::chrono::steady_clock::now();
            auto result = Preprocessor{}.build(source, domains, config, training, &timings);
            double audit_io = 0;
            if (partition_audit && repeat == std::stoi(argv[3])-1) {
                auto tick = std::chrono::steady_clock::now();
                save(result.synopsis, (std::string(argv[2])+".full.bin").c_str());
                audit_io = std::chrono::duration<double>(std::chrono::steady_clock::now()-tick).count();
            }
            std::map<std::string, std::size_t> candidates;
            if (conditional) {
                auto tick = std::chrono::steady_clock::now();
                build_conditional_counts(result.synopsis, source, domains);
                for (auto &[name, summary] : result.synopsis.conditional)
                    candidates[name] = summary->counts.size();
                if (budgeted) fit_conditional_budget(result.synopsis, synopsis_budget);
                timings["conditional_counts"] = std::chrono::duration<double>(std::chrono::steady_clock::now()-tick).count();
            }
            double total =
                std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count() - audit_io;
            double sum = 0;
            for (auto &[stage, t] : timings)
                sum += t;
            timings["other"] = total - sum;
            timings["total"] = total;
            std::cout << "{\"repeat\":" << repeat << (conditional ? ",\"base_synopsis_logical_bytes\":" : ",\"bytes\":") << result.retained_bytes;
            for (auto &[stage, t] : timings)
                std::cout << ",\"" << stage << "\":" << t;
            std::cout << ",\"partition_audit_io_seconds_excluded\":" << audit_io << "}" << std::endl;
            if (repeat == std::stoi(argv[3]) - 1) {
                if (budgeted || unlimited) SynopsisIO::save_packed(result.synopsis, argv[2]);
                else if (conditional) SynopsisIO::save(result.synopsis, argv[2]);
                else save(result.synopsis, argv[2]);
                if (packed_output && !conditional)
                    SynopsisIO::save_packed(result.synopsis, std::string(argv[2]) + ".packed");
                if (conditional) {
                    std::ofstream meta(std::string(argv[2]) + ".summary.json");
                    meta << "{\"candidates\":{";
                    bool first = true;
                    for (const auto &[name, count] : candidates) {
                        if (!first) meta << ',';
                        first = false;
                        meta << std::quoted(name) << ':' << count;
                    }
                    meta << "},\"retained\":[";
                    first = true;
                    for (const auto &[name, summary] : result.synopsis.conditional) {
                        if (!first) meta << ',';
                        first = false;
                        meta << std::quoted(name);
                    }
                    meta << "],\"marginal_only\":[";
                    first = true;
                    for (const auto &[name, summary] : result.synopsis.conditional) if (summary->marginal_only) {
                        if (!first) meta << ',';
                        first = false;
                        meta << std::quoted(name);
                    }
                    meta << "],\"budget_bytes\":" << synopsis_budget << "}";
                }
                std::ofstream audit(std::string(argv[2]) + ".audit.tsv");
                for (const auto &[table, rows] : result.sampled_rows) {
                    audit << table << "\trows";
                    for (auto row : rows) audit << '\t' << row;
                    audit << '\n' << table << "\tcounts";
                    for (auto count : result.stratum_counts.at(table)) audit << '\t' << count;
                    audit << '\n' << table << "\ttake";
                    for (auto count : result.stratum_take.at(table)) audit << '\t' << count;
                    audit << '\n';
                }
                if (!audit) throw std::runtime_error("Cannot write sampling audit");
            }
        }
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}

#include "cardest/synopsis_io.hpp"
#include "cardest/conditional_counts.hpp"
#include <fstream>
#include <algorithm>
#include <iomanip>
#include <stdexcept>

namespace cardest {
namespace {
template <class T> T read(std::istream &input) {
    T value{};
    if (!(input >> value))
        throw std::runtime_error("Invalid or truncated interchange file");
    return value;
}
std::string name(std::istream &input) {
    std::string value;
    if (!(input >> std::quoted(value)))
        throw std::runtime_error("Missing name");
    return value;
}
} // namespace
void SynopsisIO::save(const Synopsis &synopsis, const std::filesystem::path &path) {
    synopsis.validate();
    std::ofstream out(path);
    if (!out)
        throw std::runtime_error("Cannot create synopsis");
    const bool v2 = !synopsis.conditional.empty() ||
        std::any_of(synopsis.partitions.begin(), synopsis.partitions.end(),
                    [](const auto &entry) { return !entry.second.complete; });
    out << std::setprecision(17) << (v2 ? "CARDEST_SYNOPSIS_V2\n" : "CARDEST_SYNOPSIS_V1\n") << synopsis.partitions.size() << '\n';
    for (const auto &[domain, partition] : synopsis.partitions) {
        out << std::quoted(domain) << ' ' << partition.block_sizes.size() << ' ' << partition.size()
            << '\n';
        if (v2) out << partition.complete << '\n';
        else if (!partition.complete) throw std::invalid_argument("Partial maps require V2");
        for (auto size : partition.block_sizes)
            out << size << ' ';
        out << '\n';
        for (const auto &[key, block] : partition.assignments)
            out << key << ' ' << block << '\n';
        for (std::size_t i = 0; i < partition.keys.size(); ++i)
            out << partition.keys[i] << ' ' << partition.labels[i] << '\n';
    }
    out << synopsis.tables.size() << '\n';
    for (const auto &[table, sample] : synopsis.tables) {
        out << std::quoted(table) << ' ' << sample.weights.size() << ' ' << sample.population << ' '
            << sample.columns.size() << '\n';
        for (double weight : sample.weights)
            out << weight << ' ';
        out << '\n';
        for (const auto &[column, col] : sample.columns) {
            const bool integer = std::holds_alternative<std::vector<Key>>(col.values);
            out << std::quoted(column) << ' ' << (integer ? 'I' : 'F') << '\n';
            for (std::size_t row = 0; row < col.size(); ++row) {
                out << col.valid[row] << ' ';
                if (!col.valid[row])
                    out << 0;
                else if (integer)
                    out << std::get<std::vector<Key>>(col.values)[row];
                else
                    out << std::get<std::vector<double>>(col.values)[row];
                out << '\n';
            }
        }
    }
    if (!out)
        throw std::runtime_error("Failed writing synopsis");
    if (v2) save_conditional_counts(synopsis, path.string() + ".counts");
}
Synopsis SynopsisIO::load(const std::filesystem::path &path) {
    std::ifstream in(path, std::ios::binary);
    const auto version = read<std::string>(in);
    if (version == "CARDEST_PACKED_V1") return load_packed(path);
    const bool v2 = version == "CARDEST_SYNOPSIS_V2";
    if (!v2 && version != "CARDEST_SYNOPSIS_V1")
        throw std::runtime_error("Unsupported synopsis version");
    Synopsis result;
    const auto domains = read<std::size_t>(in);
    for (std::size_t d = 0; d < domains; ++d) {
        auto domain = name(in);
        const auto blocks = read<std::size_t>(in), count = read<std::size_t>(in);
        PartitionMap partition;
        if (v2) partition.complete = read<bool>(in);
        for (std::size_t b = 0; b < blocks; ++b)
            partition.block_sizes.push_back(read<std::size_t>(in));
        for (std::size_t j = 0; j < count; ++j) {
            const auto key = read<Key>(in);
            if (!partition.assignments.emplace(key, read<BlockId>(in)).second)
                throw std::runtime_error("Duplicate domain key");
        }
        partition.compact();
        if (!result.partitions.emplace(domain, std::move(partition)).second)
            throw std::runtime_error("Duplicate domain");
    }
    const auto tables = read<std::size_t>(in);
    for (std::size_t t = 0; t < tables; ++t) {
        auto table = name(in);
        const auto rows = read<std::size_t>(in), population = read<std::size_t>(in),
                   columns = read<std::size_t>(in);
        TableSample sample;
        sample.population = population;
        for (std::size_t row = 0; row < rows; ++row)
            sample.weights.push_back(read<double>(in));
        for (std::size_t c = 0; c < columns; ++c) {
            auto column = name(in);
            const auto type = read<char>(in);
            Column col;
            if (type == 'I')
                col.values = std::vector<Key>{};
            else if (type == 'F')
                col.values = std::vector<double>{};
            else
                throw std::runtime_error("Unknown column type");
            for (std::size_t row = 0; row < rows; ++row) {
                const auto valid = read<int>(in);
                if (valid != 0 && valid != 1)
                    throw std::runtime_error("Invalid validity bit");
                col.valid.push_back(valid != 0);
                if (type == 'I')
                    std::get<std::vector<Key>>(col.values).push_back(read<Key>(in));
                else
                    std::get<std::vector<double>>(col.values).push_back(read<double>(in));
            }
            if (!sample.columns.emplace(column, std::move(col)).second)
                throw std::runtime_error("Duplicate column");
        }
        if (!result.tables.emplace(table, std::move(sample)).second)
            throw std::runtime_error("Duplicate table");
    }
    in >> std::ws;
    if (!in.eof())
        throw std::runtime_error("Unexpected trailing synopsis data");
    if (v2) load_conditional_counts(result, path.string() + ".counts");
    result.validate();
    return result;
}
PreparedQuery read_query(std::istream &in) {
    PreparedQuery query;
    const auto variables = read<std::size_t>(in), atoms = read<std::size_t>(in);
    for (std::size_t v = 0; v < variables; ++v)
        query.domains.push_back(name(in));
    for (std::size_t a = 0; a < atoms; ++a) {
        TableAtom atom;
        atom.table = name(in);
        const auto keys = read<std::size_t>(in), predicates = read<std::size_t>(in);
        for (std::size_t k = 0; k < keys; ++k) {
            auto column = name(in);
            atom.keys.push_back({column, read<Variable>(in)});
        }
        for (std::size_t p = 0; p < predicates; ++p) {
            Predicate predicate;
            predicate.column = name(in);
            auto op = read<int>(in);
            if (op < 0 || op > 5)
                throw std::runtime_error("Unknown predicate operator");
            predicate.comparison = static_cast<Comparison>(op);
            auto type = read<char>(in);
            if (type == 'I')
                predicate.value = read<Key>(in);
            else if (type == 'F')
                predicate.value = read<double>(in);
            else
                throw std::runtime_error("Unknown literal type");
            atom.predicates.push_back(std::move(predicate));
        }
        query.atoms.push_back(std::move(atom));
    }
    return query;
}
} // namespace cardest

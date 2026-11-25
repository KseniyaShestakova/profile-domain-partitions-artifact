#include "cardest/factor.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <type_traits>

namespace cardest {
namespace {
int compare_integer_double(Key integer, double real) {
    // Do not convert int64 keys to double (Apple ARM long double is also
    // double precision). Compare the integral and fractional parts separately.
    if (!std::isfinite(real))
        throw std::invalid_argument("Nonfinite predicate literal");
    if (real >= 9223372036854775808.0)
        return -1;
    if (real < -9223372036854775808.0)
        return 1;
    const auto integral = static_cast<Key>(real);
    if (integer < integral)
        return -1;
    if (integer > integral)
        return 1;
    if (real > std::trunc(real))
        return -1;
    if (real < std::trunc(real))
        return 1;
    return 0;
}
} // namespace
int compare_key_literal(Key key, const std::variant<Key, double> &value) {
    if (const auto *integer = std::get_if<Key>(&value))
        return key < *integer ? -1 : key > *integer ? 1 : 0;
    return compare_integer_double(key, std::get<double>(value));
}
bool matches_predicate(const Column &column, std::size_t row, const Predicate &predicate) {
    // SQL comparisons with NULL never pass a WHERE clause, including !=.
    if (!column.valid.at(row))
        return false;
    const int order = std::visit(
        [&](const auto &values, auto rhs) {
            const auto lhs = values.at(row);
            using Left = std::decay_t<decltype(lhs)>;
            using Right = std::decay_t<decltype(rhs)>;
            if constexpr (std::is_same_v<Left, Key> && std::is_same_v<Right, double>)
                return compare_integer_double(lhs, rhs);
            else if constexpr (std::is_same_v<Left, double> && std::is_same_v<Right, Key>)
                return -compare_integer_double(rhs, lhs);
            else
                return lhs < rhs ? -1 : lhs > rhs ? 1 : 0;
        },
        column.values, predicate.value);
    switch (predicate.comparison) {
    case Comparison::Equal:
        return order == 0;
    case Comparison::NotEqual:
        return order != 0;
    case Comparison::Less:
        return order < 0;
    case Comparison::LessEqual:
        return order <= 0;
    case Comparison::Greater:
        return order > 0;
    case Comparison::GreaterEqual:
        return order >= 0;
    }
    throw std::invalid_argument("Unknown comparison");
}
namespace {
template <class Compare>
void mask_column(const Column &column, const Predicate &predicate, std::vector<std::uint8_t> &mask,
                 Compare compare) {
    std::visit(
        [&](const auto &values, auto rhs) {
            using Left = typename std::decay_t<decltype(values)>::value_type;
            using Right = decltype(rhs);
            for (std::size_t row = 0; row < values.size(); ++row) {
                if (!column.valid[row]) {
                    mask[row] = 0;
                    continue;
                }
                if constexpr (std::is_same_v<Left, Key> && std::is_same_v<Right, double>)
                    mask[row] &= compare(compare_integer_double(values[row], rhs), 0);
                else if constexpr (std::is_same_v<Left, double> && std::is_same_v<Right, Key>)
                    mask[row] &= compare(-compare_integer_double(rhs, values[row]), 0);
                else
                    mask[row] &= compare(values[row], rhs);
            }
        },
        column.values, predicate.value);
}
} // namespace
void apply_predicate_mask(const Column &column, const Predicate &predicate,
                          std::vector<std::uint8_t> &mask) {
    switch (predicate.comparison) {
    case Comparison::Equal:
        mask_column(column, predicate, mask, std::equal_to<>{});
        break;
    case Comparison::NotEqual:
        mask_column(column, predicate, mask, std::not_equal_to<>{});
        break;
    case Comparison::Less:
        mask_column(column, predicate, mask, std::less<>{});
        break;
    case Comparison::LessEqual:
        mask_column(column, predicate, mask, std::less_equal<>{});
        break;
    case Comparison::Greater:
        mask_column(column, predicate, mask, std::greater<>{});
        break;
    case Comparison::GreaterEqual:
        mask_column(column, predicate, mask, std::greater_equal<>{});
        break;
    }
}
namespace {
template <class Encode>
Factor accumulate(const TableSample &table, std::vector<KeyBinding> bindings,
                  const std::vector<Predicate> &predicates, Encode encode, std::size_t limit) {
    std::sort(bindings.begin(), bindings.end(),
              [](const auto &a, const auto &b) { return a.variable < b.variable; });
    Factor factor;
    std::vector<const Column *> key_columns;
    for (const auto &binding : bindings) {
        factor.variables.push_back(binding.variable);
        key_columns.push_back(&table.columns.at(binding.column));
    }
    std::vector<const Column *> predicate_columns;
    for (const auto &predicate : predicates)
        predicate_columns.push_back(&table.columns.at(predicate.column));
    std::vector<Key> key(bindings.size());
    for (std::size_t row = 0; row < table.weights.size(); ++row) {
        bool keep = true;
        for (std::size_t p = 0; p < predicates.size(); ++p)
            if (!matches_predicate(*predicate_columns[p], row, predicates[p])) {
                keep = false;
                break;
            }
        if (!keep)
            continue;
        for (std::size_t k = 0; k < bindings.size(); ++k) {
            if (!key_columns[k]->valid[row]) {
                keep = false;
                break;
            }
            key[k] = encode(bindings[k], key_columns[k]->key(row));
        }
        if (!keep)
            continue;
        factor.entries[key] += table.weights[row];
        if (factor.entries.size() > limit)
            throw std::length_error("Factor entry limit exceeded during counting");
    }
    return factor;
}
} // namespace
Factor FactorBuilder::build(const TableAtom &atom, const PreparedQuery &query,
                            const Synopsis &synopsis, const InferenceConfig &config) const {
    const auto &table = synopsis.tables.at(atom.table);
    for (const auto &predicate : atom.predicates)
        if (const auto *value = std::get_if<double>(&predicate.value);
            value && !std::isfinite(*value))
            throw std::invalid_argument("Nonfinite predicate literal");
    if (config.key_resolution == KeyResolution::ExactValue)
        return accumulate(
            table, atom.keys, atom.predicates, [](const auto &, Key key) { return key; },
            config.max_factor_entries);
    return accumulate(
        table, atom.keys, atom.predicates,
        [&](const KeyBinding &binding, Key key) {
            return static_cast<Key>(
                synopsis.partitions.at(query.domains.at(binding.variable)).at(key));
        },
        config.max_factor_entries);
}
} // namespace cardest

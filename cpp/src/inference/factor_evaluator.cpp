#include "cardest/factor.hpp"
#include <algorithm>
#include <cmath>
#include <iterator>
#include <limits>
#include <set>
#include <stdexcept>

namespace cardest {
namespace {
std::vector<Key> project(const std::vector<Key>& key, const std::vector<Variable>& source,
                         const std::vector<Variable>& target) {
    std::vector<Key> result;
    for (auto variable:target) {
        const auto pos=std::lower_bound(source.begin(),source.end(),variable)-source.begin();
        result.push_back(key.at(pos));
    }
    return result;
}
Factor multiply(const Factor& left,const Factor& right,std::size_t limit) {
    Factor result;
    std::set_union(left.variables.begin(),left.variables.end(),right.variables.begin(),right.variables.end(),std::back_inserter(result.variables));
    std::vector<Variable> shared;
    std::set_intersection(left.variables.begin(),left.variables.end(),right.variables.begin(),right.variables.end(),std::back_inserter(shared));
    using Entry=std::map<std::vector<Key>,double>::value_type;
    std::map<std::vector<Key>,std::vector<const Entry*>> index;
    for (const auto& entry:right.entries) index[project(entry.first,right.variables,shared)].push_back(&entry);
    for (const auto& [key,value]:left.entries) {
        const auto found=index.find(project(key,left.variables,shared));
        if (found==index.end()) continue;
        for (const auto* entry:found->second) {
            std::vector<Key> output;
            for (auto variable:result.variables) {
                auto pos=std::lower_bound(left.variables.begin(),left.variables.end(),variable);
                if (pos!=left.variables.end() && *pos==variable) output.push_back(key[pos-left.variables.begin()]);
                else output.push_back(entry->first[std::lower_bound(right.variables.begin(),right.variables.end(),variable)-right.variables.begin()]);
            }
            const auto product=value*entry->second;
            if (!std::isfinite(product)) throw std::overflow_error("Nonfinite factor product");
            if (product!=0) result.entries.emplace(std::move(output),product);
            if (result.entries.size()>limit) throw std::length_error("Intermediate factor entry limit exceeded");
        }
    }
    return result;
}
Factor sum_out(const Factor& factor,Variable variable) {
    Factor result;
    result.variables=factor.variables;
    const auto pos=std::lower_bound(result.variables.begin(),result.variables.end(),variable)-result.variables.begin();
    result.variables.erase(result.variables.begin()+pos);
    for (const auto& [key,value]:factor.entries) {
        auto reduced=key;
        reduced.erase(reduced.begin()+pos);
        auto& total=result.entries[reduced];
        total+=value;
        if (!std::isfinite(total)) throw std::overflow_error("Nonfinite factor sum");
    }
    return result;
}
}
double FactorEvaluator::evaluate(std::vector<Factor> factors,const InferenceConfig& config) const {
    if (!config.max_factor_entries) throw std::invalid_argument("Factor limit must be positive");
    std::set<Variable> remaining;
    for (const auto& factor:factors) {
        if (!std::is_sorted(factor.variables.begin(),factor.variables.end()) ||
            std::adjacent_find(factor.variables.begin(),factor.variables.end())!=factor.variables.end())
            throw std::invalid_argument("Factor variables must be sorted and unique");
        if (factor.entries.size()>config.max_factor_entries) throw std::length_error("Input factor too large");
        for (const auto& [key,value]:factor.entries)
            if (key.size()!=factor.variables.size() || !std::isfinite(value) || value<0)
                throw std::invalid_argument("Malformed factor entry");
        remaining.insert(factor.variables.begin(),factor.variables.end());
    }
    while (!remaining.empty()) {
        // Min-scope heuristic: eliminate the variable touching the fewest other
        // variables. This changes work order, not the mathematical estimate.
        Variable selected=*remaining.begin();
        auto best=std::numeric_limits<std::size_t>::max();
        for (auto variable:remaining) {
            std::set<Variable> scope;
            for (const auto& factor:factors)
                if (std::binary_search(factor.variables.begin(),factor.variables.end(),variable))
                    scope.insert(factor.variables.begin(),factor.variables.end());
            if (scope.size()<best) {best=scope.size();selected=variable;}
        }
        std::vector<Factor> involved, others;
        for (auto& factor:factors) {
            auto& destination=std::binary_search(factor.variables.begin(),factor.variables.end(),selected) ? involved : others;
            destination.push_back(std::move(factor));
        }
        std::stable_sort(involved.begin(),involved.end(),[](const Factor& a,const Factor& b){return a.entries.size()<b.entries.size();});
        Factor product=std::move(involved.front());
        for (std::size_t i=1;i<involved.size();++i) product=multiply(product,involved[i],config.max_factor_entries);
        others.push_back(sum_out(product,selected));
        factors=std::move(others);
        remaining.erase(selected);
    }
    double result=1;
    for (const auto& factor:factors) {
        if (factor.entries.empty()) return 0;
        result*=factor.entries.at({});
        if (!std::isfinite(result)) throw std::overflow_error("Nonfinite final estimate");
    }
    return result;
}
}

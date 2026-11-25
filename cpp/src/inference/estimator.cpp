#include "cardest/estimator.hpp"
#include <cmath>
#include <set>
#include <stdexcept>

namespace cardest {
double Estimator::estimate(const PreparedQuery& query,const Synopsis& synopsis,const InferenceConfig& config) const {
    std::vector<Factor> factors;
    std::vector<std::size_t> degrees(query.domains.size());
    std::set<std::string> seen_tables;
    for (const auto& atom:query.atoms) {
        const auto& table=synopsis.tables.at(atom.table);
        if (!seen_tables.insert(atom.table).second && table.weights.size()!=table.population)
            throw std::invalid_argument("Sampled self-joins require explicit inclusion-probability semantics");
        std::set<Variable> seen_variables;
        for (const auto& binding:atom.keys) {
            if (binding.variable>=degrees.size()) throw std::invalid_argument("Unknown query variable");
            if (!seen_variables.insert(binding.variable).second)
                throw std::invalid_argument("Repeated variables within an atom are not supported yet");
            ++degrees[binding.variable];
        }
        factors.push_back(FactorBuilder{}.build(atom,query,synopsis,config));
    }
    for (std::size_t variable=0;variable<degrees.size();++variable) {
        if (!degrees[variable]) throw std::invalid_argument("Unused query variable");
        if (config.key_resolution==KeyResolution::ExactValue || degrees[variable]==1) continue;
        Factor normalization;
        normalization.variables={variable};
        const auto& sizes=synopsis.partitions.at(query.domains[variable]).block_sizes;
        for (std::size_t block=0;block<sizes.size();++block)
            if (sizes[block]) normalization.entries[{static_cast<Key>(block)}]=std::pow(double(sizes[block]),1.0-double(degrees[variable]));
        factors.push_back(std::move(normalization));
    }
    return FactorEvaluator{}.evaluate(std::move(factors),config);
}
}

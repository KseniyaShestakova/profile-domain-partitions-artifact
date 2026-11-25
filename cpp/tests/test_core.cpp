#include "cardest/estimator.hpp"
#include "cardest/synopsis_io.hpp"
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <random>
#include <stdexcept>

using namespace cardest;
void require(bool ok,const char* message) { if (!ok) throw std::runtime_error(message); }
void close(double actual,double expected) {
    if (std::abs(actual-expected)>=1e-9) throw std::runtime_error("Unexpected estimate: "+std::to_string(actual)+" expected "+std::to_string(expected));
}
template<class F> void rejects(F action) {
    bool caught=false;
    try {action();} catch(const std::exception&) {caught=true;}
    require(caught,"Expected explicit rejection");
}
TableSample table(std::map<std::string,std::vector<Key>> columns) {
    TableSample result;
    result.population=columns.begin()->second.size();
    result.weights.assign(result.population,1);
    for (auto& [name,values]:columns) result.columns.emplace(name,Column{values,std::vector<bool>(values.size(),true)});
    return result;
}
int main() {
    try {
        auto partition=FrequencyPartitioner{}.build({{{1,10},{2,3},{3,3},{4,1}}},{3,1});
        require(partition.at(1)==0 && partition.at(2)==1 && partition.at(3)==1 && partition.at(4)==2,"Frequency partition ordering");
        rejects([]{FrequencyPartitioner{}.build({{{1,1},{2,1}}},{1,1});});
        // Compact construction must retain ties, signed/int64 keys, and padded blocks.
        auto wide = FrequencyPartitioner{}.build(
            {{{-7, 3}, {9007199254740993LL, 3}, {9007199254740994LL, 9}}}, {5, 1});
        wide.validate();
        require(wide.assignments.empty() && wide.size() == 3, "Direct compact construction");
        require(wide.at(9007199254740994LL) == 0 && wide.at(-7) == 1 &&
                wide.at(9007199254740993LL) == 3, "Stable ties and exact int64 keys");
        require(wide.block_sizes == std::vector<std::size_t>({1, 1, 0, 1, 0}),
                "Padded frequency blocks");
        auto empty_partition = FrequencyPartitioner{}.build({}, {3, 1});
        empty_partition.validate();
        require(empty_partition.size() == 0 && empty_partition.block_sizes.size() == 3, "Empty frequency domain");
        rejects([] { FrequencyPartitioner{}.build({{{1, 0}}}, {2, 1}); });
        Synopsis synopsis;
        synopsis.partitions["d"]={{{0,0},{1,0}},{2}};
        synopsis.tables["r"]=table({{"x",{0,0,1}},{"y",{0,1,1}},{"f",{1,0,1}}});
        synopsis.tables["s"]=table({{"y",{0,1,1}},{"z",{0,0,1}}});
        synopsis.validate();
        PreparedQuery query{{"d","d","d"},{{"r",{{"x",0},{"y",1}},{}},{"s",{{"y",1},{"z",2}},{}}}};
        Estimator estimator;
        InferenceConfig exact;
        exact.key_resolution=KeyResolution::ExactValue;
        close(estimator.estimate(query,synopsis),4.5);
        close(estimator.estimate(query,synopsis,exact),5);
        query.atoms[0].predicates={{"f",Comparison::Equal,Key{1}}};
        close(estimator.estimate(query,synopsis),3);
        close(estimator.estimate(query,synopsis,exact),3);
        // NULL != a constant is UNKNOWN, not true.
        synopsis.tables["r"].columns.at("f").valid[0]=false;
        query.atoms[0].predicates={{"f",Comparison::NotEqual,Key{0}}};
        close(estimator.estimate(query,synopsis),1.5);
        query.atoms[0].predicates={{"f",Comparison::Greater,Key{100}}};
        close(estimator.estimate(query,synopsis),0);
        query.atoms[0].predicates.clear();
        // Triangle closes on pairs, not independent endpoint marginals.
        synopsis.tables["t"]=table({{"z",{0,1}},{"x",{0,1}}});
        query.atoms.push_back({"t",{{"z",2},{"x",0}}, {}});
        close(estimator.estimate(query,synopsis,exact),3);
        close(estimator.estimate(query,synopsis),2.25);
        // A ternary factor: key order intentionally differs from variable order.
        synopsis.tables["h"]=table({{"a",{0,1}},{"b",{0,1}},{"c",{0,1}}});
        PreparedQuery hyper{{"d","d","d"},{{"h",{{"c",2},{"a",0},{"b",1}},{}},{"h",{{"a",0},{"b",1},{"c",2}},{}}}};
        close(estimator.estimate(hyper,synopsis,exact),2);
        close(estimator.estimate(hyper,synopsis),.5);
        // Same synopsis can be round-tripped without changing integer values.
        synopsis.tables["big"]=table({{"key",{9007199254740993LL,9007199254740992LL}}});
        PreparedQuery big{{},{{"big",{},{{"key",Comparison::Equal,Key{9007199254740993LL}}}}}};
        close(estimator.estimate(big,synopsis,exact),1);
        big.atoms[0].predicates[0].value=9007199254740992.0;
        close(estimator.estimate(big,synopsis,exact),1);
        const auto path=std::filesystem::temp_directory_path()/"cardest_core_roundtrip.txt";
        SynopsisIO::save(synopsis,path);
        auto restored=SynopsisIO::load(path);
        std::filesystem::remove(path);
        close(estimator.estimate(big,restored,exact),1);
        close(estimator.estimate(query,restored,exact),3);
        const auto raw=table({{"key",{0,1,2,3,4,5,6,7}}});
        SampleBuilder builder;
        auto sample=builder.build(raw,{SamplingStrategy::Stratified,4,17},{0,0,0,0,0,0,1,1});
        require(sample.weights.size()==4,"Strict sample budget");
        double total=0; for (auto weight:sample.weights) total+=weight;
        close(total,8);
        require(sample.columns.at("key").values==builder.build(raw,{SamplingStrategy::Stratified,4,17},{0,0,0,0,0,0,1,1}).columns.at("key").values,"Deterministic sample");
        rejects([&]{builder.build(raw,{SamplingStrategy::Stratified,1,17},{0,0,0,0,0,0,1,1});});
        auto full=builder.build(raw,{SamplingStrategy::Uniform,8,17});
        require(full.weights.size()==8,"Full sample");
        InferenceConfig small; small.max_factor_entries=1;
        small.key_resolution=KeyResolution::ExactValue;
        rejects([&]{estimator.estimate(query,synopsis,small);});
        auto repeated=query;
        repeated.atoms[0].keys.push_back({"x",1});
        rejects([&]{estimator.estimate(repeated,synopsis);});
        auto sampled_self=synopsis;
        sampled_self.tables["h"].population=4;
        rejects([&]{estimator.estimate(hyper,sampled_self);});
        Factor empty{{0},{}};
        close(FactorEvaluator{}.evaluate({empty},{}),0);
        close(FactorEvaluator{}.evaluate({},{}),1);
        // Independent exhaustive oracle for arbitrary factor scopes, including
        // cycles, disconnected variables and three-variable factors.
        std::mt19937 rng(42);
        for (int trial=0;trial<50;++trial) {
            std::vector<Factor> factors;
            for (const auto& scope:std::vector<std::vector<Variable>>{{0,1},{1,2},{0,2},{2,3},{0,1,3}}) {
                Factor factor; factor.variables=scope;
                for (std::size_t code=0;code<(1ULL<<scope.size());++code) {
                    std::vector<Key> key;
                    for (std::size_t k=0;k<scope.size();++k) key.push_back((code>>k)&1);
                    const double value=rng()%4;
                    if (value) factor.entries[key]=value;
                }
                factors.push_back(std::move(factor));
            }
            double expected=0;
            for (int assignment=0;assignment<16;++assignment) {
                double value=1;
                for (const auto& factor:factors) {
                    std::vector<Key> key;
                    for (auto variable:factor.variables) key.push_back((assignment>>variable)&1);
                    const auto found=factor.entries.find(key);
                    value*=found==factor.entries.end() ? 0 : found->second;
                }
                expected+=value;
            }
            close(FactorEvaluator{}.evaluate(factors,{}),expected);
        }
        close(FactorEvaluator{}.evaluate({{{0},{{{0},2},{{1},3}}},{{1},{{{0},5}}}},{}),25);
        std::cout<<"Core tests passed\n";
    } catch(const std::exception& error) {
        std::cerr<<error.what()<<'\n'; return 1;
    }
}

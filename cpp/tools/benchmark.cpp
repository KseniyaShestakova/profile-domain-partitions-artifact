#include "cardest/estimator.hpp"
#include "cardest/synopsis_io.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <random>

using namespace cardest;
using Clock = std::chrono::steady_clock;
double seconds(Clock::time_point start) {
    return std::chrono::duration<double>(Clock::now()-start).count();
}
template<class T> std::vector<T> binary(const std::string& path, std::size_t count) {
    std::vector<T> values(count);
    std::ifstream stream(path, std::ios::binary);
    if (!stream.read(reinterpret_cast<char*>(values.data()), count*sizeof(T)))
        throw std::runtime_error("Cannot read " + path);
    return values;
}
int main(int argc, char** argv) {
    try {
        if (argc != 4) throw std::runtime_error("Usage: benchmark fixture_dir output_csv inference|preprocessing");
        const std::filesystem::path directory=argv[1];
        std::ofstream out(argv[2]);
        out << std::setprecision(17) << "seed,query,stage,repeat,seconds,value\n";
        if (std::string(argv[3])=="inference") {
            for (int seed : {17,29,43}) {
                auto start=Clock::now();
                auto synopsis=SynopsisIO::load(directory/("synopsis_"+std::to_string(seed)+".txt"));
                out<<seed<<",-1,load,0,"<<seconds(start)<<",0\n";
                std::ifstream input(directory/("queries_"+std::to_string(seed)+".txt"));
                std::string magic; std::size_t count;
                input>>magic>>count;
                std::vector<PreparedQuery> queries;
                std::vector<double> expected;
                for (std::size_t i=0;i<count;++i) {
                    std::string id; int mode; double value;
                    input>>std::quoted(id)>>mode>>value;
                    auto query=read_query(input);
                    if (mode==0) {queries.push_back(std::move(query));expected.push_back(value);}
                }
                std::vector<std::size_t> order(queries.size());
                std::iota(order.begin(),order.end(),0);
                std::mt19937 generator(20261030);
                for (int repeat=-2;repeat<11;++repeat) {
                    std::shuffle(order.begin(),order.end(),generator);
                    for (auto i:order) {
                        start=Clock::now();
                        const auto value=Estimator{}.estimate(queries[i],synopsis);
                        const auto elapsed=seconds(start);
                        if (std::abs(value-expected[i])>1e-6+1e-8*std::abs(expected[i])) throw std::runtime_error("Changed estimate");
                        if (repeat>=0) out<<seed<<','<<i<<",total,"<<repeat<<','<<elapsed<<','<<value<<'\n';
                    }
                }
                // Separate diagnostic passes; these timings are not subtracted
                // from the headline measurements.
                for (std::size_t i=0;i<queries.size();++i) {
                    for (int repeat=0;repeat<5;++repeat) {
                        const auto& query=queries[i];
                        start=Clock::now();
                        std::vector<Factor> factors;
                        for (const auto& atom:query.atoms) factors.push_back(FactorBuilder{}.build(atom,query,synopsis,{}));
                        const auto build=seconds(start);
                        start=Clock::now();
                        std::vector<std::size_t> degrees(query.domains.size());
                        for (const auto& atom:query.atoms) for (const auto& key:atom.keys) ++degrees[key.variable];
                        for (std::size_t v=0;v<degrees.size();++v) if (degrees[v]>1) {
                            Factor normalization; normalization.variables={v};
                            const auto& sizes=synopsis.partitions.at(query.domains[v]).block_sizes;
                            for (std::size_t b=0;b<sizes.size();++b) if (sizes[b])
                                normalization.entries[{static_cast<Key>(b)}]=std::pow(double(sizes[b]),1.-degrees[v]);
                            factors.push_back(std::move(normalization));
                        }
                        const auto normalize=seconds(start);
                        start=Clock::now();
                        auto value=FactorEvaluator{}.evaluate(std::move(factors),{});
                        const auto evaluate=seconds(start);
                        out<<seed<<','<<i<<",factor_build,"<<repeat<<','<<build<<','<<value<<'\n';
                        out<<seed<<','<<i<<",normalization,"<<repeat<<','<<normalize<<','<<value<<'\n';
                        out<<seed<<','<<i<<",factor_evaluate,"<<repeat<<','<<evaluate<<','<<value<<'\n';
                    }
                }
                std::cerr<<"C++ inference seed "<<seed<<" complete\n";
            }
        } else {
            const auto fixed_reference=SynopsisIO::load(directory/"synopsis_17.txt");
            std::ifstream input(directory/"preprocessing.txt");
            std::size_t domains; input>>domains;
            for (std::size_t d=0;d<domains;++d) {
                std::size_t count; input>>count;
                DomainStatistics statistics;
                std::map<Key,BlockId> expected;
                for (std::size_t i=0;i<count;++i) {
                    Key key; std::uint64_t frequency; BlockId block;
                    input>>key>>frequency>>block;
                    statistics.frequencies[key]=frequency;
                    expected[key]=block;
                }
                for (int repeat=-1;repeat<7;++repeat) {
                    auto start=Clock::now();
                    auto partition=FrequencyPartitioner{}.build(statistics,{});
                    auto elapsed=seconds(start);
                    if (partition.size()!=expected.size()) throw std::runtime_error("Partition size mismatch");
                    for (auto [key, block] : expected)
                        if (partition.at(key)!=block) throw std::runtime_error("Partition mismatch");
                    if (repeat>=0) out<<17<<','<<d<<",partition,"<<repeat<<','<<elapsed<<','<<count<<'\n';
                }
            }
            std::size_t tables; input>>tables;
            for (std::size_t t=0;t<tables;++t) {
                std::string name; std::size_t rows,cols,take;
                input>>name>>rows>>cols>>take;
                TableSample full; full.population=rows; full.weights.assign(rows,1.);
                for (std::size_t c=0;c<cols;++c) {
                    std::string column,type; input>>column>>type;
                    const auto base=(directory/(name+"_"+column)).string();
                    Column values;
                    if (type=="I") values.values=binary<Key>(base+".bin",rows);
                    else values.values=binary<double>(base+".bin",rows);
                    const auto valid=binary<unsigned char>(base+".valid",rows);
                    values.valid.assign(valid.begin(),valid.end());
                    full.columns.emplace(column,std::move(values));
                }
                auto selected=binary<std::uint64_t>((directory/(name+"_selected.bin")).string(),take);
                auto weights=binary<double>((directory/(name+"_weights.bin")).string(),take);
                auto strata=binary<Key>((directory/(name+"_strata.bin")).string(),rows);
                for (int repeat=-1;repeat<7;++repeat) {
                    auto start=Clock::now();
                    TableSample sample; sample.population=rows; sample.weights=weights;
                    for (const auto& [column,values]:full.columns) {
                        Column target;
                        std::visit([&](const auto& source){
                            std::decay_t<decltype(source)> result;
                            for (auto index:selected) result.push_back(source[index]);
                            target.values=std::move(result);
                        },values.values);
                        for (auto index:selected) target.valid.push_back(values.valid[index]);
                        sample.columns.emplace(column,std::move(target));
                    }
                    auto elapsed=seconds(start);
                    if (repeat>=0) out<<17<<','<<t<<",fixed_row_gather,"<<repeat<<','<<elapsed<<','<<sample.weights.size()<<'\n';
                    start=Clock::now();
                    sample.validate();
                    const auto validation=seconds(start);
                    if (repeat>=0) out<<17<<','<<t<<",sample_validation,"<<repeat<<','<<validation<<",0\n";
                    if (repeat==-1) {
                        const auto& reference=fixed_reference.tables.at(name);
                        if (sample.weights!=reference.weights) throw std::runtime_error("Gathered weights mismatch");
                        for (const auto& [column,values]:reference.columns) {
                            const auto& actual=sample.columns.at(column);
                            if (actual.valid!=values.valid) throw std::runtime_error("Gathered validity mismatch");
                            for (std::size_t row=0;row<values.size();++row)
                                if (values.valid[row] && actual.number(row)!=values.number(row))
                                    throw std::runtime_error("Gathered value mismatch");
                        }
                    }
                    start=Clock::now();
                    auto native=SampleBuilder{}.build(full,{SamplingStrategy::Stratified,8192,17},strata);
                    elapsed=seconds(start);
                    if (repeat>=0) out<<17<<','<<t<<",native_sampling_different_rows,"<<repeat<<','<<elapsed<<','<<native.weights.size()<<'\n';
                }
            }
        }
        if (!out) throw std::runtime_error("Output failed");
    } catch(const std::exception& error) {std::cerr<<error.what()<<'\n';return 1;}
}

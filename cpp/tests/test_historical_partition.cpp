#include "cardest/historical_partition.hpp"
#include <algorithm>
#include "cardest/preprocessor.hpp"
#include <cmath>
#include <iostream>
#include <numeric>
#include <random>
#include <stdexcept>
using namespace cardest;
void check(bool value,const char *message) {if(!value) throw std::runtime_error(message);}
long double sse(const PartitionMap &map,const std::vector<std::uint64_t> &f) {
    std::vector<long double> s(map.block_sizes.size()),q(s.size());
    for(std::size_t i=0;i<f.size();++i) {s[map.labels[i]]+=f[i];q[map.labels[i]]+=static_cast<long double>(f[i])*f[i];}
    long double result=0;
    for(std::size_t b=0;b<s.size();++b) result+=q[b]-s[b]*s[b]/map.block_sizes[b];
    return result;
}
int main() {
    try {
        std::mt19937 rng(123);
        for(int trial=0;trial<100;++trial) {
            const auto n=std::size_t(2+rng()%12),k=std::size_t(1+rng()%n);
            std::vector<Key> keys(n);std::iota(keys.begin(),keys.end(),9007199254740993LL);
            std::vector<std::uint64_t> f(n);for(auto &v:f) v=1+rng()%20;
            auto result=fit_historical_partition(keys,f,{}, {},"serial_voptimal",k);
            std::vector<long double> sorted(f.begin(),f.end());std::sort(sorted.begin(),sorted.end());
            // Independent quadratic DP oracle, allowing cuts inside ties.
            std::vector<std::vector<long double>> dp(k+1,std::vector<long double>(n+1,1e100L));dp[0][0]=0;
            for(std::size_t b=1;b<=k;++b) for(std::size_t end=b;end<=n;++end) {
                long double sum=0,squares=0;
                for(auto begin=end;begin>0;) {--begin;auto v=sorted[begin];sum+=v;squares+=v*v;
                    dp[b][end]=std::min(dp[b][end],dp[b-1][begin]+squares-sum*sum/(end-begin));}
            }
            check(std::abs(sse(result,f)-dp[k][n])<1e-8,"V-optimal differs from exhaustive DP");
            check(result.block_sizes.size()==k,"V-optimal failed exact block budget");
            auto end=fit_historical_partition(keys,f,{}, {},"end_biased",k);
            check(end.block_sizes.size()==k,"End-biased budget");
            check(sse(end,f)+1e-8>=sse(result,f),"End-biased beats global optimum");
        }
        const std::vector<std::string> names={"serial_voptimal","end_biased","compressed","maxdiff","characteristic_sets","sumrdf_typed","factorjoin_greedy","mhist_profile","stholes_profile"};
        std::vector<Key> keys(150);std::iota(keys.begin(),keys.end(),-60);
        std::vector<std::uint64_t> f(keys.size());
        Matrix d{keys.size(),3,std::vector<double>(keys.size()*3)},p{keys.size(),8,std::vector<double>(keys.size()*8)};
        for(std::size_t i=0;i<keys.size();++i) {
            f[i]=1+i%13;
            for(std::size_t j=0;j<d.cols;++j) d(i,j)=(i+j)%5;
            for(std::size_t j=0;j<p.cols;++j) p(i,j)=(i*(j+1))%17;
        }
        for(const auto &name:names) {
            auto result=fit_historical_partition(keys,f,d,p,name,16);
            result.validate();check(result.block_sizes.size()<=16,"Block cap exceeded");
            check(result.labels==fit_historical_partition(keys,f,d,p,name,16).labels,"Non-deterministic partition");
            auto empty=fit_historical_partition({}, {},{}, {},name,16);check(empty.keys.empty(),"Empty domain");
        }
        auto cs=fit_historical_partition(keys,f,d,p,"characteristic_sets",16);
        for(std::size_t i=0;i<keys.size();++i) for(std::size_t j=0;j<keys.size();++j) {
            bool same=true;for(std::size_t c=0;c<d.cols;++c) same&=(d(i,c)>0)==(d(j,c)>0);
            check((cs.labels[i]==cs.labels[j])==same,"Characteristic-set semantics");
        }
        // Same uniform rows/weights under every partition; a genuine interface
        // control, not a test that merely duplicates the partition algorithm.
        TableSample table;table.population=150;table.weights.assign(150,1.);
        table.columns["id"]={keys,std::vector<bool>(150,true)};
        table.columns["a"]={std::vector<Key>(keys.rbegin(),keys.rend()),std::vector<bool>(150,true)};
        std::map<std::string,TableSample> source{{"R",table}};
        DomainColumns domains{{"x",{{"R","id"}}}};
        PreprocessingConfig config;config.context=SamplingContext::Uniform;config.rows_per_table=30;config.spectral.blocks=16;config.collect_sampling_audit=true;
        std::vector<std::size_t> sample;
        for(const auto &name:names) {
            config.historical_partition=name;
            auto result=Preprocessor{}.build(source,domains,config);
            if(sample.empty()) sample=result.sampled_rows.at("R");
            check(sample==result.sampled_rows.at("R"),"Uniform sample changed with partition");
        }
        std::cout<<"Historical partition oracle and integration tests passed\n";
    } catch(const std::exception &e) {std::cerr<<e.what()<<'\n';return 1;}
}

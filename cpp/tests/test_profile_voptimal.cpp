#include "cardest/profile_voptimal.hpp"
#include "cardest/historical_partition.hpp"
#include <algorithm>
#include <cmath>
#include <functional>
#include <iostream>
#include <numeric>
#include <random>
#include <stdexcept>
using namespace cardest;
void check(bool b) {if(!b) throw std::runtime_error("Profile V-optimal test failed");}
double objective(const Matrix &x,const std::vector<std::uint32_t> &labels) {
    double result=0;
    for(std::uint32_t b=0;b<=*std::max_element(labels.begin(),labels.end());++b) {
        std::vector<double> mean(x.cols);std::size_t n=0;
        for(std::size_t i=0;i<x.rows;++i) if(labels[i]==b) {++n;for(std::size_t j=0;j<x.cols;++j) mean[j]+=x(i,j);}
        for(auto &v:mean) v/=n;
        for(std::size_t i=0;i<x.rows;++i) if(labels[i]==b) for(std::size_t j=0;j<x.cols;++j) result+=std::pow(x(i,j)-mean[j],2);
    }
    return result;
}
int main() {try {
    std::mt19937 rng(74);
    for(int t=0;t<80;++t) {
        const std::size_t n=3+rng()%6,k=1+rng()%n;
        Matrix x{n,3,std::vector<double>(n*3)};for(auto &v:x.values) v=int(rng()%19)-9;
        std::vector<std::size_t> order(n);std::iota(order.begin(),order.end(),0);std::shuffle(order.begin(),order.end(),rng);
        std::vector<std::uint32_t> labels(n);double best=1e100;
        std::function<void(std::size_t,std::size_t)> enumerate=[&](auto start,auto b) {
            if(b==k) {if(start==n) best=std::min(best,objective(x,labels));return;}
            for(auto end=start+1;end<=n-(k-b-1);++end) {
                for(auto p=start;p<end;++p) labels[order[p]]=b;
                enumerate(end,b+1);
            }
        };enumerate(0,0);
        check(std::abs(objective(x,vector_voptimal(x,order,k))-best)<1e-8);
    }
    // Equal pooled degrees alternate in key order: PCA must recover role groups.
    Matrix d{8,2,{10,0,0,10,10,0,0,10,10,0,0,10,10,0,0,10}};
    Matrix p{8,2,{1,0,0,1,1,0,0,1,1,0,0,1,1,0,0,1}};
    std::vector<std::uint64_t> f(8,10);
    auto labels=fit_profile_voptimal(d,p,f,2,false,true);
    for(int i=0;i<8;++i) check((labels[i]==labels[0])==(i%2==0));
    d.values.assign(16,1.);
    labels=fit_profile_voptimal(d,p,f,2,true,true);
    for(int i=0;i<8;++i) check((labels[i]==labels[0])==(i%2==0));
    Matrix big{1200,2,std::vector<double>(2400)};
    std::vector<std::size_t> order(1200);std::iota(order.begin(),order.end(),0);
    for(int i=0;i<1200;++i) {big(i,0)=i%17;big(i,1)=i%7;}
    labels=vector_voptimal(big,order,64);
    check(*std::max_element(labels.begin(),labels.end())==63);
    order[1]=order[0];bool rejected=false;
    try {vector_voptimal(big,order,4);} catch(const std::invalid_argument &) {rejected=true;}check(rejected);
    std::vector<Key> keys(8);std::iota(keys.begin(),keys.end(),0);
    for(auto name:{"voptimal_degrees","voptimal_degrees_pc1","voptimal_profiles","voptimal_profiles_pc1"}) {
        auto map=fit_historical_partition(keys,f,d,p,name,2);map.validate();check(map.block_sizes.size()==2);
    }
    std::cout<<"Vector SSE exhaustive oracle and PCA tests passed\n";
} catch(const std::exception &e) {std::cerr<<e.what()<<'\n';return 1;}}

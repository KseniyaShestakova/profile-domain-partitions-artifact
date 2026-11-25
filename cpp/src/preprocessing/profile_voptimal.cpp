#include "cardest/profile_voptimal.hpp"
#include "cardest/numerics.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <stdexcept>

namespace cardest {
namespace {
void check_matrix(const Matrix &x, bool nonnegative) {
    if (!x.rows || !x.cols || x.cols > std::numeric_limits<std::size_t>::max()/x.rows ||
        x.values.size()!=x.rows*x.cols)
        throw std::invalid_argument("Invalid V-optimal feature matrix");
    for (auto v:x.values)
        if (!std::isfinite(v) || (nonnegative && v<0))
            throw std::invalid_argument("Invalid V-optimal feature value");
}
std::vector<std::size_t> candidate_cuts(const Matrix &x, std::span<const std::size_t> order,
                                       std::size_t max_atoms) {
    const auto n=x.rows;
    if (n<=max_atoms) {
        std::vector<std::size_t> all(n+1);
        std::iota(all.begin(),all.end(),0);
        return all;
    }
    std::vector<bool> selected(n+1);
    selected[0]=selected[n]=true;
    const auto uniform=(max_atoms-1)/2;
    std::vector<std::size_t> cuts{0,n};
    for(std::size_t i=1;i<=uniform;++i) {
        const auto cut=i*n/(uniform+1);
        selected[cut]=true;cuts.push_back(cut);
    }
    std::vector<std::pair<double,std::size_t>> gaps;
    gaps.reserve(n-1-uniform);
    for(std::size_t i=1;i<n;++i) if(!selected[i]) {
        double distance=0;
        for(std::size_t j=0;j<x.cols;++j) {
            const auto delta=x(order[i],j)-x(order[i-1],j);
            distance+=delta*delta;
        }
        gaps.emplace_back(distance,i);
    }
    const auto remaining=max_atoms+1-cuts.size();
    std::partial_sort(gaps.begin(),gaps.begin()+remaining,gaps.end(),[](auto a,auto b){
        return a.first!=b.first?a.first>b.first:a.second<b.second;
    });
    for(std::size_t i=0;i<remaining;++i) cuts.push_back(gaps[i].second);
    std::sort(cuts.begin(),cuts.end());
    return cuts;
}
std::vector<std::size_t> principal_order(const Matrix &x) {
    // Centering is essential here: uncentered PC1 can represent just the mean
    // of equal-frequency, opposing-degree profiles, losing their distinction.
    const auto d=x.cols,n=x.rows;
    std::vector<double> mean(d),gram(d*d),eigenvalues(d);
    for(std::size_t i=0;i<n;++i) for(std::size_t j=0;j<d;++j) mean[j]+=x(i,j)/n;
    numerics::multiply(true,false,d,d,n,1.,x.values.data(),d,x.values.data(),d,gram.data(),d);
    for(std::size_t i=0;i<d;++i) for(std::size_t j=0;j<d;++j)
        gram[i*d+j]-=n*mean[i]*mean[j];
    numerics::symmetric_eigen(gram,d,eigenvalues);
    auto pivot=std::size_t(0);
    for(std::size_t j=1;j<d;++j)
        if(std::abs(gram[(d-1)*d+j])>std::abs(gram[(d-1)*d+pivot])) pivot=j;
    const auto sign=gram[(d-1)*d+pivot]<0?-1.:1.;
    std::vector<double> scores(n);
    for(std::size_t i=0;i<n;++i) for(std::size_t j=0;j<d;++j)
        scores[i]+=(x(i,j)-mean[j])*gram[(d-1)*d+j]*sign;
    std::vector<std::size_t> order(n);
    std::iota(order.begin(),order.end(),0);
    std::stable_sort(order.begin(),order.end(),[&](auto a,auto b){return scores[a]<scores[b];});
    return order;
}
} // namespace

Matrix voptimal_features(const Matrix &d,const Matrix &p,bool profiles) {
    check_matrix(d,true);
    if(profiles) {check_matrix(p,true);if(p.rows!=d.rows) throw std::invalid_argument("Profile row mismatch");}
    const auto context=profiles?p.cols:0;
    Matrix x{d.rows,context+2*d.cols,std::vector<double>(d.rows*(context+2*d.cols))};
    if(profiles) for(std::size_t i=0;i<d.rows;++i) {
        double total=0;for(std::size_t j=0;j<p.cols;++j) total+=p(i,j);
        for(std::size_t j=0;j<p.cols;++j) x(i,j)=std::sqrt(p(i,j)/std::max(1.,total));
    }
    for(std::size_t j=0;j<d.cols;++j) {
        double logs=0,raw=0;
        for(std::size_t i=0;i<d.rows;++i) {auto l=std::log1p(d(i,j));logs+=l*l;raw+=d(i,j)*d(i,j);}
        const auto ls=std::max(1.,std::sqrt(logs/d.rows)),rs=std::max(1.,std::sqrt(raw/d.rows));
        for(std::size_t i=0;i<d.rows;++i) {
            x(i,context+j)=std::log1p(d(i,j))/ls;
            x(i,context+d.cols+j)=d(i,j)/rs;
        }
    }
    return x;
}

std::vector<std::uint32_t> vector_voptimal(const Matrix &x,std::span<const std::size_t> order,
                                          std::size_t k,std::size_t max_atoms) {
    check_matrix(x,false);
    if(order.size()!=x.rows || !k || !max_atoms || std::min(k,x.rows)>max_atoms)
        throw std::invalid_argument("Invalid vector V-optimal budget/order");
    std::vector<bool> seen(x.rows);
    for(auto i:order) {if(i>=x.rows || seen[i]) throw std::invalid_argument("Order is not a permutation");seen[i]=true;}
    k=std::min(k,x.rows);
    auto cuts=candidate_cuts(x,order,max_atoms);
    const auto m=cuts.size()-1,d=x.cols,width=m+1;
    std::vector<long double> sums(width*d),squares(width);
    for(std::size_t a=0;a<m;++a) {
        std::copy_n(sums.data()+a*d,d,sums.data()+(a+1)*d);squares[a+1]=squares[a];
        for(auto pos=cuts[a];pos<cuts[a+1];++pos) for(std::size_t j=0;j<d;++j) {
            const long double value=x(order[pos],j);
            sums[(a+1)*d+j]+=value;squares[a+1]+=value*value;
        }
    }
    // Multivariate costs along an arbitrary order need not be Monge. Exhaust
    // all candidate transitions; the 1-D divide-and-conquer shortcut is unsafe.
    std::vector<long double> cost(width*width);
    for(std::size_t a=0;a<m;++a) for(std::size_t b=a+1;b<=m;++b) {
        long double norm=0;
        for(std::size_t j=0;j<d;++j) {auto s=sums[b*d+j]-sums[a*d+j];norm+=s*s;}
        cost[a*width+b]=std::max(0.L,squares[b]-squares[a]-norm/(cuts[b]-cuts[a]));
    }
    constexpr auto inf=std::numeric_limits<long double>::infinity();
    std::vector<long double> prev(width,inf),next(width,inf);
    std::vector<std::size_t> back((k+1)*width);prev[0]=0;
    for(std::size_t c=1;c<=k;++c) {
        std::fill(next.begin(),next.end(),inf);
        for(std::size_t b=c;b<=m;++b) for(std::size_t a=c-1;a<b;++a) {
            const auto candidate=prev[a]+cost[a*width+b];
            if(candidate<next[b]) {next[b]=candidate;back[c*width+b]=a;}
        }
        prev.swap(next);
    }
    std::vector<std::uint32_t> labels(x.rows);
    auto end=m;
    for(auto c=k;c;--c) {
        auto begin=back[c*width+end];
        for(auto pos=cuts[begin];pos<cuts[end];++pos) labels[order[pos]]=c-1;
        end=begin;
    }
    return labels;
}

std::vector<std::uint32_t> fit_profile_voptimal(const Matrix &d,const Matrix &p,
                                               std::span<const std::uint64_t> f,
                                               std::size_t k,bool profiles,bool pca) {
    if(d.rows!=f.size()) throw std::invalid_argument("Frequency row mismatch");
    auto x=voptimal_features(d,p,profiles);
    std::vector<std::size_t> order(d.rows);
    std::iota(order.begin(),order.end(),0);
    if(pca) order=principal_order(x);
    else std::stable_sort(order.begin(),order.end(),[&](auto a,auto b){return f[a]<f[b];});
    return vector_voptimal(x,order,k);
}
} // namespace cardest

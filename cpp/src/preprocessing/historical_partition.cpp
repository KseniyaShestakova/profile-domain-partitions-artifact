#include "cardest/historical_partition.hpp"
#include "cardest/profile_voptimal.hpp"
#include <algorithm>
#include <cmath>
#include <functional>
#include <limits>
#include <map>
#include <numeric>
#include <random>
#include <stdexcept>

namespace cardest {
namespace {
using Ids = std::vector<std::size_t>;
using Labels = std::vector<std::uint32_t>;
constexpr auto inf = std::numeric_limits<long double>::infinity();

Ids ordered(std::span<const std::uint64_t> f) {
    Ids ids(f.size());
    std::iota(ids.begin(), ids.end(), 0);
    std::stable_sort(ids.begin(), ids.end(), [&](auto a, auto b) { return f[a] < f[b]; });
    return ids;
}
// Weighted 1-D k-means / V-optimal(F,F), exactly optimized on sorted distinct
// frequencies. Equal frequencies are compressed, not approximated. Squared
// error is Monge, permitting divide-and-conquer DP rather than quadratic DP.
Labels voptimal(const std::vector<double> &x, std::size_t k) {
    const auto requested=std::min(k,x.size());
    Ids order(x.size());
    std::iota(order.begin(), order.end(), 0);
    std::stable_sort(order.begin(), order.end(), [&](auto a, auto b) { return x[a] < x[b]; });
    std::vector<double> values;
    Ids weight, group(x.size());
    for (auto i : order) {
        if (values.empty() || values.back() != x[i]) {
            values.push_back(x[i]);
            weight.push_back(0);
        }
        group[i] = values.size() - 1;
        ++weight.back();
    }
    const auto m = values.size();
    k = std::min(k, m);
    std::vector<long double> w(m + 1), s(m + 1), q(m + 1);
    for (std::size_t i = 0; i < m; ++i) {
        const long double v = values[i];
        w[i+1] = w[i] + weight[i];
        s[i+1] = s[i] + weight[i] * v;
        q[i+1] = q[i] + weight[i] * v * v;
    }
    auto cost = [&](std::size_t a, std::size_t b) {
        const auto sum = s[b] - s[a];
        return std::max(0.L, q[b] - q[a] - sum * sum / (w[b] - w[a]));
    };
    std::vector<long double> prev(m + 1, inf), next(m + 1, inf);
    std::vector<Ids> cuts(k + 1, Ids(m + 1));
    prev[0] = 0;
    for (std::size_t c = 1; c <= k; ++c) {
        std::fill(next.begin(), next.end(), inf);
        std::function<void(std::size_t,std::size_t,std::size_t,std::size_t)> solve;
        solve = [&](auto l, auto r, auto low, auto high) {
            if (l > r) return;
            const auto mid = (l+r)/2;
            auto best = low;
            for (auto a = low; a <= std::min(high, mid-1); ++a) {
                const auto candidate = prev[a] + cost(a, mid);
                if (candidate < next[mid]) { next[mid] = candidate; best = a; }
            }
            cuts[c][mid] = best;
            if (mid > l) solve(l, mid-1, low, best);
            if (mid < r) solve(mid+1, r, best, high);
        };
        solve(c, m, c-1, m-1);
        prev.swap(next);
    }
    Labels by_group(m), labels(x.size());
    auto end = m;
    for (auto c = k; c; --c) {
        const auto begin = cuts[c][end];
        std::fill(by_group.begin()+begin, by_group.begin()+end, c-1);
        end = begin;
    }
    for (std::size_t i = 0; i < x.size(); ++i) labels[i] = by_group[group[i]];
    // When distinct frequencies are fewer than K, split equal-frequency ties
    // deterministically. This still attains zero SSE and uses the same budget.
    for(auto count=k;count<requested;++count) {
        Ids sizes(count);
        for(auto b:labels) ++sizes[b];
        auto chosen=std::max_element(sizes.begin(),sizes.end())-sizes.begin();
        auto remain=sizes[chosen]/2;
        for(auto &b:labels) if(b==chosen && remain) {b=count;--remain;}
    }
    return labels;
}

Labels univariate(std::span<const std::uint64_t> f, std::string_view name, std::size_t k) {
    const auto n = f.size();
    const auto ids = ordered(f);
    Labels labels(n);
    if (name == "serial_voptimal") return voptimal(std::vector<double>(f.begin(),f.end()), k);
    if (name == "maxdiff") {
        Ids boundaries(n-1);
        std::iota(boundaries.begin(), boundaries.end(), 1);
        std::stable_sort(boundaries.begin(), boundaries.end(), [&](auto a, auto b) {
            return f[ids[a]] - f[ids[a-1]] > f[ids[b]] - f[ids[b-1]];
        });
        boundaries.resize(k-1);
        std::sort(boundaries.begin(),boundaries.end());
        std::size_t b = 0;
        for (std::size_t i=0; i<n; ++i) {
            if (b < boundaries.size() && i == boundaries[b]) ++b;
            labels[ids[i]] = b;
        }
        return labels;
    }
    if (name == "end_biased") {
        // Enumerate all allocations of K-1 singleton buckets to the two ends
        // of frequency order; minimize SSE of the sole remaining bucket.
        std::vector<long double> s(n+1), q(n+1);
        for (std::size_t i=0; i<n; ++i) {
            const long double v=f[ids[i]];
            s[i+1]=s[i]+v; q[i+1]=q[i]+v*v;
        }
        long double best=inf;
        std::size_t low=0;
        for (std::size_t a=0; a<k; ++a) {
            auto b=n-(k-1-a);
            auto sum=s[b]-s[a];
            auto error=std::max(0.L,q[b]-q[a]-sum*sum/(b-a));
            if (error<best) {best=error;low=a;}
        }
        auto end=n-(k-1-low);
        for (std::size_t i=0; i<n; ++i)
            labels[ids[i]]=i<low ? i : (i<end ? low : low+1+i-end);
        return labels;
    }
    // Compressed(F,F): isolate high-frequency values exceeding total/K;
    // equi-sum partition the frequency-ordered tail, without splitting keys.
    long double total=std::accumulate(f.begin(),f.end(),0.L);
    std::size_t head=0;
    while (head<k-1 && f[ids[n-1-head]]>total/k) ++head;
    const auto tail=n-head, groups=k-head;
    long double remaining=0;
    for (std::size_t i=0; i<tail; ++i) remaining+=f[ids[i]];
    std::size_t b=0;
    long double mass=0;
    for (std::size_t i=0; i<tail; ++i) {
        labels[ids[i]]=b; mass+=f[ids[i]];
        if (b+1<groups && (mass>=remaining/(groups-b) || tail-i-1==groups-b-1)) {
            remaining-=mass; mass=0; ++b;
        }
    }
    for (std::size_t i=tail; i<n; ++i) labels[ids[i]]=groups+i-tail;
    return labels;
}

Labels signature_partition(const Matrix &d, std::size_t budget, bool typed) {
    // Characteristic sets use role presence. Typed summaries additionally use
    // per-role positive-degree rank bins. Try 8,4,2,1 bins against the cap.
    for (std::size_t bins = typed ? 8 : 1;; bins = std::max(std::size_t(1),bins/2)) {
        std::vector<Labels> codes(d.cols, Labels(d.rows));
        for (std::size_t j=0;j<d.cols;++j) {
            Ids ids;
            for (std::size_t i=0;i<d.rows;++i) if(d(i,j)>0) ids.push_back(i);
            std::stable_sort(ids.begin(),ids.end(),[&](auto a,auto b){return d(a,j)<d(b,j);});
            const auto width = std::max(std::size_t(1),(ids.size()+bins-1)/bins);
            for(std::size_t p=0;p<ids.size();++p) codes[j][ids[p]]=1+p/width;
        }
        std::map<Labels,std::uint32_t> signatures;
        Labels result(d.rows);
        for(std::size_t i=0;i<d.rows;++i) {
            Labels signature;
            for(std::size_t j=0;j<d.cols;++j) signature.push_back(typed?codes[j][i]:std::uint32_t(d(i,j)>0));
            auto [it,inserted]=signatures.try_emplace(signature,signatures.size());
            (void)inserted;
            result[i]=it->second;
        }
        if(signatures.size()<=budget) return result;
        if(bins==1) throw std::runtime_error("Role-presence signatures exceed block budget; no unreported merging");
    }
}

Labels factorjoin(const Matrix &d, std::size_t k) {
    Ids roles(d.cols); std::iota(roles.begin(),roles.end(),0);
    std::stable_sort(roles.begin(),roles.end(),[&](auto a,auto b){
        std::size_t na=0,nb=0;
        for(std::size_t i=0;i<d.rows;++i) {na+=d(i,a)>0; nb+=d(i,b)>0;}
        return na>nb;
    });
    std::vector<double> x(d.rows);
    for(std::size_t i=0;i<d.rows;++i) x[i]=d(i,roles[0]);
    auto labels=voptimal(x,std::max(std::size_t(1),k/2));
    std::size_t remaining=k-std::size_t(*std::max_element(labels.begin(),labels.end())+1);
    for(std::size_t r=1;r<roles.size() && remaining;++r) {
        std::map<std::uint32_t,Ids> members;
        for(std::size_t i=0;i<d.rows;++i) members[labels[i]].push_back(i);
        std::vector<std::pair<long double,std::uint32_t>> ranked;
        for(auto &[b,ids]:members) {
            long double s=0,q=0;
            for(auto i:ids) {auto v=d(i,roles[r]);s+=v;q+=v*v;}
            ranked.emplace_back(std::max(0.L,q/ids.size()-(s/ids.size())*(s/ids.size())),b);
        }
        std::stable_sort(ranked.begin(),ranked.end(),[](auto a,auto b){return a.first>b.first;});
        auto take=std::max(std::size_t(1),remaining/2), splits=std::size_t(0);
        auto next=*std::max_element(labels.begin(),labels.end())+1;
        for(auto [variance,b]:ranked) {
            if(splits==take || variance<=0) break;
            const auto &ids=members.at(b);
            std::vector<double> values;
            for(auto i:ids) values.push_back(d(i,roles[r]));
            auto halves=voptimal(values,2);
            if(*std::max_element(halves.begin(),halves.end())==0) continue;
            for(std::size_t i=0;i<ids.size();++i) if(halves[i]) labels[ids[i]]=next;
            ++next; ++splits;
        }
        remaining-=splits;
    }
    return labels;
}

// Domain-key feature-space adaptation shared by MHIST and STHoles. Counts are
// log1p transformed and individually scaled to [0,1]. No benchmark predicates
// or true answers enter this representation or either fitting algorithm.
struct FeatureSpace {
    const Matrix &d, &p;
    Matrix fit;
    std::vector<double> scales;
    double value(std::size_t i,std::size_t j) const {
        return std::log1p(j<d.cols?d(i,j):p(i,j-d.cols))/scales[j];
    }
};
FeatureSpace coordinates(const Matrix &d, const Matrix &p) {
    auto n=std::min(d.rows,std::size_t(32768)),width=d.cols+p.cols;
    FeatureSpace space{d,p,{n,width,std::vector<double>(n*width)},std::vector<double>(width)};
    for(std::size_t j=0;j<width;++j) {
        double maximum=0;
        for(std::size_t i=0;i<d.rows;++i) maximum=std::max(maximum,j<d.cols?d(i,j):p(i,j-d.cols));
        space.scales[j]=std::max(std::log1p(maximum),1.);
        for(std::size_t i=0;i<n;++i) space.fit(i,j)=space.value(i*d.rows/n,j);
    }
    return space;
}

struct Split { double score=-1, threshold=0; std::size_t axis=0; };
using Projection = std::vector<std::pair<double,std::size_t>>;
using Projections = std::vector<Projection>;
Split maxdiff_split(const Projections &projections) {
    Split best;
    if(projections.empty() || projections[0].size()<2) return best;
    for(std::size_t j=0;j<projections.size();++j) {
        // MHIST MaxDiff(V,F): source parameter is the projected frequency
        // (number of domain keys at each distinct feature coordinate).
        std::vector<std::pair<double,std::size_t>> counts;
        for(auto [value,id]:projections[j]) {
            (void)id;
            if(counts.empty() || counts.back().first!=value) counts.emplace_back(value,0);
            ++counts.back().second;
        }
        for(std::size_t v=1;v<counts.size();++v) {
            double score=std::abs(double(counts[v].second)-double(counts[v-1].second));
            if(score>best.score) best={score,counts[v-1].first,j};
        }
    }
    return best;
}
Labels mhist(const FeatureSpace &space,std::size_t k) {
    const auto &x=space.fit;
    struct Node {Split split; std::size_t left=0,right=0,bucket=0;};
    std::vector<Node> nodes(1);
    Ids leaves{0};
    std::vector<Projections> buckets(1,Projections(x.cols));
    // Sorting each coordinate once is sufficient: partitioning a sorted
    // projection by membership preserves its order and the exact MaxDiff rule.
    for(std::size_t j=0;j<x.cols;++j) {
        auto &projection=buckets[0][j];projection.reserve(x.rows);
        for(std::size_t i=0;i<x.rows;++i) projection.emplace_back(x(i,j),i);
        std::stable_sort(projection.begin(),projection.end(),[](auto a,auto b){return a.first<b.first;});
    }
    std::vector<Split> splits{maxdiff_split(buckets[0])};
    while(buckets.size()<k) {
        std::size_t chosen=0;
        for(std::size_t b=1;b<splits.size();++b) if(splits[b].score>splits[chosen].score) chosen=b;
        const auto split=splits[chosen];
        if(split.score<0) break;
        Projections left(x.cols),right(x.cols);
        for(std::size_t j=0;j<x.cols;++j) for(auto point:buckets[chosen][j])
            (x(point.second,split.axis)<=split.threshold?left[j]:right[j]).push_back(point);
        if(left[0].empty() || right[0].empty()) throw std::logic_error("Invalid MHIST split");
        const auto node=leaves[chosen],l=nodes.size(),r=l+1;
        nodes[node]={split,l,r,0};
        nodes.push_back({{},0,0,chosen}); nodes.push_back({{},0,0,buckets.size()});
        leaves[chosen]=l; leaves.push_back(r);
        buckets[chosen]=std::move(left); buckets.push_back(std::move(right));
        splits[chosen]=maxdiff_split(buckets[chosen]); splits.push_back(maxdiff_split(buckets.back()));
    }
    Labels labels(space.d.rows);
    for(std::size_t i=0;i<labels.size();++i) {
        std::size_t node=0;
        while(nodes[node].left) {
            const auto &s=nodes[node].split;
            node=space.value(i,s.axis)<=s.threshold?nodes[node].left:nodes[node].right;
        }
        labels[i]=nodes[node].bucket;
    }
    return labels;
}

struct Hole {
    std::vector<double> lo,hi;
    std::size_t parent=0;
    bool alive=true;
    Ids axes;
};
bool contains(const Hole &a,const Hole &b) {
    for(std::size_t j=0;j<a.lo.size();++j) if(a.lo[j]>b.lo[j] || a.hi[j]<b.hi[j]) return false;
    return true;
}
bool inside(const Matrix &x,std::size_t i,const Hole &h) {
    for(auto j:h.axes) if(x(i,j)<h.lo[j] || x(i,j)>h.hi[j]) return false;
    return true;
}
bool overlaps(const Hole &a,const Hole &b) {
    for(std::size_t j=0;j<a.lo.size();++j) if(a.hi[j]<b.lo[j] || b.hi[j]<a.lo[j]) return false;
    return true;
}
long double volume(const Hole &h) {
    long double v=1;
    for(std::size_t j=0;j<h.lo.size();++j) v*=std::max(0.,h.hi[j]-h.lo[j]);
    return v;
}
Labels stholes(const FeatureSpace &space,std::size_t k,std::uint64_t seed) {
    const auto &x=space.fit;
    // STHoles-style domain-profile adapter: exact feedback on synthetic 1/2-D
    // windows; drill nested holes, and merge parent/child pairs by the L1
    // density-change penalty. Partial-overlap candidates are skipped, not
    // silently treated as disjoint. See protocol for deviations from STHoles.
    std::vector<Hole> holes{{std::vector<double>(x.cols,0.),std::vector<double>(x.cols,1.),0,true,{}}};
    Labels labels(x.rows,0);
    std::mt19937_64 random(seed);
    Ids active;
    for(std::size_t j=0;j<x.cols;++j) {
        double lo=1,hi=0;
        for(std::size_t i=0;i<x.rows;++i) {lo=std::min(lo,x(i,j));hi=std::max(hi,x(i,j));}
        if(lo<hi) active.push_back(j);
    }
    if(active.empty()) return Labels(space.d.rows,0);
    // Fix the training window count and PRNG before viewing evaluation queries.
    for(std::size_t iteration=0;iteration<4*k;++iteration) {
        const auto pivot=random()%x.rows;
        const auto parent=std::size_t(labels[pivot]);
        Hole candidate=holes[parent];
        Ids members;
        for(std::size_t i=0;i<x.rows;++i) if(labels[i]==parent) members.push_back(i);
        if(members.size()<2) continue;
        for(std::size_t dim=0;dim<1+iteration%2;++dim) {
            // Cut between observed values and clip to the pivot bucket. This
            // avoids empty windows from the mostly-zero sparse coordinates.
            for(std::size_t attempt=0;attempt<8;++attempt) {
                auto j=active[random()%active.size()];
                std::vector<double> values;
                for(auto i:members) values.push_back(x(i,j));
                std::sort(values.begin(),values.end());
                values.erase(std::unique(values.begin(),values.end()),values.end());
                if(values.size()<2) continue;
                auto gap=std::size_t(random()%(values.size()-1));
                auto threshold=values[gap]+(values[gap+1]-values[gap])/2;
                if(std::find(candidate.axes.begin(),candidate.axes.end(),j)==candidate.axes.end()) candidate.axes.push_back(j);
                if(x(pivot,j)<=threshold) candidate.hi[j]=std::min(candidate.hi[j],threshold);
                else candidate.lo[j]=std::max(candidate.lo[j],std::nextafter(threshold,1.));
                break;
            }
        }
        if(contains(candidate,holes[parent])) continue;
        candidate.parent=parent;
        bool invalid=false;
        for(std::size_t h=1;h<holes.size();++h) if(holes[h].alive && holes[h].parent==parent && overlaps(holes[h],candidate) && !contains(candidate,holes[h])) invalid=true;
        if(invalid || volume(candidate)<=0) continue;
        std::size_t count=0,outside=0;
        for(std::size_t i=0;i<x.rows;++i) if(labels[i]==parent) {if(inside(x,i,candidate)) ++count; else ++outside;}
        if(!count || !outside) continue;
        const auto id=holes.size();
        for(std::size_t h=1;h<id;++h) if(holes[h].alive && holes[h].parent==parent && contains(candidate,holes[h])) holes[h].parent=id;
        holes.push_back(std::move(candidate));
        for(std::size_t i=0;i<x.rows;++i) if(labels[i]==parent && inside(x,i,holes.back())) labels[i]=id;
        std::size_t alive=0;
        for(const auto &h:holes) alive+=h.alive;
        if(alive>k) {
            std::vector<std::size_t> counts(holes.size());
            std::vector<long double> volumes(holes.size());
            for(auto b:labels) ++counts[b];
            for(std::size_t h=0;h<holes.size();++h) if(holes[h].alive) volumes[h]=volume(holes[h]);
            for(std::size_t h=1;h<holes.size();++h) if(holes[h].alive) volumes[holes[h].parent]-=volume(holes[h]);
            long double best=inf;
            std::size_t merge=id;
            for(std::size_t h=1;h<holes.size();++h) if(holes[h].alive) {
                auto p=holes[h].parent;
                const auto va=std::max(volumes[h],1e-30L),vb=std::max(volumes[p],1e-30L);
                const auto density=(counts[h]+counts[p])/(va+vb);
                const auto penalty=std::abs(counts[h]-density*va)+std::abs(counts[p]-density*vb);
                if(penalty<best) {best=penalty;merge=h;}
            }
            auto p=holes[merge].parent;
            for(std::size_t h=1;h<holes.size();++h) if(holes[h].alive && holes[h].parent==merge) holes[h].parent=p;
            holes[merge].alive=false;
            for(auto &label:labels) if(label==merge) label=p;
        }
    }
    // Smallest containing live rectangle is the deepest bucket. No per-key
    // training or traversal across all profile dimensions is needed here.
    Ids live;
    for(std::size_t h=1;h<holes.size();++h) if(holes[h].alive) live.push_back(h);
    std::stable_sort(live.begin(),live.end(),[&](auto a,auto b){return volume(holes[a])<volume(holes[b]);});
    Labels full(space.d.rows,0);
    for(std::size_t i=0;i<full.size();++i) for(auto h:live) {
        bool match=true;
        for(auto j:holes[h].axes) {
            auto v=space.value(i,j);
            if(v<holes[h].lo[j] || v>holes[h].hi[j]) {match=false;break;}
        }
        if(match) {full[i]=h;break;}
    }
    return full;
}
} // namespace

bool historical_partition(std::string_view name) {
    return name=="voptimal_degrees" || name=="voptimal_degrees_pc1" || name=="voptimal_profiles" || name=="voptimal_profiles_pc1" || name=="serial_voptimal" || name=="end_biased" || name=="compressed" || name=="maxdiff" || name=="characteristic_sets" || name=="sumrdf_typed" || name=="factorjoin_greedy" || name=="mhist_profile" || name=="stholes_profile";
}
bool historical_needs_profiles(std::string_view name) {return name=="voptimal_profiles" || name=="voptimal_profiles_pc1" || name=="mhist_profile" || name=="stholes_profile";}
PartitionMap fit_historical_partition(std::span<const Key> keys,std::span<const std::uint64_t> f,
                                     const Matrix &d,const Matrix &p,std::string_view name,
                                     std::size_t k,std::uint64_t seed) {
    if(!historical_partition(name) || !k || keys.size()!=f.size()) throw std::invalid_argument("Invalid historical partition input");
    PartitionMap result;
    result.keys.assign(keys.begin(),keys.end());
    if(keys.empty()) return result;
    k=std::min(k,keys.size());
    if(name=="characteristic_sets" || name=="sumrdf_typed" || name=="factorjoin_greedy" || historical_needs_profiles(name)) {
        if(d.rows!=keys.size() || !d.cols || d.values.size()!=d.rows*d.cols || p.values.size()!=p.rows*p.cols || (p.cols && p.rows!=d.rows)) throw std::invalid_argument("Invalid feature matrix");
        for(double v:d.values) if(!std::isfinite(v)||v<0) throw std::invalid_argument("Invalid degree");
        for(double v:p.values) if(!std::isfinite(v)||v<0) throw std::invalid_argument("Invalid profile count");
    }
    if(name.starts_with("voptimal_")) result.labels=fit_profile_voptimal(d,p,f,k,historical_needs_profiles(name),name.ends_with("_pc1"));
    else if(name=="characteristic_sets" || name=="sumrdf_typed") result.labels=signature_partition(d,k,name=="sumrdf_typed");
    else if(name=="factorjoin_greedy") result.labels=factorjoin(d,k);
    else if(historical_needs_profiles(name)) {
        auto x=coordinates(d,p);
        result.labels=name=="mhist_profile"?mhist(x,k):stholes(x,k,seed);
    } else result.labels=univariate(f,name,k);
    compress_codes(result.labels);
    result.block_sizes.assign(*std::max_element(result.labels.begin(),result.labels.end())+1,0);
    for(auto b:result.labels) ++result.block_sizes[b];
    if(result.block_sizes.size()>k) throw std::logic_error("Historical partition exceeded budget");
    result.validate();
    return result;
}
} // namespace cardest

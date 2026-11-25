#include "cardest/conditional_counts.hpp"
#include "cardest/synopsis_io.hpp"
#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <fstream>
#include <limits>
#include <numeric>
#include <set>
#include <unordered_map>

namespace cardest {
namespace {
constexpr Key null_value = std::numeric_limits<Key>::min();
struct TupleHash {
    std::size_t operator()(const std::vector<Key> &v) const {
        std::size_t h = 0;
        for (auto x : v) h ^= std::hash<Key>{}(x) + 0x9e3779b9 + (h<<6) + (h>>2);
        return h;
    }
};
bool matches(Key value, const Predicate &p) {
    if (value == null_value) return false;
    const int order = compare_key_literal(value, p.value);
    switch (p.comparison) {
        case Comparison::Equal: return order == 0;
        case Comparison::NotEqual: return order != 0;
        case Comparison::Less: return order < 0;
        case Comparison::LessEqual: return order <= 0;
        case Comparison::Greater: return order > 0;
        case Comparison::GreaterEqual: return order >= 0;
    }
    throw std::invalid_argument("Unknown comparison");
}
template<class T> void write(std::ostream &out, const T &v) {
    auto bytes=std::bit_cast<std::array<char,sizeof(T)>>(v);
    if constexpr (std::endian::native!=std::endian::little) std::reverse(bytes.begin(),bytes.end());
    out.write(bytes.data(),bytes.size());
}
template<class T> T read(std::istream &in) {
    std::array<char,sizeof(T)> bytes;
    if (!in.read(bytes.data(),bytes.size())) throw std::runtime_error("Truncated conditional counts");
    if constexpr (std::endian::native!=std::endian::little) std::reverse(bytes.begin(),bytes.end());
    return std::bit_cast<T>(bytes);
}
template<class T> void put(std::ostream &out, const std::vector<T> &v) {
    write(out,std::uint64_t(v.size()));
    if constexpr (std::endian::native==std::endian::little)
        out.write(reinterpret_cast<const char*>(v.data()),v.size()*sizeof(T));
    else for (auto x:v) write(out,x);
}
template<class T> std::vector<T> get(std::istream &in) {
    auto n=read<std::uint64_t>(in);
    if (n > (1ULL<<32)) throw std::runtime_error("Invalid conditional array size");
    std::vector<T> v(n);
    if constexpr (std::endian::native==std::endian::little) {
        if (!in.read(reinterpret_cast<char*>(v.data()),n*sizeof(T)))
            throw std::runtime_error("Truncated conditional array");
    } else for (auto &x:v) x=read<T>(in);
    return v;
}
void put_name(std::ostream &out,const std::string &s) { put(out,std::vector<char>(s.begin(),s.end())); }
std::string get_name(std::istream &in) { auto v=get<char>(in);return {v.begin(),v.end()}; }
}
bool ConditionalCounts::supports(const TableAtom &atom,const std::vector<std::string> &domains) const {
    if (atom.keys.size()>1) return false;
    for (auto &key:atom.keys)
        if (key.variable>=domains.size() || key.column!=join_column || domains[key.variable]!=domain) return false;
    for (auto &p:atom.predicates)
        if (std::find(attributes.begin(),attributes.end(),p.column)==attributes.end()) return false;
    if (marginal_only && !atom.predicates.empty()) {
        const auto &column = atom.predicates.front().column;
        if (!marginals.contains(column)) return false;
        for (const auto &p : atom.predicates) if (p.column != column) return false;
    }
    return true;
}
std::vector<double> ConditionalCounts::estimate(const std::vector<Predicate> &predicates,bool joined) const {
    const auto width=totals.size()-1;
    std::vector<double> result(joined ? width : 1);
    auto add=[&](std::size_t b,std::uint64_t n) {
        if (!joined) result[0]+=n;
        else if (b<width) result[b]+=n;
    };
    if (predicates.empty()) {
        for (std::size_t b=0;b<totals.size();++b) add(b,totals[b]);
        return result;
    }
    auto marginal = marginals.find(predicates.front().column);
    if (marginal != marginals.end() && std::all_of(predicates.begin(), predicates.end(),
            [&](const auto &p) { return p.column == marginal->first; })) {
        const auto &m = marginal->second;
        for (std::size_t r = 0; r < m.values.size(); ++r) {
            if (!std::all_of(predicates.begin(), predicates.end(),
                    [&](const auto &p) { return matches(m.values[r], p); })) continue;
            for (std::size_t b = 0; b < totals.size(); ++b) add(b, m.counts[r*totals.size()+b]);
        }
        return result;
    }
    if (marginal_only) throw std::invalid_argument("Joint predicates require a joint summary");
    std::vector<std::size_t> columns;
    std::size_t first=0,last=rows(),stride=attributes.size();
    for (auto &p:predicates) {
        auto it=std::find(attributes.begin(),attributes.end(),p.column);
        if (it==attributes.end()) throw std::invalid_argument("Unsupported summary predicate");
        columns.push_back(it-attributes.begin());
        // Equality on the leading attribute uses binary search rather than a
        // scan of the high-cardinality keyword/company dictionary.
        if (it==attributes.begin() && p.comparison==Comparison::Equal) {

            auto bound=[&](bool upper) {
                std::size_t lo=0,hi=rows();
                while(lo<hi) {auto m=(lo+hi)/2;auto order=compare_key_literal(tuples[m*stride],p.value);
                    if (order<0 || (upper && order==0)) lo=m+1;else hi=m;}
                return lo;
            };
            first=bound(false);last=bound(true);
        }
    }
    for (std::size_t row=first;row<last;++row) {
        bool keep=true;
        for (std::size_t p=0;p<predicates.size();++p)
            if (!matches(tuples[row*stride+columns[p]],predicates[p])) {keep=false;break;}
        if (keep) for (auto i=offsets[row];i<offsets[row+1];++i) add(blocks[i],counts[i]);
    }
    return result;
}
void ConditionalCounts::validate() const {
    if (totals.empty()) throw std::invalid_argument("Missing conditional totals");
    std::vector<std::uint64_t> actual(totals.size());
    if (marginal_only) {
        if (!tuples.empty() || !counts.empty() || !blocks.empty() || offsets != std::vector<std::uint32_t>{0})
            throw std::invalid_argument("Marginal-only summary contains joint rows");
    } else {
    if (totals.empty() || (!attributes.empty() && tuples.size()%attributes.size()) ||
        offsets.size()!=rows()+1 || offsets.front()!=0 || offsets.back()!=counts.size() ||
        blocks.size()!=counts.size() || !std::is_sorted(offsets.begin(),offsets.end()))
        throw std::invalid_argument("Invalid conditional summary layout");
    const auto stride=attributes.size();
    for (std::size_t r=1;r<rows();++r)
        if (!std::lexicographical_compare(tuples.begin()+(r-1)*stride, tuples.begin()+r*stride,
                                          tuples.begin()+r*stride, tuples.begin()+(r+1)*stride))
            throw std::invalid_argument("Summary tuples must be sorted and unique");
    for (std::size_t i=0;i<counts.size();++i) {
        if (blocks[i]>=actual.size()) throw std::invalid_argument("Invalid summary block");
        actual[blocks[i]]+=counts[i];
    }
    if(actual!=totals) throw std::invalid_argument("Conditional totals disagree");
    }
    for (const auto &[name, m] : marginals) {
        if (std::find(attributes.begin(), attributes.end(), name) == attributes.end() ||
            m.counts.size() != m.values.size()*totals.size() ||
            !std::is_sorted(m.values.begin(), m.values.end()) ||
            std::adjacent_find(m.values.begin(), m.values.end()) != m.values.end())
            throw std::invalid_argument("Invalid marginal summary");
        std::fill(actual.begin(), actual.end(), 0);
        for (std::size_t i=0;i<m.counts.size();++i) actual[i%actual.size()]+=m.counts[i];
        if(actual!=totals) throw std::invalid_argument("Marginal totals disagree");
    }
}
void build_conditional_counts(Synopsis &synopsis,const std::map<std::string,TableSample> &source,
                              const DomainColumns &domains) {
    for (auto &[table,input]:source) {
        input.validate();
        if (input.population!=input.weights.size() ||
            std::any_of(input.weights.begin(),input.weights.end(),[](auto w){return w!=1.;}))
            throw std::invalid_argument("Conditional counts require full unweighted source tables");
        std::vector<std::pair<std::string,std::string>> bindings;
        for (auto &[domain,roles]:domains) for(auto &[t,c]:roles)
            if(t==table) bindings.emplace_back(domain,c);
        if(bindings.size()!=1) continue;
        auto summary=std::make_shared<ConditionalCounts>();
        summary->domain=bindings[0].first;summary->join_column=bindings[0].second;
        std::vector<const Column*> columns;
        for(auto &[name,column]:input.columns) if(name!=summary->join_column) {
            summary->attributes.push_back(name);columns.push_back(&column);
        }
        // This initial backend supports integral categorical/date attributes.
        // Check before constructing anything; real-valued columns use samples.
        bool supported=true;
        for(auto col:columns) for(std::size_t r=0;r<col->size();++r) if(col->valid[r]) {
            if (const auto *values=std::get_if<std::vector<Key>>(&col->values)) {
                if ((*values)[r]==null_value) {supported=false;break;}
            } else {
                const double v=std::get<std::vector<double>>(col->values)[r];
                if (!std::isfinite(v) || v<=-9223372036854775808.0 ||
                    v>=9223372036854775808.0 || std::floor(v)!=v) {supported=false;break;}
            }
        }
        if(!supported) continue;
        const auto &partition=synopsis.partitions.at(summary->domain);
        if (!partition.complete) throw std::invalid_argument("Counts require complete preprocessing partitions");
        const auto width=partition.block_sizes.size();
        summary->totals.resize(width+1);
        // Transient dense key lookup is used only when the key range is small.
        std::vector<std::uint32_t> lookup;
        Key minimum=0;
        if(!partition.keys.empty() && (long double)partition.keys.back()-partition.keys.front()<100000000) {
            minimum=partition.keys.front();lookup.assign(partition.keys.back()-minimum+1,UINT32_MAX);
            for(std::size_t i=0;i<partition.keys.size();++i) lookup[partition.keys[i]-minimum]=partition.labels[i];
        }
        std::unordered_map<std::vector<Key>,std::vector<std::uint64_t>,TupleHash> groups;
        std::vector<Key> tuple(columns.size());
        const auto &key=input.columns.at(summary->join_column);
        for(std::size_t r=0;r<input.population;++r) {
            std::size_t block=width;
            if(key.valid[r]) {
                const auto k=key.key(r);
                block=lookup.empty()?partition.at(k):lookup.at(k-minimum);
                if(block>=width) throw std::invalid_argument("Unknown source key");
            }
            for(std::size_t c=0;c<columns.size();++c)
                tuple[c]=columns[c]->valid[r]?columns[c]->key(r):null_value;
            auto [it,inserted]=groups.try_emplace(tuple);
            if(inserted) it->second.resize(width+1);
            ++it->second[block];++summary->totals[block];
        }
        std::vector<decltype(groups)::const_iterator> order;
        for(auto it=groups.begin();it!=groups.end();++it) order.push_back(it);
        std::sort(order.begin(),order.end(),[](auto a,auto b){return a->first<b->first;});
        summary->offsets.push_back(0);
        for(auto it:order) {
            summary->tuples.insert(summary->tuples.end(),it->first.begin(),it->first.end());
            for(std::size_t b=0;b<=width;++b) if(it->second[b]) {
                summary->blocks.push_back(b);summary->counts.push_back(it->second[b]);
            }
            if(summary->counts.size()>UINT32_MAX) throw std::length_error("Summary too large");
            summary->offsets.push_back(summary->counts.size());
        }
        // Empty input still needs one empty tuple for a zero-attribute summary.
        if(input.population==0 && columns.empty()) summary->offsets.push_back(0);
        for (std::size_t c=1;c<columns.size();++c) {
            std::map<Key,std::vector<std::uint64_t>> marginal;
            for (auto it:order) {
                auto [m, inserted]=marginal.try_emplace(it->first[c]);
                if (marginal.size()>256) break;
                if (inserted) m->second.resize(width+1);
                for (std::size_t b=0;b<=width;++b) m->second[b]+=it->second[b];
            }
            if (marginal.size()<=256) {
                auto &m=summary->marginals[summary->attributes[c]];
                for (auto &[value,counts]:marginal) {
                    m.values.push_back(value);m.counts.insert(m.counts.end(),counts.begin(),counts.end());
                }
            }
        }
        summary->validate();synopsis.conditional.emplace(table,std::move(summary));
    }
    compact_sample_mappings(synopsis, domains);
}

void compact_sample_mappings(Synopsis &synopsis, const DomainColumns &domains) {
    // Deployment maps only need fallback sample keys. Never recompute domain
    // cardinalities from this subset: they are part of the block estimator.
    for(auto &[domain,roles]:domains) {
        std::set<Key> needed;
        for(auto &[table,column]:roles) {
            const auto &col=synopsis.tables.at(table).columns.at(column);
            for(std::size_t r=0;r<col.size();++r) if(col.valid[r]) needed.insert(col.key(r));
        }
        auto &p=synopsis.partitions.at(domain);
        std::vector<Key> keys;std::vector<std::uint32_t> labels;
        for(auto k:needed) {keys.push_back(k);labels.push_back(p.at(k));}
        p.assignments.clear();p.keys=std::move(keys);p.labels=std::move(labels);p.complete=false;p.validate();
    }
}
namespace {
void write_counts(std::ostream &out, const Synopsis &s) {
    write(out,std::uint64_t(0x4345434F554E5433));write(out,std::uint64_t(s.conditional.size()));
    for(auto &[name,p]:s.conditional) {
        put_name(out,name);put_name(out,p->join_column);put_name(out,p->domain);
        write(out,std::uint8_t(p->marginal_only));
        write(out,std::uint64_t(p->attributes.size()));for(auto &a:p->attributes) put_name(out,a);
        put(out,p->tuples);put(out,p->offsets);put(out,p->blocks);put(out,p->counts);put(out,p->totals);
        write(out,std::uint64_t(p->marginals.size()));
        for (auto &[name,m]:p->marginals) {put_name(out,name);put(out,m.values);put(out,m.counts);}
    }
    if(!out) throw std::runtime_error("Cannot save conditional counts");
}
} // namespace
void save_conditional_counts(const Synopsis &s,const std::filesystem::path &path) {
    std::ofstream out(path,std::ios::binary);
    write_counts(out,s);
}
void load_conditional_counts(Synopsis &s,const std::filesystem::path &path) {
    std::ifstream in(path,std::ios::binary);
    const auto version=read<std::uint64_t>(in);
    if(version!=0x4345434F554E5431 && version!=0x4345434F554E5432 && version!=0x4345434F554E5433)
        throw std::runtime_error("Invalid counts version");
    auto n=read<std::uint64_t>(in);
    for(std::size_t i=0;i<n;++i) {
        auto name=get_name(in);auto p=std::make_shared<ConditionalCounts>();
        p->join_column=get_name(in);p->domain=get_name(in);
        if (version==0x4345434F554E5433) p->marginal_only=read<std::uint8_t>(in);
        auto nc=read<std::uint64_t>(in);for(std::size_t j=0;j<nc;++j) p->attributes.push_back(get_name(in));
        p->tuples=get<Key>(in);p->offsets=get<std::uint32_t>(in);p->blocks=get<std::uint32_t>(in);
        p->counts=get<std::uint64_t>(in);p->totals=get<std::uint64_t>(in);
        if (version>=0x4345434F554E5432) {
            auto nm=read<std::uint64_t>(in);
            for (std::size_t j=0;j<nm;++j) {
                auto name=get_name(in);MarginalCounts m;
                m.values=get<Key>(in);m.counts=get<std::uint64_t>(in);
                p->marginals.emplace(name,std::move(m));
            }
        }
        p->validate();
        if(p->totals.size()!=s.partitions.at(p->domain).block_sizes.size()+1)
            throw std::runtime_error("Summary domain size mismatch");
        s.conditional.emplace(name,std::move(p));
    }
    if(in.peek()!=std::char_traits<char>::eof()) throw std::runtime_error("Trailing counts data");
}
namespace {
// Same serialization path for exact byte accounting and deployment. This sink
// counts writes without retaining data or allocating a second serialized copy.
class ByteCounter : public std::streambuf {
public:
    std::size_t bytes = 0;
    std::streamsize xsputn(const char *, std::streamsize n) override {
        bytes += static_cast<std::size_t>(n);
        return n;
    }
    int overflow(int c) override {
        if (c != traits_type::eof()) ++bytes;
        return traits_type::not_eof(c);
    }
};
void write_packed(std::ostream &out, const Synopsis &s) {
    out << "CARDEST_PACKED_V1\n";
    write(out, std::uint64_t(s.partitions.size()));
    for (const auto &[name, original] : s.partitions) {
        auto p = original;
        p.compact();
        put_name(out, name);
        write(out, std::uint8_t(p.complete));
        put(out, p.keys);
        put(out, p.labels);
        put(out, std::vector<std::uint64_t>(p.block_sizes.begin(), p.block_sizes.end()));
    }
    write(out, std::uint64_t(s.tables.size()));
    for (const auto &[name, t] : s.tables) {
        put_name(out, name);
        write(out, std::uint64_t(t.population));
        put(out, t.weights);
        write(out, std::uint64_t(t.columns.size()));
        for (const auto &[column, values] : t.columns) {
            put_name(out, column);
            write(out, std::uint8_t(values.values.index()));
            std::visit([&](const auto &v) { put(out, v); }, values.values);
            std::vector<std::uint8_t> valid((values.size()+7)/8);
            for (std::size_t i=0; i<values.size(); ++i)
                if (values.valid[i]) valid[i/8] |= std::uint8_t(1u << (i%8));
            put(out, valid);
        }
    }
    if (!out) throw std::runtime_error("Cannot write packed synopsis");
}
}
std::size_t SynopsisIO::packed_bytes(const Synopsis &s) {
    ByteCounter counter;
    std::ostream stream(&counter);
    write_packed(stream, s);
    return counter.bytes;
}
std::size_t conditional_counts_bytes(const Synopsis &s) {
    ByteCounter counter;
    std::ostream stream(&counter);
    write_counts(stream, s);
    return counter.bytes;
}
void SynopsisIO::save_packed(const Synopsis &s, const std::filesystem::path &path) {
    s.validate();
    std::ofstream out(path, std::ios::binary);
    write_packed(out, s);
    save_conditional_counts(s, path.string()+".counts");
}
Synopsis SynopsisIO::load_packed(const std::filesystem::path &path) {
    std::ifstream in(path, std::ios::binary);
    std::string magic;
    std::getline(in, magic);
    if (magic != "CARDEST_PACKED_V1") throw std::runtime_error("Invalid packed synopsis");
    Synopsis s;
    const auto domains = read<std::uint64_t>(in);
    for (std::size_t i=0; i<domains; ++i) {
        auto name = get_name(in);
        PartitionMap p;
        p.complete = read<std::uint8_t>(in);
        p.keys = get<Key>(in);
        p.labels = get<std::uint32_t>(in);
        auto sizes = get<std::uint64_t>(in);
        p.block_sizes.assign(sizes.begin(), sizes.end());
        if (!s.partitions.emplace(name, std::move(p)).second)
            throw std::runtime_error("Duplicate packed domain");
    }
    const auto tables = read<std::uint64_t>(in);
    for (std::size_t i=0; i<tables; ++i) {
        auto name = get_name(in);
        TableSample t;
        t.population = read<std::uint64_t>(in);
        t.weights = get<double>(in);
        const auto columns = read<std::uint64_t>(in);
        for (std::size_t j=0; j<columns; ++j) {
            auto column = get_name(in);
            Column v;
            const auto kind = read<std::uint8_t>(in);
            if (kind==0) v.values = get<Key>(in);
            else if (kind==1) v.values = get<double>(in);
            else throw std::runtime_error("Invalid packed column type");
            auto bits = get<std::uint8_t>(in);
            if (bits.size() != (v.size()+7)/8) throw std::runtime_error("Invalid validity mask");
            for (std::size_t k=0; k<v.size(); ++k) v.valid.push_back((bits[k/8]>>(k%8))&1);
            if (!t.columns.emplace(column, std::move(v)).second)
                throw std::runtime_error("Duplicate packed column");
        }
        if (!s.tables.emplace(name, std::move(t)).second)
            throw std::runtime_error("Duplicate packed table");
    }
    if (in.peek()!=std::char_traits<char>::eof()) throw std::runtime_error("Trailing packed data");
    load_conditional_counts(s, path.string()+".counts");
    s.validate();
    return s;
}
void fit_conditional_budget(Synopsis &s, std::size_t max_bytes) {
    if (!max_bytes) throw std::invalid_argument("Conditional budget must be positive");
    auto candidates = std::move(s.conditional);
    s.conditional.clear();
    std::size_t used = SynopsisIO::packed_bytes(s) + conditional_counts_bytes(s);
    if (used > max_bytes) throw std::length_error("Fallback samples exceed conditional budget");
    struct Candidate { std::string name; std::size_t bytes; double cost_per_row; };
    std::vector<Candidate> order;
    for (const auto &[name, summary] : candidates) {
        Synopsis one;
        one.conditional.emplace(name, summary);
        const auto bytes = conditional_counts_bytes(one)-16; // shared file header
        const auto population = s.tables.at(name).population;
        order.push_back({name, bytes, double(bytes)/std::max<std::size_t>(1, population)});
    }
    std::sort(order.begin(), order.end(), [](const auto &a, const auto &b) {
        return std::tie(a.cost_per_row,a.name) < std::tie(b.cost_per_row,b.name);
    });
    for (const auto &candidate : order) {
        const auto &original=candidates.at(candidate.name);
        if (candidate.bytes <= max_bytes-used) {
            s.conditional.emplace(candidate.name, original);
            used += candidate.bytes;
            continue;
        }
        auto marginal=std::make_shared<ConditionalCounts>();
        marginal->join_column=original->join_column;
        marginal->domain=original->domain;
        marginal->attributes=original->attributes;
        marginal->totals=original->totals;
        marginal->offsets={0};
        marginal->marginal_only=true;
        marginal->marginals=original->marginals;
        // Joint dictionaries already index the leading attribute. A marginal-
        // only deployment additionally materializes it when it has <=256 values.
        if (!original->attributes.empty()) {
            std::map<Key,std::vector<std::uint64_t>> groups;
            const auto width=original->totals.size();
            for (std::size_t r=0;r<original->rows();++r) {
                auto [it,inserted]=groups.try_emplace(original->tuples[r*original->attributes.size()]);
                if (groups.size()>256) break;
                if (inserted) it->second.resize(width);
                for (auto i=original->offsets[r];i<original->offsets[r+1];++i)
                    it->second[original->blocks[i]]+=original->counts[i];
            }
            if (groups.size()<=256) {
                auto &m=marginal->marginals[original->attributes.front()];
                for (auto &[value,counts]:groups) {
                    m.values.push_back(value);m.counts.insert(m.counts.end(),counts.begin(),counts.end());
                }
            }
        }
        marginal->validate();
        Synopsis one;
        one.conditional.emplace(candidate.name,marginal);
        const auto bytes=conditional_counts_bytes(one)-16;
        if (bytes<=max_bytes-used) {
            s.conditional.emplace(candidate.name,std::move(marginal));
            used+=bytes;
        }
    }
    if (SynopsisIO::packed_bytes(s)+conditional_counts_bytes(s) != used)
        throw std::logic_error("Conditional budget accounting mismatch");
}
} // namespace cardest

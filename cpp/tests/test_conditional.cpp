#include "cardest/conditional_counts.hpp"
#include "cardest/fast_estimator.hpp"
#include "cardest/synopsis_io.hpp"
#include <cmath>
#include <filesystem>
#include <iostream>
using namespace cardest;
void check(bool v) { if(!v) throw std::runtime_error("Conditional test failed"); }
TableSample table(std::map<std::string,std::vector<Key>> values) {
    TableSample t;t.population=values.begin()->second.size();t.weights.assign(t.population,1);
    for(auto &[c,v]:values) t.columns[c]={v,std::vector<bool>(v.size(),true)};
    return t;
}
int main() {
    try {
        Synopsis reference;
        reference.partitions["d"]={{{1,0},{2,0},{3,1},{4,1}},{2,2}};
        reference.partitions["d"].compact();
        reference.tables["r"]=table({{"k",{1,1,2,3,4,4,4}},{"a",{1,1,2,2,3,3,3}},{"b",{10,20,10,20,30,30,40}}});
        reference.tables["r"].columns["k"].valid[6]=false;
        reference.tables["r"].columns["a"].valid[4]=false;
        reference.tables["s"]=table({{"k",{1,2,3,4}},{"a",{1,2,2,3}}});
        reference.tables["big"]=table({{"k",{1,2,3,4}},
            {"v",{9007199254740992LL,9007199254740993LL,9007199254740994LL,9223372036854775807LL}}});
        // Mapping compaction also works without conditional summaries. Preserve
        // a block's full size even if none of its keys appear in the sample.
        auto sample_only=reference;
        sample_only.tables.clear();
        sample_only.tables["r"]=table({{"k",{1,2}}, {"a",{1,2}}});
        sample_only.tables["r"].population=100;
        sample_only.tables["r"].weights={50,50};
        auto compacted=sample_only;
        DomainColumns sample_roles{{"d",{{"r","k"}}}};
        compact_sample_mappings(compacted,sample_roles);
        check(compacted.partitions.at("d").size()==2);
        check(compacted.partitions.at("d").block_sizes==std::vector<std::size_t>({2,2}));
        const auto bytes=SynopsisIO::packed_bytes(compacted);
        compact_sample_mappings(compacted,sample_roles);
        check(SynopsisIO::packed_bytes(compacted)==bytes);
        PreparedQuery sample_query{{"d"},{{"r",{{"k",0}},{{"a",Comparison::Greater,Key{1}}}}}};
        check(FastEstimator(sample_only).prepare(sample_query).evaluate()==FastEstimator(compacted).prepare(sample_query).evaluate());
        auto deployed=reference;
        // Tiny fallback sample deliberately cannot reproduce full filtered counts.
        for(auto &[name,t]:deployed.tables)
            t=SampleBuilder{}.build(t,{SamplingStrategy::Uniform,2,17});
        build_conditional_counts(deployed,reference.tables,{{"d",{{"r","k"},{"s","k"},{"big","k"}}}});
        check(deployed.conditional.size()==3);
        check(!deployed.partitions.at("d").complete);
        auto path=std::filesystem::temp_directory_path()/"cardest_conditional_test.txt";
        SynopsisIO::save(deployed,path);
        auto loaded=SynopsisIO::load(path);
        FastEstimator exact(reference),counts(loaded);
        for(bool joined:{false,true}) for(int op=0;op<6;++op)
            for(double literal:{0.,1.,1.5,2.,3.,100.}) for(bool joint:{false,true}) {
                PreparedQuery q;
                q.atoms.push_back({"r",{},{{"a",static_cast<Comparison>(op),literal}}});
                if(joint) q.atoms[0].predicates.push_back({"b",Comparison::Greater,Key{15}});
                if(joined) {q.domains={"d"};q.atoms[0].keys={{"k",0}};q.atoms.push_back({"s",{{"k",0}},{}});}
                check(std::abs(exact.prepare(q).evaluate()-counts.prepare(q).evaluate())<1e-9);
            }
        for(bool joined:{false,true}) {
            PreparedQuery q{{},{ {"r",{}, {}} }};
            if(joined) {q.domains={"d"};q.atoms[0].keys={{"k",0}};}
            check(exact.prepare(q).evaluate()==counts.prepare(q).evaluate());
        }
        for (int op=0;op<6;++op) for(double literal:{10.,15.,20.,30.,100.}) {
            PreparedQuery q{{},{ {"r",{}, {{"b",static_cast<Comparison>(op),literal}}} }};
            check(exact.prepare(q).evaluate()==counts.prepare(q).evaluate());
        }
        check(loaded.conditional.at("r")->marginals.contains("b"));
        for (int op=0;op<6;++op) for (auto literal:std::vector<std::variant<Key,double>>{
                Key{9007199254740993LL},9007199254740992.0,Key{9223372036854775807LL},9223372036854775808.0}) {
            PreparedQuery q{{},{ {"big",{}, {{"v",static_cast<Comparison>(op),literal}}} }};
            check(exact.prepare(q).evaluate()==counts.prepare(q).evaluate());
        }
        // Join-key predicates are not covered by these summaries: preserve fallback.
        PreparedQuery fallback{{},{ {"r",{}, {{"k",Comparison::Equal,Key{1}}}} }};
        check(!counts.prepare(fallback).atoms[0].conditional);
        auto marginal=std::make_shared<ConditionalCounts>(*loaded.conditional.at("r"));
        marginal->marginal_only=true;
        marginal->tuples.clear();marginal->blocks.clear();marginal->counts.clear();marginal->offsets={0};
        marginal->validate();
        auto marginal_synopsis=loaded;
        marginal_synopsis.conditional["r"]=marginal;
        FastEstimator marginal_engine(marginal_synopsis);
        PreparedQuery marginal_query{{},{ {"r",{},{{"b",Comparison::Greater,Key{15}}}} }};
        check(marginal_engine.prepare(marginal_query).atoms[0].conditional!=nullptr);
        check(marginal_engine.prepare(marginal_query).evaluate()==exact.prepare(marginal_query).evaluate());
        marginal_query.atoms[0].predicates.push_back({"a",Comparison::Equal,Key{1}});
        check(marginal_engine.prepare(marginal_query).atoms[0].conditional==nullptr);
        const auto marginal_path=path.string()+".marginal";
        SynopsisIO::save_packed(marginal_synopsis,marginal_path);
        auto marginal_copy=SynopsisIO::load(marginal_path);
        check(marginal_copy.conditional.at("r")->marginal_only);
        check(marginal_copy.conditional.at("r")->marginals.at("b").counts==marginal->marginals.at("b").counts);
        std::filesystem::remove(marginal_path);std::filesystem::remove(marginal_path+".counts");
        auto packed_path=path.string()+".packed";
        SynopsisIO::save_packed(loaded,packed_path);
        check(std::filesystem::file_size(packed_path)==SynopsisIO::packed_bytes(loaded));
        check(std::filesystem::file_size(packed_path+".counts")==conditional_counts_bytes(loaded));
        auto packed=SynopsisIO::load(packed_path);
        FastEstimator packed_estimator(packed);
        PreparedQuery packed_query{{"d"},{{"r",{{"k",0}},{{"a",Comparison::Equal,Key{1}}}},
                                            {"s",{{"k",0}},{}}}};
        check(packed_estimator.prepare(packed_query).evaluate()==counts.prepare(packed_query).evaluate());
        auto empty=loaded;
        empty.conditional.clear();
        const auto minimum=SynopsisIO::packed_bytes(empty)+conditional_counts_bytes(empty);
        auto limited=loaded;
        fit_conditional_budget(limited,minimum);
        check(limited.conditional.empty());
        check(limited.tables.at("r").weights==loaded.tables.at("r").weights);
        check(limited.partitions.at("d").block_sizes==loaded.partitions.at("d").block_sizes);
        auto full=loaded;
        const auto maximum=SynopsisIO::packed_bytes(full)+conditional_counts_bytes(full);
        fit_conditional_budget(full,maximum);
        check(full.conditional.size()==loaded.conditional.size());
        bool rejected=false;
        try { fit_conditional_budget(empty,minimum-1); } catch (const std::length_error &) {rejected=true;}
        check(rejected);
        std::filesystem::remove(packed_path);std::filesystem::remove(packed_path+".counts");
        std::filesystem::remove(path);std::filesystem::remove(path.string()+".counts");
        std::cout<<"Conditional counts: joint filters, all comparisons, NULLs, duplicates, partial maps and round-trip passed\n";
    } catch(const std::exception &e) {std::cerr<<e.what()<<'\n';return 1;}
}

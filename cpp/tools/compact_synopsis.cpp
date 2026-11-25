// Convert a saved inference state without refitting partitions or resampling.
#include "cardest/conditional_counts.hpp"
#include "cardest/synopsis_io.hpp"
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
using namespace cardest;
int main(int argc, char **argv) {
    try {
        if (argc != 4) throw std::runtime_error("Usage: cardest_compact input roles.txt output");
        auto state = SynopsisIO::load(argv[1]);
        std::ifstream in(argv[2]);
        DomainColumns roles;
        std::size_t n;
        if (!(in >> n)) throw std::runtime_error("Missing domain count");
        for (std::size_t i=0; i<n; ++i) {
            std::string domain; std::size_t count;
            if (!(in >> std::quoted(domain) >> count)) throw std::runtime_error("Invalid domain");
            roles.emplace_back(domain, std::vector<std::pair<std::string,std::string>>{});
            for (std::size_t j=0; j<count; ++j) {
                std::string table, column;
                if (!(in >> std::quoted(table) >> std::quoted(column))) throw std::runtime_error("Invalid role");
                roles.back().second.emplace_back(table,column);
            }
        }
        if (roles.size()!=state.partitions.size()) throw std::runtime_error("Incomplete domain schema");
        const auto before=SynopsisIO::packed_bytes(state)+conditional_counts_bytes(state);
        const auto original=state;
        const auto start=std::chrono::steady_clock::now();
        compact_sample_mappings(state,roles);
        const auto seconds=std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
        SynopsisIO::save_packed(state,argv[3]);
        const auto restored=SynopsisIO::load(argv[3]);
        if (original.conditional.size()!=restored.conditional.size()) throw std::runtime_error("Summary count changed");
        for (const auto &[name,a]:original.conditional) {
            const auto &b=restored.conditional.at(name);
            if (a->join_column!=b->join_column || a->domain!=b->domain || a->attributes!=b->attributes ||
                a->marginal_only!=b->marginal_only || a->tuples!=b->tuples || a->offsets!=b->offsets ||
                a->blocks!=b->blocks || a->counts!=b->counts || a->totals!=b->totals || a->marginals.size()!=b->marginals.size())
                throw std::runtime_error("Conditional summary changed");
            for (const auto &[column,m]:a->marginals) {
                const auto &copy=b->marginals.at(column);
                if (m.values!=copy.values || m.counts!=copy.counts) throw std::runtime_error("Marginal changed");
            }
        }
        for (const auto &[name, table]:original.tables) {
            const auto &copy=restored.tables.at(name);
            if (table.population!=copy.population || table.weights!=copy.weights || table.columns.size()!=copy.columns.size())
                throw std::runtime_error("Samples changed");
            for (const auto &[column, values]:table.columns) {
                const auto &other=copy.columns.at(column);
                if (values.values!=other.values || values.valid!=other.valid)
                    throw std::runtime_error("Sample column changed");
            }
        }
        for (const auto &[domain, bindings]:roles) {
            const auto &a=original.partitions.at(domain), &b=restored.partitions.at(domain);
            if (a.block_sizes!=b.block_sizes) throw std::runtime_error("Block normalizers changed");
            for (const auto &[table,column]:bindings) {
                const auto &values=original.tables.at(table).columns.at(column);
                for (std::size_t r=0;r<values.size();++r)
                    if (values.valid[r] && a.at(values.key(r))!=b.at(values.key(r)))
                        throw std::runtime_error("Sample block assignment changed");
            }
        }
        const auto after=SynopsisIO::packed_bytes(state)+conditional_counts_bytes(state);
        if (after!=std::filesystem::file_size(argv[3])+std::filesystem::file_size(std::string(argv[3])+".counts"))
            throw std::runtime_error("Incorrect byte accounting");
        std::cout<<std::setprecision(17)<<"{\"same_format_before_bytes\":"<<before
                 <<",\"after_bytes\":"<<after<<",\"compaction_seconds\":"<<seconds<<"}\n";
    } catch(const std::exception &e) { std::cerr<<e.what()<<'\n'; return 1; }
}

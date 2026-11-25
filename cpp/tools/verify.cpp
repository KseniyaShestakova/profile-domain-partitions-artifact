#include "cardest/estimator.hpp"
#include "cardest/synopsis_io.hpp"
#include <algorithm>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>

int main(int argc,char** argv) {
    try {
        if (argc!=3) throw std::runtime_error("Usage: cardest_verify synopsis.txt queries.txt");
        const auto synopsis=cardest::SynopsisIO::load(argv[1]);
        std::ifstream queries(argv[2]);
        std::string magic;
        std::size_t count;
        if (!(queries>>magic>>count) || magic!="CARDEST_QUERIES_V1") throw std::runtime_error("Invalid queries header");
        std::size_t failures=0;
        std::cout<<std::setprecision(17)<<"query,mode,python,cpp,absolute_error,passed\n";
        for (std::size_t i=0;i<count;++i) {
            std::string id;
            int mode;
            double expected;
            if (!(queries>>std::quoted(id)>>mode>>expected) || (mode!=0 && mode!=1) || !std::isfinite(expected))
                throw std::runtime_error("Invalid query metadata");
            const auto query=cardest::read_query(queries);
            cardest::InferenceConfig config;
            config.key_resolution=mode==0 ? cardest::KeyResolution::PartitionBlock : cardest::KeyResolution::ExactValue;
            const auto actual=cardest::Estimator{}.estimate(query,synopsis,config);
            const auto error=std::abs(actual-expected);
            const bool passed=error<=1e-6+1e-8*std::abs(expected);
            failures+=!passed;
            std::cout<<id<<','<<mode<<','<<expected<<','<<actual<<','<<error<<','<<passed<<'\n';
        }
        queries>>std::ws;
        if (!queries.eof()) throw std::runtime_error("Unexpected trailing query data");
        std::cerr<<count<<" comparisons, "<<failures<<" failures\n";
        return failures ? 1 : 0;
    } catch(const std::exception& error) {
        std::cerr<<error.what()<<'\n';
        return 2;
    }
}

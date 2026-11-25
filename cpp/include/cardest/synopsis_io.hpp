#pragma once
#include "sample.hpp"
#include "query.hpp"
#include <filesystem>
#include <istream>
namespace cardest {
// Versioned text interchange format for deterministic cross-language fixtures.
// Not intended as a compact production storage format.
class SynopsisIO {
public:
    static void save(const Synopsis&, const std::filesystem::path&);
    static Synopsis load(const std::filesystem::path&);
    static void save_packed(const Synopsis&, const std::filesystem::path&);
    static Synopsis load_packed(const std::filesystem::path&);
    static std::size_t packed_bytes(const Synopsis&);
};
PreparedQuery read_query(std::istream&);
}

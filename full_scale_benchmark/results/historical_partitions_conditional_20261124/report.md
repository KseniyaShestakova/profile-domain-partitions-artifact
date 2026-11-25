# Partition strategies with conditional counts

84 complete runs: all 12 partition variants on all seven datasets, covering 618 queries and 7 416 estimates. All native predictions and conditional-count coverage agree with the independent hybrid reference; every deployed conditional summary agrees with full-source SQL grouping.

Each strategy uses the existing budgeted CC policy, up to 64 blocks/domain, 8 192 block-stratified fallback rows/table, and seed 17. The per-dataset byte cap is fixed to the earlier block synopsis size. Actual sample rows, selected summaries, supported-atom coverage and realized size may vary with the partition.

Q-error uses max(estimate,1) and max(truth,1); means are arithmetic and P95 is linearly interpolated. CE aggregates per-query medians of seven timed calls after two warmups, including IR serialization, native parsing, preparation and evaluation. Build values are medians of three native constructions and exclude source loading, file I/O, serialization and startup. Partition build includes domain statistics, profiles and fitting; full build additionally includes sampling and CC construction.

Measured values are rounded to three decimal places with a decimal comma. Counts remain integers. Very small times can display 0,000; [comparison.csv](comparison.csv) retains full precision. Synopsis sizes include the packed deployment and its CC sidecar; runtime caches are separately recorded in JSON.

See [the CC protocol](../../CONDITIONAL_PARTITION_COMPARISON.md), [strategy definitions and adaptations](../../HISTORICAL_PARTITIONS.md), [audit](validation.json), and [findings](findings.md). These are one-seed measurements. Labelled adaptations do not reproduce the original complete systems.

## stats

| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 146/146 | 1,742 | 1,153 | 3,244 | 0,118 | 0,117 | 0,183 | 0,849 | 0,691 | 3,547 | 64/64 |
| Ours: plain spectral | 146/146 | 1,587 | 1,157 | 3,310 | 0,114 | 0,110 | 0,178 | 0,808 | 0,650 | 3,583 | 64/64 |
| Ours: frequency + heavy keys | 146/146 | 9,612 | 1,509 | 14,237 | 0,118 | 0,115 | 0,179 | 0,007 | 0,004 | 3,690 | 64/64 |
| Serial V-optimal (F,F) | 146/146 | 2,583 | 1,266 | 3,953 | 0,113 | 0,109 | 0,175 | 0,017 | 0,014 | 3,559 | 64/64 |
| End-biased (F,F) | 146/146 | 39,453 | 3,256 | 59,917 | 0,122 | 0,119 | 0,192 | 0,009 | 0,006 | 3,556 | 64/64 |
| Compressed (F,F) | 146/146 | 4,417 | 1,272 | 5,963 | 0,113 | 0,107 | 0,179 | 0,009 | 0,006 | 3,624 | 64/64 |
| MaxDiff (F,F) | 146/146 | 2,868 | 1,601 | 8,922 | 0,116 | 0,114 | 0,177 | 0,011 | 0,008 | 3,569 | 64/64 |
| FactorJoin GBSA transfer | 146/146 | 3,329 | 1,906 | 6,530 | 0,119 | 0,115 | 0,186 | 0,029 | 0,018 | 3,618 | 64/64 |
| Characteristic role sets (adaptation) | 146/146 | 36,167 | 2,950 | 188,505 | 0,124 | 0,121 | 0,192 | 0,055 | 0,044 | 3,571 | 18/35 |
| SumRDF typed degrees (adaptation) | 146/146 | 36,167 | 2,950 | 188,505 | 0,122 | 0,119 | 0,192 | 0,183 | 0,172 | 3,571 | 18/35 |
| MHIST-2 profile space (adaptation) | 146/146 | 62,162 | 2,899 | 75,094 | 0,120 | 0,117 | 0,186 | 3,244 | 3,080 | 3,503 | 64/64 |
| STHoles profile windows (adaptation) | 146/146 | 66,526 | 3,317 | 68,252 | 0,121 | 0,118 | 0,188 | 0,553 | 0,393 | 3,611 | 27/64 |

| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |
|---|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 0,044 | 0,924 | 4,801 | 71/632 | 0 |
| Ours: plain spectral | 0,045 | 0,876 | 4,801 | 71/632 | 0 |
| Ours: frequency + heavy keys | 0,046 | 0,071 | 4,801 | 71/632 | 0 |
| Serial V-optimal (F,F) | 0,047 | 0,084 | 4,801 | 71/632 | 0 |
| End-biased (F,F) | 0,045 | 0,071 | 4,801 | 71/632 | 0 |
| Compressed (F,F) | 0,046 | 0,077 | 4,801 | 71/632 | 0 |
| MaxDiff (F,F) | 0,044 | 0,076 | 4,801 | 71/632 | 0 |
| FactorJoin GBSA transfer | 0,046 | 0,097 | 4,801 | 71/632 | 0 |
| Characteristic role sets (adaptation) | 0,041 | 0,111 | 4,801 | 71/632 | 0 |
| SumRDF typed degrees (adaptation) | 0,040 | 0,239 | 4,801 | 71/632 | 0 |
| MHIST-2 profile space (adaptation) | 0,046 | 3,313 | 4,801 | 71/632 | 0 |
| STHoles profile windows (adaptation) | 0,046 | 0,618 | 4,801 | 71/632 | 0 |

## imdb_1pct

| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 70/70 | 1,152 | 1,032 | 1,716 | 0,011 | 0,010 | 0,020 | 0,101 | 0,081 | 1,572 | 64 |
| Ours: plain spectral | 70/70 | 461,583 | 1,089 | 5,521 | 0,011 | 0,010 | 0,020 | 0,087 | 0,067 | 1,607 | 64 |
| Ours: frequency + heavy keys | 70/70 | 1,472 | 1,196 | 2,862 | 0,013 | 0,010 | 0,028 | 0,005 | 0,001 | 1,578 | 64 |
| Serial V-optimal (F,F) | 70/70 | 2,163 | 1,168 | 2,577 | 0,010 | 0,010 | 0,019 | 0,007 | 0,003 | 1,629 | 64 |
| End-biased (F,F) | 70/70 | 2,059 | 1,397 | 4,350 | 0,011 | 0,009 | 0,019 | 0,006 | 0,001 | 1,554 | 64 |
| Compressed (F,F) | 70/70 | 1,637 | 1,234 | 2,557 | 0,025 | 0,030 | 0,042 | 0,006 | 0,001 | 1,649 | 64 |
| MaxDiff (F,F) | 70/70 | 1,771 | 1,141 | 4,405 | 0,011 | 0,009 | 0,019 | 0,006 | 0,002 | 1,549 | 64 |
| FactorJoin GBSA transfer | 70/70 | 1,503 | 1,385 | 2,118 | 0,011 | 0,010 | 0,019 | 0,015 | 0,003 | 1,617 | 63 |
| Characteristic role sets (adaptation) | 70/70 | 4,795 | 1,532 | 20,448 | 0,010 | 0,009 | 0,018 | 0,019 | 0,007 | 1,515 | 22 |
| SumRDF typed degrees (adaptation) | 70/70 | 4,795 | 1,532 | 20,448 | 0,011 | 0,010 | 0,018 | 0,043 | 0,031 | 1,515 | 22 |
| MHIST-2 profile space (adaptation) | 70/70 | 6,363 | 1,739 | 30,989 | 0,011 | 0,010 | 0,019 | 0,157 | 0,137 | 1,610 | 64 |
| STHoles profile windows (adaptation) | 70/70 | 12,429 | 2,157 | 60,048 | 0,010 | 0,009 | 0,018 | 0,053 | 0,033 | 1,540 | 33 |

| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |
|---|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 0,017 | 0,127 | 1,650 | 240/254 | 0 |
| Ours: plain spectral | 0,016 | 0,113 | 1,650 | 240/254 | 0 |
| Ours: frequency + heavy keys | 0,016 | 0,032 | 1,650 | 235/254 | 0 |
| Serial V-optimal (F,F) | 0,016 | 0,034 | 1,650 | 240/254 | 0 |
| End-biased (F,F) | 0,015 | 0,033 | 1,650 | 240/254 | 2 |
| Compressed (F,F) | 0,016 | 0,033 | 1,650 | 198/254 | 2 |
| MaxDiff (F,F) | 0,016 | 0,035 | 1,650 | 240/254 | 2 |
| FactorJoin GBSA transfer | 0,016 | 0,043 | 1,650 | 240/254 | 0 |
| Characteristic role sets (adaptation) | 0,015 | 0,045 | 1,650 | 240/254 | 2 |
| SumRDF typed degrees (adaptation) | 0,015 | 0,069 | 1,650 | 240/254 | 2 |
| MHIST-2 profile space (adaptation) | 0,017 | 0,186 | 1,650 | 240/254 | 0 |
| STHoles profile windows (adaptation) | 0,015 | 0,079 | 1,650 | 240/254 | 2 |

## imdb_full

| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 70/70 | 1,708 | 1,072 | 1,826 | 0,010 | 0,009 | 0,013 | 3,462 | 1,437 | 24,456 | 64 |
| Ours: plain spectral | 70/70 | 2,118 | 1,135 | 2,272 | 0,013 | 0,012 | 0,024 | 3,569 | 1,510 | 25,240 | 64 |
| Ours: frequency + heavy keys | 70/70 | 3,088 | 1,433 | 12,730 | 0,010 | 0,010 | 0,014 | 0,178 | 0,081 | 23,458 | 64 |
| Serial V-optimal (F,F) | 70/70 | 1,827 | 1,174 | 2,007 | 0,010 | 0,010 | 0,014 | 0,451 | 0,351 | 30,167 | 64 |
| End-biased (F,F) | 70/70 | 38,594 | 6,110 | 31,388 | 0,010 | 0,009 | 0,013 | 0,242 | 0,144 | 13,513 | 64 |
| Compressed (F,F) | 70/70 | 2743,807 | 1,211 | 2,259 | 0,010 | 0,009 | 0,013 | 0,246 | 0,140 | 14,658 | 64 |
| MaxDiff (F,F) | 70/70 | 34,987 | 4,847 | 16,314 | 0,010 | 0,009 | 0,012 | 0,325 | 0,223 | 13,865 | 64 |
| FactorJoin GBSA transfer | 70/70 | 2,334 | 1,631 | 3,417 | 0,009 | 0,009 | 0,013 | 1,259 | 0,372 | 27,239 | 63 |
| Characteristic role sets (adaptation) | 70/70 | 11,446 | 2,300 | 67,486 | 0,010 | 0,009 | 0,013 | 2,055 | 1,168 | 16,359 | 31 |
| SumRDF typed degrees (adaptation) | 70/70 | 11,446 | 2,300 | 67,486 | 0,009 | 0,009 | 0,012 | 5,907 | 4,985 | 16,359 | 31 |
| MHIST-2 profile space (adaptation) | 70/70 | 5,009 | 2,432 | 23,687 | 0,010 | 0,010 | 0,014 | 3,500 | 1,345 | 19,670 | 64 |
| STHoles profile windows (adaptation) | 70/70 | 3,196 | 2,118 | 5,873 | 0,009 | 0,009 | 0,012 | 3,211 | 1,103 | 17,301 | 17 |

| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |
|---|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 0,864 | 4,877 | 30,295 | 254/254 | 0 |
| Ours: plain spectral | 0,964 | 5,228 | 30,295 | 254/254 | 0 |
| Ours: frequency + heavy keys | 0,829 | 1,583 | 30,295 | 254/254 | 0 |
| Serial V-optimal (F,F) | 0,886 | 1,908 | 30,295 | 254/254 | 0 |
| End-biased (F,F) | 0,828 | 1,741 | 30,295 | 254/254 | 0 |
| Compressed (F,F) | 0,937 | 1,756 | 30,295 | 253/254 | 1 |
| MaxDiff (F,F) | 0,880 | 1,952 | 30,295 | 254/254 | 0 |
| FactorJoin GBSA transfer | 0,943 | 2,851 | 30,295 | 254/254 | 0 |
| Characteristic role sets (adaptation) | 0,870 | 3,620 | 30,295 | 254/254 | 0 |
| SumRDF typed degrees (adaptation) | 0,802 | 7,393 | 30,295 | 254/254 | 0 |
| MHIST-2 profile space (adaptation) | 0,887 | 4,987 | 30,295 | 254/254 | 0 |
| STHoles profile windows (adaptation) | 0,896 | 4,746 | 30,295 | 254/254 | 0 |

## financial

| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 106/106 | 1,062 | 1,015 | 1,267 | 0,032 | 0,033 | 0,046 | 0,162 | 0,040 | 1,944 | 64/64/64/64 |
| Ours: plain spectral | 106/106 | 1,111 | 1,015 | 1,478 | 0,033 | 0,033 | 0,049 | 0,159 | 0,037 | 1,944 | 64/64/64/64 |
| Ours: frequency + heavy keys | 106/106 | 5,810 | 1,023 | 1,565 | 0,035 | 0,037 | 0,049 | 0,001 | 0,000 | 1,944 | 64/64/64/64 |
| Serial V-optimal (F,F) | 106/106 | 5,840 | 1,025 | 1,560 | 0,035 | 0,038 | 0,048 | 0,004 | 0,003 | 1,944 | 64/64/64/64 |
| End-biased (F,F) | 106/106 | 2,098 | 1,036 | 1,703 | 0,039 | 0,039 | 0,059 | 0,002 | 0,000 | 1,944 | 64/64/64/64 |
| Compressed (F,F) | 106/106 | 6,132 | 1,031 | 1,549 | 0,035 | 0,038 | 0,049 | 0,001 | 0,000 | 1,944 | 64/64/64/64 |
| MaxDiff (F,F) | 106/106 | 5,592 | 1,041 | 1,582 | 0,038 | 0,039 | 0,059 | 0,002 | 0,001 | 1,944 | 64/64/64/64 |
| FactorJoin GBSA transfer | 106/106 | 1,405 | 1,046 | 1,683 | 0,036 | 0,036 | 0,052 | 0,007 | 0,002 | 1,943 | 62/32/48/56 |
| Characteristic role sets (adaptation) | 106/106 | 1,350 | 1,061 | 2,779 | 0,036 | 0,035 | 0,055 | 0,007 | 0,002 | 1,935 | 3/1/2/1 |
| SumRDF typed degrees (adaptation) | 106/106 | 1,138 | 1,052 | 1,579 | 0,034 | 0,035 | 0,048 | 0,010 | 0,004 | 1,940 | 42/8/23/32 |
| MHIST-2 profile space (adaptation) | 106/106 | 1,122 | 1,028 | 1,532 | 0,032 | 0,033 | 0,047 | 0,298 | 0,174 | 1,944 | 64/64/64/64 |
| STHoles profile windows (adaptation) | 106/106 | 2,555 | 1,084 | 1,958 | 0,030 | 0,030 | 0,046 | 0,143 | 0,020 | 1,937 | 21/21/13/8 |

| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |
|---|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 0,019 | 0,190 | 2,015 | 46/278 | 0 |
| Ours: plain spectral | 0,018 | 0,186 | 2,015 | 46/278 | 0 |
| Ours: frequency + heavy keys | 0,019 | 0,029 | 2,015 | 46/278 | 0 |
| Serial V-optimal (F,F) | 0,019 | 0,031 | 2,015 | 46/278 | 0 |
| End-biased (F,F) | 0,019 | 0,032 | 2,015 | 46/278 | 0 |
| Compressed (F,F) | 0,019 | 0,028 | 2,015 | 46/278 | 0 |
| MaxDiff (F,F) | 0,018 | 0,031 | 2,015 | 46/278 | 0 |
| FactorJoin GBSA transfer | 0,018 | 0,035 | 2,015 | 46/278 | 0 |
| Characteristic role sets (adaptation) | 0,021 | 0,039 | 2,015 | 46/278 | 0 |
| SumRDF typed degrees (adaptation) | 0,018 | 0,037 | 2,015 | 46/278 | 0 |
| MHIST-2 profile space (adaptation) | 0,019 | 0,326 | 2,015 | 46/278 | 0 |
| STHoles profile windows (adaptation) | 0,018 | 0,170 | 2,015 | 46/278 | 0 |

## tpch_0.01

| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 53/53 | 1,009 | 1,005 | 1,025 | 0,041 | 0,034 | 0,067 | 0,051 | 0,046 | 0,954 | 64/25/64/64 |
| Ours: plain spectral | 53/53 | 1,010 | 1,010 | 1,029 | 0,042 | 0,034 | 0,069 | 0,049 | 0,043 | 0,954 | 64/25/64/64 |
| Ours: frequency + heavy keys | 53/53 | 1,011 | 1,008 | 1,037 | 0,041 | 0,032 | 0,066 | 0,001 | 0,000 | 0,954 | 64/25/64/64 |
| Serial V-optimal (F,F) | 53/53 | 1,008 | 1,006 | 1,023 | 0,039 | 0,031 | 0,065 | 0,002 | 0,002 | 0,954 | 64/25/64/64 |
| End-biased (F,F) | 53/53 | 1,031 | 1,013 | 1,128 | 0,045 | 0,038 | 0,073 | 0,001 | 0,001 | 0,953 | 64/25/64/64 |
| Compressed (F,F) | 53/53 | 1,010 | 1,007 | 1,027 | 0,039 | 0,032 | 0,060 | 0,001 | 0,001 | 0,952 | 64/25/64/64 |
| MaxDiff (F,F) | 53/53 | 1,009 | 1,007 | 1,031 | 0,044 | 0,037 | 0,075 | 0,001 | 0,001 | 0,954 | 64/25/64/64 |
| FactorJoin GBSA transfer | 53/53 | 1,029 | 1,017 | 1,075 | 0,039 | 0,032 | 0,061 | 0,002 | 0,002 | 0,952 | 48/18/48/32 |
| Characteristic role sets (adaptation) | 53/53 | 1,015 | 1,006 | 1,054 | 0,037 | 0,037 | 0,056 | 0,003 | 0,002 | 0,950 | 2/1/1/1 |
| SumRDF typed degrees (adaptation) | 53/53 | 1,008 | 1,006 | 1,023 | 0,039 | 0,031 | 0,063 | 0,003 | 0,002 | 0,953 | 20/22/62/8 |
| MHIST-2 profile space (adaptation) | 53/53 | 1,012 | 1,010 | 1,029 | 0,039 | 0,032 | 0,061 | 0,043 | 0,038 | 0,951 | 64/25/64/64 |
| STHoles profile windows (adaptation) | 53/53 | 1,016 | 1,010 | 1,045 | 0,040 | 0,032 | 0,064 | 0,022 | 0,016 | 0,945 | 16/8/33/31 |

| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |
|---|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 0,004 | 0,056 | 1,061 | 5/123 | 0 |
| Ours: plain spectral | 0,004 | 0,054 | 1,061 | 5/123 | 0 |
| Ours: frequency + heavy keys | 0,003 | 0,006 | 1,061 | 5/123 | 0 |
| Serial V-optimal (F,F) | 0,003 | 0,008 | 1,061 | 5/123 | 0 |
| End-biased (F,F) | 0,004 | 0,006 | 1,061 | 5/123 | 0 |
| Compressed (F,F) | 0,003 | 0,007 | 1,061 | 5/123 | 0 |
| MaxDiff (F,F) | 0,003 | 0,006 | 1,061 | 5/123 | 0 |
| FactorJoin GBSA transfer | 0,003 | 0,007 | 1,061 | 5/123 | 0 |
| Characteristic role sets (adaptation) | 0,003 | 0,007 | 1,061 | 5/123 | 0 |
| SumRDF typed degrees (adaptation) | 0,003 | 0,007 | 1,061 | 5/123 | 0 |
| MHIST-2 profile space (adaptation) | 0,003 | 0,048 | 1,061 | 5/123 | 0 |
| STHoles profile windows (adaptation) | 0,003 | 0,026 | 1,061 | 5/123 | 0 |

## tpch_0.1

| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 53/53 | 1,016 | 1,010 | 1,056 | 0,061 | 0,058 | 0,086 | 0,225 | 0,172 | 2,311 | 64/25/64/64 |
| Ours: plain spectral | 53/53 | 1,012 | 1,012 | 1,034 | 0,061 | 0,061 | 0,087 | 0,215 | 0,162 | 2,312 | 64/25/64/64 |
| Ours: frequency + heavy keys | 53/53 | 1,007 | 1,005 | 1,021 | 0,060 | 0,061 | 0,087 | 0,006 | 0,004 | 2,312 | 64/25/64/64 |
| Serial V-optimal (F,F) | 53/53 | 1,012 | 1,008 | 1,039 | 0,059 | 0,060 | 0,085 | 0,026 | 0,023 | 2,326 | 64/25/64/64 |
| End-biased (F,F) | 53/53 | 1,011 | 1,007 | 1,034 | 0,057 | 0,056 | 0,079 | 0,008 | 0,006 | 1,634 | 64/25/64/64 |
| Compressed (F,F) | 53/53 | 1,007 | 1,004 | 1,024 | 0,059 | 0,060 | 0,090 | 0,008 | 0,006 | 2,317 | 64/25/64/64 |
| MaxDiff (F,F) | 53/53 | 1,008 | 1,005 | 1,021 | 0,057 | 0,055 | 0,082 | 0,011 | 0,009 | 1,627 | 64/25/64/64 |
| FactorJoin GBSA transfer | 53/53 | 1,014 | 1,005 | 1,049 | 0,058 | 0,056 | 0,084 | 0,023 | 0,018 | 2,275 | 48/18/48/32 |
| Characteristic role sets (adaptation) | 53/53 | 1,016 | 1,013 | 1,057 | 0,046 | 0,044 | 0,065 | 0,028 | 0,022 | 1,583 | 2/1/1/1 |
| SumRDF typed degrees (adaptation) | 53/53 | 1,010 | 1,005 | 1,029 | 0,059 | 0,059 | 0,078 | 0,031 | 0,025 | 2,043 | 20/24/63/8 |
| MHIST-2 profile space (adaptation) | 53/53 | 1,012 | 1,011 | 1,028 | 0,059 | 0,058 | 0,086 | 0,188 | 0,135 | 2,310 | 64/25/64/64 |
| STHoles profile windows (adaptation) | 53/53 | 1,015 | 1,008 | 1,045 | 0,061 | 0,062 | 0,079 | 0,129 | 0,076 | 2,146 | 37/14/17/29 |

| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |
|---|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 0,010 | 0,245 | 3,022 | 17/123 | 0 |
| Ours: plain spectral | 0,009 | 0,234 | 3,022 | 17/123 | 0 |
| Ours: frequency + heavy keys | 0,009 | 0,025 | 3,022 | 17/123 | 0 |
| Serial V-optimal (F,F) | 0,009 | 0,045 | 3,022 | 17/123 | 0 |
| End-biased (F,F) | 0,009 | 0,026 | 3,022 | 17/123 | 0 |
| Compressed (F,F) | 0,009 | 0,028 | 3,022 | 17/123 | 0 |
| MaxDiff (F,F) | 0,009 | 0,029 | 3,022 | 17/123 | 0 |
| FactorJoin GBSA transfer | 0,008 | 0,041 | 3,022 | 17/123 | 0 |
| Characteristic role sets (adaptation) | 0,008 | 0,045 | 3,022 | 17/123 | 0 |
| SumRDF typed degrees (adaptation) | 0,008 | 0,049 | 3,022 | 17/123 | 0 |
| MHIST-2 profile space (adaptation) | 0,010 | 0,208 | 3,022 | 17/123 | 0 |
| STHoles profile windows (adaptation) | 0,009 | 0,148 | 3,022 | 17/123 | 0 |

## tpcds

| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 120/120 | 1,019 | 1,014 | 1,054 | 0,034 | 0,032 | 0,048 | 3,374 | 0,977 | 4,486 | 64/64/64/12 |
| Ours: plain spectral | 120/120 | 1,030 | 1,024 | 1,069 | 0,034 | 0,032 | 0,048 | 3,330 | 0,946 | 4,515 | 64/64/64/12 |
| Ours: frequency + heavy keys | 120/120 | 1,062 | 1,033 | 1,244 | 0,034 | 0,032 | 0,046 | 0,039 | 0,005 | 4,510 | 64/64/64/12 |
| Serial V-optimal (F,F) | 120/120 | 1,025 | 1,012 | 1,072 | 0,033 | 0,032 | 0,048 | 0,051 | 0,018 | 4,486 | 64/64/64/12 |
| End-biased (F,F) | 120/120 | 6,325 | 1,077 | 16,918 | 0,035 | 0,032 | 0,048 | 0,041 | 0,007 | 4,457 | 64/64/64/12 |
| Compressed (F,F) | 120/120 | 1,030 | 1,017 | 1,063 | 0,034 | 0,032 | 0,047 | 0,041 | 0,007 | 4,488 | 64/64/64/12 |
| MaxDiff (F,F) | 120/120 | 1,038 | 1,020 | 1,111 | 0,034 | 0,031 | 0,048 | 0,045 | 0,010 | 4,484 | 64/64/64/12 |
| FactorJoin GBSA transfer | 120/120 | 1,030 | 1,023 | 1,069 | 0,033 | 0,032 | 0,046 | 0,135 | 0,023 | 4,473 | 62/54/62/10 |
| Characteristic role sets (adaptation) | 120/120 | 1,040 | 1,020 | 1,113 | 0,033 | 0,032 | 0,046 | 0,168 | 0,055 | 4,245 | 16/7/2/2 |
| SumRDF typed degrees (adaptation) | 120/120 | 1,025 | 1,021 | 1,067 | 0,033 | 0,031 | 0,046 | 0,329 | 0,216 | 4,320 | 16/47/34/10 |
| MHIST-2 profile space (adaptation) | 120/120 | 1,044 | 1,014 | 1,145 | 0,033 | 0,032 | 0,044 | 4,854 | 2,466 | 4,489 | 64/64/64/12 |
| STHoles profile windows (adaptation) | 120/120 | 1,064 | 1,043 | 1,218 | 0,033 | 0,031 | 0,047 | 2,814 | 0,417 | 4,297 | 23/27/20/5 |

| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |
|---|---:|---:|---:|---:|---:|---:|
| Ours: degree-preserving spectral | 0,185 | 3,705 | 6,074 | 96/280 | 0 |
| Ours: plain spectral | 0,186 | 3,661 | 6,074 | 96/280 | 0 |
| Ours: frequency + heavy keys | 0,183 | 0,356 | 6,074 | 96/280 | 0 |
| Serial V-optimal (F,F) | 0,181 | 0,383 | 6,074 | 96/280 | 0 |
| End-biased (F,F) | 0,187 | 0,332 | 6,074 | 96/280 | 0 |
| Compressed (F,F) | 0,182 | 0,370 | 6,074 | 96/280 | 0 |
| MaxDiff (F,F) | 0,187 | 0,393 | 6,074 | 96/280 | 0 |
| FactorJoin GBSA transfer | 0,165 | 0,453 | 6,074 | 96/280 | 0 |
| Characteristic role sets (adaptation) | 0,092 | 0,358 | 6,074 | 96/280 | 0 |
| SumRDF typed degrees (adaptation) | 0,113 | 0,569 | 6,074 | 96/280 | 0 |
| MHIST-2 profile space (adaptation) | 0,178 | 5,160 | 6,074 | 96/280 | 0 |
| STHoles profile windows (adaptation) | 0,110 | 3,056 | 6,074 | 96/280 | 0 |


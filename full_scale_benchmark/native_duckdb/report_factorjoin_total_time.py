"""Compare saved FactorJoin/native DuckDB E2E totals with PostgreSQL estimates.

Read-only analysis of the manifest-selected runs; never launches experiments.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics


ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "full_scale_benchmark/results"
VARIANTS = {
    "stats": [("factorjoin", "BN 200 bins"),
              ("factorjoin_stats100", "BN 100 bins, progressive")],
    "financial": [("factorjoin", "BN 200 bins")],
    "imdb_full": [("factorjoin", "BN 200 bins"),
                  ("factorjoin_job_sampling", "Original JOB 1% sampling")],
}
LABELS = {"stats": "STATS-CEB", "financial": "Financial",
          "imdb_full": "JOB-light (full IMDb)"}
MODES = {"none": "No indexes", "pk": "PK", "pk_fk": "PK+FK"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path,
                        default=RESULTS / "native_duckdb_resumed_20261126_second")
    parser.add_argument("--indexed", type=Path,
                        default=RESULTS / "native_duckdb_indexed_20261126")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    inputs = {}

    def read(path):
        path = path.resolve()
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if str(path) in inputs:
            assert inputs[str(path)] == digest, ("Input changed during report", path)
        inputs[str(path)] = digest
        return json.loads(raw)

    manifests = {}
    for mode in MODES:
        path = (args.baseline if mode == "none" else args.indexed / mode) / "campaign.json"
        manifests[mode] = read(path) if path.exists() else {"jobs": []}
    jobs = {(mode, j["dataset"], j["method"]): j
            for mode, manifest in manifests.items() for j in manifest["jobs"]}

    def result(mode, dataset, method):
        job = jobs.get((mode, dataset, method))
        if not job:
            return None, None
        path = Path(job["result"])
        return (read(path), str(path.resolve())) if path.exists() else (None, str(path.resolve()))

    def successful(data):
        count = data["configuration"]["execution_repeats"]
        assert count == 3, count
        found = {}
        assert len({r["index"] for r in data["rows"]}) == len(data["rows"])
        for row in data["rows"]:
            runs = row.get("end_to_end", [])
            if len(runs) != count or any(e["status"] != "ok" for e in runs):
                continue
            for run in runs:
                assert run["optimizer"] == "native_duckdb_injected"
                assert run["native_engine"]["disabled_optimizers"] == ""
                assert math.isfinite(run["total_seconds"]) and run["total_seconds"] > 0
                # Early JOB BN artifacts predate explicit truth-result metadata.
                assert run.get("truth_verified") is not False
                if "result_count" in run:
                    assert int(run["result_count"]) == int(row["truth"])
            found[row["index"]] = row
        return found

    rows = []
    for dataset, variants in VARIANTS.items():
        for method, label in variants:
            for mode in MODES:
                pg, pgpath = result(mode, dataset, "postgres")
                fj, fjpath = result(mode, dataset, method)
                row = dict(dataset=dataset, dataset_label=LABELS[dataset],
                           method=method, variant=label, index_mode=mode,
                           postgres_result=pgpath, factorjoin_result=fjpath)
                rows.append(row)
                if pg is None or fj is None:
                    row.update(status="unavailable", reason="; ".join(
                        f"Missing {name} result" for name, data in [("PostgreSQL", pg), ("FactorJoin", fj)]
                        if data is None))
                    continue
                assert pg["total_query_count"] == fj["total_query_count"]
                assert pg["workload_sha256"] == fj["workload_sha256"]
                a, b = successful(pg), successful(fj)
                matched = sorted(a.keys() & b.keys())
                row.update(total_queries=pg["total_query_count"],
                           postgres_successful=len(a), factorjoin_successful=len(b),
                           matched_queries=len(matched),
                           postgres_unmatched_indices=sorted(a.keys() - b.keys()),
                           factorjoin_unmatched_indices=sorted(b.keys() - a.keys()),
                           postgres_failed_indices=sorted(r["index"] for r in pg["rows"] if r["index"] not in a),
                           factorjoin_failed_indices=sorted(r["index"] for r in fj["rows"] if r["index"] not in b),
                           factorjoin_implementation=fj.get("metrics", {}),
                           pairs=[])
                if not matched:
                    row.update(status="unavailable", reason="No matched successful queries")
                    continue
                for index in matched:
                    assert (a[index]["sql"], a[index]["truth"]) == (b[index]["sql"], b[index]["truth"])
                    pair = dict(index=index, truth=a[index]["truth"], sql=a[index]["sql"])
                    for name, query in [("postgres", a[index]), ("factorjoin", b[index])]:
                        runs = query["end_to_end"]
                        times = [e["total_seconds"] for e in runs]
                        pair[name + "_repetitions_seconds"] = times
                        pair[name + "_mean_seconds"] = statistics.mean(times)
                        pair[name + "_median_seconds"] = statistics.median(times)
                        pair[name + "_missing_explicit_truth_metadata"] = sum(
                            "truth_verified" not in e and "result_count" not in e for e in runs)
                    row["pairs"].append(pair)
                row["status"] = "full_workload" if len(matched) == row["total_queries"] else "matched_subset"
                for aggregate in ("mean", "median"):
                    pg_total = math.fsum(p["postgres_" + aggregate + "_seconds"] for p in row["pairs"])
                    fj_total = math.fsum(p["factorjoin_" + aggregate + "_seconds"] for p in row["pairs"])
                    row[aggregate] = dict(postgres_total_seconds=pg_total, factorjoin_total_seconds=fj_total,
                                          speedup=pg_total / fj_total,
                                          time_reduction_percent=100 * (1 - fj_total / pg_total))
                row["missing_explicit_truth_metadata_repetitions"] = {
                    name: sum(p[name + "_missing_explicit_truth_metadata"] for p in row["pairs"])
                    for name in ("postgres", "factorjoin")}

    # Verify every selected manifest and raw result stayed unchanged while computing.
    for path, digest in inputs.items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest, path
    doc = dict(created_utc=datetime.now(timezone.utc).isoformat(),
               formula="speedup = sum(PG per-query E2E) / sum(FactorJoin per-query E2E); >1 favors FactorJoin",
               primary_aggregation="Arithmetic mean of 3 successful E2E repetitions per query, then sum across matched queries (paper convention)",
               secondary_aggregation="Median of 3 successful E2E repetitions per query, then sum (existing native reports convention)",
               timing="Fresh CE and injection bridge + native DuckDB optimization + execution; setup/loading/training/index construction excluded",
               scope="Both methods execute with native DuckDB. PostgreSQL supplies estimates. No execution reruns or source result edits.",
               legacy_note="No-index JOB-light BN has 210 successful native repetitions but predates explicit truth_verified/result_count fields. Included with this limitation, rather than incorrectly counting coverage as zero.",
               snapshot_note="Only manifest-selected existing results are used; missing result files remain unavailable. Separate runs/cohorts, not randomized paired timing trials.",
               inputs_sha256=inputs, source_results_preserved=True, rows=rows)
    (args.output / "comparison.json").write_text(json.dumps(doc, indent=2, allow_nan=False) + "\n")
    fields = ["dataset", "variant", "index_mode", "status", "matched_queries", "total_queries",
              "postgres_total_seconds", "factorjoin_total_seconds", "speedup", "time_reduction_percent",
              "median_based_speedup", "postgres_result", "factorjoin_result", "reason"]
    with (args.output / "comparison.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            flat = {k: row.get(k) for k in fields}
            flat.update(row.get("mean", {}))
            flat["median_based_speedup"] = row.get("median", {}).get("speedup")
            writer.writerow(flat)
    lines = ["# FactorJoin vs PostgreSQL estimates: native DuckDB workload totals", "",
             doc["formula"], "", doc["primary_aggregation"] + ".", "", doc["timing"] + ".", "",
             "| Dataset | FactorJoin | Indexes | Matched queries | PG total s | FJ total s | Speedup | Time reduction | Median-based speedup |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        if "mean" not in r:
            continue
        m = r["mean"]
        lines.append(f"| {r['dataset_label']} | {r['variant']} | {MODES[r['index_mode']]} | {r['matched_queries']}/{r['total_queries']} | {m['postgres_total_seconds']:.6f} | {m['factorjoin_total_seconds']:.6f} | {m['speedup']:.4f}× | {m['time_reduction_percent']:+.2f}% | {r['median']['speedup']:.4f}× |")
    lines += ["", "Unavailable comparisons:", ""]
    for r in rows:
        if r["status"] == "unavailable":
            lines.append(f"- {r['dataset_label']}, {r['variant']}, {MODES[r['index_mode']]}: {r['reason']}.")
    lines += ["", "JOB sampling uses 69/70 matching queries: zero-based query 16 fails original FactorJoin estimation (NaN). Its PostgreSQL runtime is excluded too. This is a subset comparison, not a full-workload total.", "",
              doc["legacy_note"], "", doc["snapshot_note"], "",
              "PK and PK+FK describe DuckDB execution indexes; PostgreSQL CE reloads the saved baseline statistics. JOB-light retains only title.id as PK plus five movie_id FK indexes.", "",
              "All source hashes were checked unchanged after analysis. Raw provenance, per-query repetitions, and both aggregation conventions are in comparison.json."]
    (args.output / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

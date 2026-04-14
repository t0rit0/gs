#!/usr/bin/env python
"""
Experiment 5: EntityGraph Serialization and Cache Performance

Measures serialization/deserialization latency, JSON payload size,
and LRU cache hit rate under simulated concurrent access.

Standalone (no running backend needed).

Usage:
    uv run python scripts/eval/eval_serialization_cache.py [--trials 10] [--output-dir scripts/eval/results]
"""

import json
import os
import random
import statistics
import sys
import time
import uuid

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.eval.eval_common import (
    create_synthetic_entity_graph,
    db_create_patient,
    db_delete_patient,
    make_parser,
    print_summary_table,
    save_results,
    setup_logging,
)


def run_serialization_benchmarks(
    graph_sizes: list[int], n_trials: int, logger
) -> list[dict]:
    """Benchmark serialization/deserialization across graph sizes."""
    from backend.database.base import SessionLocal, init_database
    from backend.services.entity_graph_manager import EntityGraphManager

    init_database()
    results = []

    for size in graph_sizes:
        for trial in range(n_trials):
            eg = create_synthetic_entity_graph(size)
            egm = EntityGraphManager(cache_size=100)

            # Serialize
            t0 = time.time()
            serialized = egm._serialize_entity_graph(eg)
            t_serialize = (time.time() - t0) * 1000

            # JSON size
            json_str = json.dumps(serialized, default=str)
            json_size_kb = len(json_str.encode("utf-8")) / 1024

            # Deserialize (needs a patient_id for model loading)
            with SessionLocal() as db:
                patient_id = db_create_patient(
                    db, name=f"SerDes_{size}_{trial}"
                )

            t0 = time.time()
            deserialized = egm._deserialize_entity_graph(
                serialized, patient_id, "Hypertension diagnosis"
            )
            t_deserialize = (time.time() - t0) * 1000

            # Verify roundtrip
            actual_nodes = deserialized.entity_graph.number_of_nodes()
            assert actual_nodes == size, (
                f"Roundtrip mismatch: expected {size}, got {actual_nodes}"
            )

            results.append(
                {
                    "size": size,
                    "trial": trial,
                    "serialize_ms": round(t_serialize, 2),
                    "deserialize_ms": round(t_deserialize, 2),
                    "json_size_kb": round(json_size_kb, 2),
                    "node_count_verified": actual_nodes,
                }
            )
            logger.info(
                f"size={size}, trial={trial}: "
                f"ser={t_serialize:.1f}ms, des={t_deserialize:.1f}ms, "
                f"json={json_size_kb:.1f}KB"
            )

            # Cleanup
            with SessionLocal() as db:
                db_delete_patient(db, patient_id)

    return results


def run_cache_simulation(
    concurrency_levels: list[int], n_accesses: int = 100, logger=None
) -> list[dict]:
    """Simulate cache hit rate under different concurrency levels."""
    from backend.services.entity_graph_manager import EntityGraphManager

    results = []
    cache_size = 100

    for concurrency in concurrency_levels:
        egm = EntityGraphManager(cache_size=cache_size)

        # Pre-populate cache with synthetic graphs
        conv_ids = [str(uuid.uuid4()) for _ in range(concurrency)]
        for cid in conv_ids:
            eg = create_synthetic_entity_graph(25)
            egm._cache[cid] = eg

        hits = 0
        misses = 0

        for _ in range(n_accesses):
            # 80% chance to access existing conversation, 20% new
            if random.random() < 0.8:
                access_id = random.choice(conv_ids)
            else:
                access_id = str(uuid.uuid4())

            if access_id in egm._cache:
                hits += 1
            else:
                misses += 1

        hit_rate = hits / n_accesses * 100 if n_accesses > 0 else 0

        results.append(
            {
                "concurrency": concurrency,
                "cache_size": cache_size,
                "total_accesses": n_accesses,
                "hits": hits,
                "misses": misses,
                "hit_rate_pct": round(hit_rate, 1),
            }
        )
        if logger:
            logger.info(
                f"concurrency={concurrency}: "
                f"hits={hits}, misses={misses}, hit_rate={hit_rate:.1f}%"
            )

    return results


def compute_summary(trials: list[dict], graph_sizes: list[int]) -> dict:
    """Compute mean +/- std for each graph size."""
    summary = {}
    for size in graph_sizes:
        size_trials = [t for t in trials if t["size"] == size]
        if not size_trials:
            continue
        ser_vals = [t["serialize_ms"] for t in size_trials]
        des_vals = [t["deserialize_ms"] for t in size_trials]
        json_vals = [t["json_size_kb"] for t in size_trials]
        summary[str(size)] = {
            "serialize_ms_mean": round(statistics.mean(ser_vals), 1),
            "serialize_ms_std": (
                round(statistics.stdev(ser_vals), 1) if len(ser_vals) > 1 else 0.0
            ),
            "deserialize_ms_mean": round(statistics.mean(des_vals), 1),
            "deserialize_ms_std": (
                round(statistics.stdev(des_vals), 1) if len(des_vals) > 1 else 0.0
            ),
            "json_size_kb_mean": round(statistics.mean(json_vals), 1),
            "json_size_kb_std": (
                round(statistics.stdev(json_vals), 1) if len(json_vals) > 1 else 0.0
            ),
        }
    return summary


def main():
    parser = make_parser(
        "serialization_cache",
        "EntityGraph serialization/deserialization and cache performance benchmarks",
    )
    args = parser.parse_args()
    logger = setup_logging("eval_serialization_cache")

    graph_sizes = [10, 25, 50, 100]
    concurrency_levels = [5, 10, 20]

    print("=" * 60)
    print("Experiment 5: EntityGraph Serialization & Cache Performance")
    print("=" * 60)

    # Part 1: Serialization benchmarks
    print("\n--- Part 1: Serialization/Deserialization Benchmarks ---")
    ser_results = run_serialization_benchmarks(graph_sizes, args.trials, logger)
    summary = compute_summary(ser_results, graph_sizes)

    # Print serialization table
    rows = []
    for size in graph_sizes:
        s = summary.get(str(size), {})
        rows.append(
            [
                str(size),
                f"{s.get('serialize_ms_mean', 0):.1f} +/- {s.get('serialize_ms_std', 0):.1f}",
                f"{s.get('deserialize_ms_mean', 0):.1f} +/- {s.get('deserialize_ms_std', 0):.1f}",
                f"{s.get('json_size_kb_mean', 0):.1f} +/- {s.get('json_size_kb_std', 0):.1f}",
            ]
        )
    print_summary_table(
        f"Serialization Performance (N={args.trials} trials per size)",
        ["Graph Nodes", "Serialize (ms)", "Deserialize (ms)", "JSON Size (KB)"],
        rows,
    )

    # Part 2: Cache simulation
    print("--- Part 2: Cache Hit Rate Simulation ---")
    cache_results = run_cache_simulation(concurrency_levels, n_accesses=100, logger=logger)

    cache_rows = []
    for cr in cache_results:
        cache_rows.append(
            [
                str(cr["concurrency"]),
                str(cr["cache_size"]),
                str(cr["total_accesses"]),
                f"{cr['hit_rate_pct']:.1f}%",
            ]
        )
    print_summary_table(
        "LRU Cache Hit Rate (100 simulated accesses)",
        ["Concurrent Convos", "Cache Size", "Accesses", "Hit Rate"],
        cache_rows,
    )

    # Save all results
    results = {
        "experiment": "serialization_cache",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "graph_sizes": graph_sizes,
        "concurrency_levels": concurrency_levels,
        "trials_per_size": args.trials,
        "trials": ser_results,
        "summary": summary,
        "cache_simulation": cache_results,
    }
    path = save_results(results, args.output_dir, "serialization_cache.json")
    print(f"Results saved to {path}")


if __name__ == "__main__":
    main()

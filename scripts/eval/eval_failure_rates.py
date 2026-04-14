#!/usr/bin/env python
"""
Experiment 6: Failure Rate Measurements

Measures:
1. Intent analysis retry rate per 100 turns (via API)
2. Cache miss rate under concurrent load (standalone)
3. Serialization failure count across graph sizes (standalone)

Hybrid mode: Part 1 requires running backend, Parts 2-3 are standalone.

Usage:
    uv run python scripts/eval/eval_failure_rates.py [--trials 10] [--api-url http://localhost:8000]
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.eval.eval_common import (
    api_agent_chat,
    api_create_agent_conversation,
    api_create_patient,
    api_delete_patient,
    api_end_conversation,
    create_synthetic_entity_graph,
    db_create_patient,
    db_delete_patient,
    make_parser,
    print_summary_table,
    save_results,
    setup_logging,
)

# 10 messages simulating a diagnostic conversation
CONVERSATION_MESSAGES = [
    "Hello",
    "I have been having headaches",
    "My blood pressure is about 145 over 90",
    "I feel dizzy sometimes",
    "I smoke about 5 cigarettes a day",
    "I take amlodipine",
    "No diabetes",
    "My father had hypertension",
    "I exercise sometimes",
    "Thank you",
]


def measure_retry_rate(
    api_url: str, n_conversations: int, logger
) -> dict:
    """Run conversations and estimate retry counts from latency patterns."""
    cleanup_ids = []
    total_turns = 0
    total_retries = 0
    details = []

    for conv_idx in range(n_conversations):
        from scripts.eval.eval_common import make_sample_patient_data

        patient_data = make_sample_patient_data(suffix=f"_fail_{conv_idx}")
        patient = api_create_patient(api_url, patient_data)
        cleanup_ids.append(patient["patient_id"])

        conv = api_create_agent_conversation(api_url, patient["patient_id"])
        conv_id = conv["conversation_id"]

        conv_turns = 0
        conv_retries = 0

        for msg in CONVERSATION_MESSAGES:
            try:
                t0 = time.time()
                resp = api_agent_chat(api_url, conv_id, msg)
                t_elapsed = time.time() - t0
                conv_turns += 1

                # Estimate retries from latency
                # Normal intent analysis: 1-3s; retry adds ~3-6s per retry
                if t_elapsed > 8.0:
                    conv_retries += 2
                elif t_elapsed > 5.0:
                    conv_retries += 1

                if resp.get("accomplish"):
                    break

            except Exception as e:
                conv_retries += 1
                conv_turns += 1
                logger.warning(f"Turn failed in conv {conv_idx}: {e}")

        api_end_conversation(api_url, conv_id)

        retry_rate = conv_retries / conv_turns * 100 if conv_turns > 0 else 0
        details.append(
            {
                "conversation": conv_idx,
                "turns": conv_turns,
                "retries_estimated": conv_retries,
                "retry_rate_per_100": round(retry_rate, 1),
            }
        )
        total_turns += conv_turns
        total_retries += conv_retries

    overall_rate = (
        total_retries / total_turns * 100 if total_turns > 0 else 0
    )

    # Cleanup
    import contextlib

    for pid in cleanup_ids:
        with contextlib.suppress(Exception):
            api_delete_patient(api_url, pid)

    return {
        "total_turns": total_turns,
        "total_retries_estimated": total_retries,
        "overall_retry_rate_per_100": round(overall_rate, 2),
        "per_conversation": details,
    }


def measure_cache_miss_under_load(_n_trials: int, logger) -> list[dict]:
    """Simulate cache access under different sizes and access patterns."""
    from backend.database.base import init_database
    from backend.services.entity_graph_manager import EntityGraphManager

    init_database()

    cache_sizes = [5, 10, 20]
    access_counts = [10, 50, 100, 200]
    results = []

    for cache_size in cache_sizes:
        for n_accesses in access_counts:
            egm = EntityGraphManager(cache_size=cache_size)
            hits = 0
            misses = 0

            for i in range(n_accesses):
                cid = f"conv_{i}"

                if cid in egm._cache:
                    hits += 1
                else:
                    misses += 1
                    eg = create_synthetic_entity_graph(20)
                    if len(egm._cache) >= egm.cache_size:
                        oldest_key = next(iter(egm._cache))
                        del egm._cache[oldest_key]
                    egm._cache[cid] = eg

            hit_rate = hits / n_accesses * 100 if n_accesses > 0 else 0
            results.append(
                {
                    "cache_size": cache_size,
                    "accesses": n_accesses,
                    "hits": hits,
                    "misses": misses,
                    "hit_rate_pct": round(hit_rate, 1),
                }
            )
            logger.info(
                f"cache_size={cache_size}, accesses={n_accesses}: "
                f"hit_rate={hit_rate:.1f}%"
            )

    return results


def measure_serialization_failures(n_trials: int, logger) -> dict:
    """Attempt serialization/deserialization across sizes and count failures."""
    from backend.database.base import SessionLocal, init_database
    from backend.services.entity_graph_manager import EntityGraphManager

    init_database()

    sizes = [10, 25, 50, 100, 200]
    failures = 0
    successes = 0
    details = []

    for size in sizes:
        for trial in range(n_trials):
            try:
                eg = create_synthetic_entity_graph(size)
                egm = EntityGraphManager(cache_size=100)

                serialized = egm._serialize_entity_graph(eg)

                with SessionLocal() as db:
                    patient_id = db_create_patient(
                        db, name=f"SerFail_{size}_{trial}"
                    )

                deserialized = egm._deserialize_entity_graph(
                    serialized, patient_id, "Hypertension diagnosis"
                )

                actual = deserialized.entity_graph.number_of_nodes()
                assert actual == size
                successes += 1
                details.append(
                    {"size": size, "trial": trial, "status": "success"}
                )

                with SessionLocal() as db:
                    db_delete_patient(db, patient_id)

            except Exception as e:
                failures += 1
                details.append(
                    {
                        "size": size,
                        "trial": trial,
                        "status": "failed",
                        "error": str(e),
                    }
                )
                logger.warning(
                    f"Serialization failure at size={size}, trial={trial}: {e}"
                )

    total = successes + failures
    return {
        "total_attempts": total,
        "successes": successes,
        "failures": failures,
        "failure_rate_pct": (
            round(failures / total * 100, 1) if total > 0 else 0
        ),
        "details": details,
    }


def main():
    parser = make_parser(
        "failure_rates",
        "Failure rate measurements: retry rates, cache misses, serialization failures",
    )
    args = parser.parse_args()
    logger = setup_logging("eval_failure_rates")

    print("=" * 60)
    print("Experiment 6: Failure Rate Measurements")
    print("=" * 60)

    # Part 1: Retry rate (API-based)
    print("\n--- Part 1: Intent Analysis Retry Rate ---")
    try:
        retry_results = measure_retry_rate(args.api_url, args.trials, logger)
        retry_rows = [[
            str(retry_results["total_turns"]),
            str(retry_results["total_retries_estimated"]),
            f"{retry_results['overall_retry_rate_per_100']:.2f}%",
        ]]
        print_summary_table(
            "Retry Rate (estimated from latency)",
            ["Total Turns", "Estimated Retries", "Rate per 100 Turns"],
            retry_rows,
        )
    except Exception as e:
        logger.error(f"Retry rate measurement failed: {e}")
        retry_results = {"error": str(e)}

    # Part 2: Cache miss rate (standalone)
    print("--- Part 2: Cache Miss Rate Under Load ---")
    cache_results = measure_cache_miss_under_load(args.trials, logger)
    cache_rows = [
        [
            str(cr["cache_size"]),
            str(cr["accesses"]),
            str(cr["misses"]),
            f"{100 - cr['hit_rate_pct']:.1f}%",
        ]
        for cr in cache_results
    ]
    print_summary_table(
        "Cache Miss Rate Under Simulated Load",
        ["Cache Size", "Accesses", "Misses", "Miss Rate"],
        cache_rows,
    )

    # Part 3: Serialization failures (standalone)
    print("--- Part 3: Serialization Failure Count ---")
    ser_results = measure_serialization_failures(args.trials, logger)
    ser_rows = [[
        str(ser_results["total_attempts"]),
        str(ser_results["successes"]),
        str(ser_results["failures"]),
        f"{ser_results['failure_rate_pct']:.1f}%",
    ]]
    print_summary_table(
        "Serialization Failure Count",
        ["Total Attempts", "Successes", "Failures", "Failure Rate"],
        ser_rows,
    )

    # Save all results
    results = {
        "experiment": "failure_rates",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "retry_rates": retry_results,
        "cache_miss_rates": cache_results,
        "serialization_failures": ser_results,
    }
    path = save_results(results, args.output_dir, "failure_rates.json")
    print(f"Results saved to {path}")


if __name__ == "__main__":
    main()

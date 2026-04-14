#!/usr/bin/env python
"""
Experiment 3: Metric Preset Injection Coverage

Measures how many preset nodes are created, how many entity nodes receive
propagated values, and the coverage ratio across patients with varying
numbers of health metric records (0, 3, 5, 10, 20).

Standalone (no running backend needed).

Usage:
    uv run python scripts/eval/eval_preset_coverage.py [--trials 20] [--output-dir scripts/eval/results]
"""

import os
import statistics
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.eval.eval_common import (
    db_create_metric_records,
    db_create_patient,
    db_delete_patient,
    make_parser,
    print_summary_table,
    save_results,
    setup_logging,
)


def run_coverage_experiment(
    metric_counts: list[int], n_trials: int, logger
) -> list[dict]:
    """Run preset injection coverage experiment."""
    from backend.database.base import SessionLocal, init_database
    from backend.services.entity_graph_manager import EntityGraphManager

    init_database()
    results = []

    for metric_count in metric_counts:
        for trial in range(n_trials):
            with SessionLocal() as db:
                # Create patient with metric records
                patient_id = db_create_patient(
                    db,
                    name=f"PCov_{metric_count}_{trial}",
                    medical_history_text="Hypertension for 5 years",
                )

                if metric_count > 0:
                    db_create_metric_records(db, patient_id, metric_count)

                conv_id = str(uuid.uuid4())

                # Create EntityGraph (triggers preset injection)
                egm = EntityGraphManager(cache_size=100)
                t0 = time.time()
                eg = egm.get_or_create(
                    conv_id, patient_id, "Hypertension diagnosis"
                )
                t_elapsed = (time.time() - t0) * 1000

                if eg is None:
                    logger.error(
                        f"EntityGraph creation failed for {patient_id}"
                    )
                    db_delete_patient(db, patient_id)
                    continue

                # Count preset nodes in relation_graph
                # (presets are removed from entity_graph but stay in relation_graph)
                preset_nodes_in_relation = sum(
                    1
                    for _, d in eg.relation_graph.nodes(data=True)
                    if d.get("source") == "preset"
                )

                # Count entity nodes with values (non-preset, value present)
                total_nodes = eg.entity_graph.number_of_nodes()
                nodes_with_value = sum(
                    1
                    for _, d in eg.entity_graph.nodes(data=True)
                    if d.get("value") and d.get("source") != "preset"
                )

                # Coverage ratio
                coverage = (
                    nodes_with_value / max(preset_nodes_in_relation, 1)
                    if preset_nodes_in_relation > 0
                    else 0
                )

                results.append(
                    {
                        "metric_count": metric_count,
                        "trial": trial,
                        "preset_nodes_created": preset_nodes_in_relation,
                        "nodes_propagated": nodes_with_value,
                        "total_entity_nodes": total_nodes,
                        "coverage_ratio": round(coverage, 4),
                        "injection_latency_ms": round(t_elapsed, 1),
                    }
                )
                logger.info(
                    f"metrics={metric_count}, trial={trial}: "
                    f"presets={preset_nodes_in_relation}, "
                    f"propagated={nodes_with_value}, "
                    f"coverage={coverage:.2%}, "
                    f"latency={t_elapsed:.0f}ms"
                )

                # Cleanup
                egm.invalidate(conv_id)
                db_delete_patient(db, patient_id)

    return results


def compute_summary(trials: list[dict], metric_counts: list[int]) -> dict:
    """Compute mean +/- std for each metric count group."""
    summary = {}
    for count in metric_counts:
        group = [t for t in trials if t["metric_count"] == count]
        if not group:
            continue
        presets = [t["preset_nodes_created"] for t in group]
        propagated = [t["nodes_propagated"] for t in group]
        coverage = [t["coverage_ratio"] for t in group]
        latency = [t["injection_latency_ms"] for t in group]

        def _stats(vals):
            return {
                "mean": round(statistics.mean(vals), 2),
                "std": round(statistics.stdev(vals), 2) if len(vals) > 1 else 0.0,
            }

        summary[str(count)] = {
            "presets_created": _stats(presets),
            "nodes_propagated": _stats(propagated),
            "coverage_ratio": _stats(coverage),
            "injection_latency_ms": _stats(latency),
        }
    return summary


def main():
    parser = make_parser(
        "preset_coverage",
        "Metric preset injection coverage across varying patient metric counts",
    )
    args = parser.parse_args()
    logger = setup_logging("eval_preset_coverage")

    metric_counts = [0, 3, 5, 10, 20]

    print("=" * 60)
    print("Experiment 3: Metric Preset Injection Coverage")
    print("=" * 60)

    trials = run_coverage_experiment(metric_counts, args.trials, logger)
    summary = compute_summary(trials, metric_counts)

    # Print coverage table
    rows = []
    for count in metric_counts:
        s = summary.get(str(count), {})
        presets = s.get("presets_created", {})
        propagated = s.get("nodes_propagated", {})
        coverage = s.get("coverage_ratio", {})

        if count == 0:
            rows.append(
                [
                    "0 metrics",
                    f"{presets.get('mean', 0):.1f} +/- {presets.get('std', 0):.1f}",
                    "---",
                    "---",
                ]
            )
        else:
            cov_pct = coverage.get("mean", 0) * 100
            cov_std = coverage.get("std", 0) * 100
            rows.append(
                [
                    f"{count} metrics",
                    f"{presets.get('mean', 0):.1f} +/- {presets.get('std', 0):.1f}",
                    f"{propagated.get('mean', 0):.1f} +/- {propagated.get('std', 0):.1f}",
                    f"{cov_pct:.1f}% +/- {cov_std:.1f}%",
                ]
            )

    print_summary_table(
        f"Preset Injection Coverage (N={args.trials} initializations per group)",
        ["Patient Records", "Presets Created", "Nodes Propagated", "Coverage"],
        rows,
    )

    # Save results
    results = {
        "experiment": "preset_coverage",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "metric_counts": metric_counts,
        "trials_per_group": args.trials,
        "trials": trials,
        "summary": summary,
    }
    path = save_results(results, args.output_dir, "preset_coverage.json")
    print(f"Results saved to {path}")


if __name__ == "__main__":
    main()

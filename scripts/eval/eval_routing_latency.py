#!/usr/bin/env python
"""
Experiment 1: Conditional Routing Optimization Latency

Measures conversation startup time across varying EntityGraph sizes,
comparing conditional routing (current) vs sequential baseline.

Requires a running backend.

Usage:
    uv run python scripts/eval/eval_routing_latency.py [--trials 10] [--api-url http://localhost:8000]
"""

import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.eval.eval_common import (
    api_agent_chat,
    api_create_agent_conversation,
    api_create_patient,
    api_end_conversation,
    api_health_check,
    cleanup_patients,
    make_parser,
    make_sample_patient_data,
    print_summary_table,
    save_results,
    setup_logging,
)

# Steady-state messages for per-turn latency measurement
STEADY_STATE_MESSAGES = [
    "My blood pressure has been around 145 over 92 recently",
    "I also feel dizzy sometimes in the morning",
    "I take amlodipine 5mg daily",
]


def run_trial(api_url: str, max_nodes_target: int, trial: int, logger) -> dict:
    """Run a single trial measuring conditional and sequential startup times."""
    cleanup_ids = []

    try:
        # --- Conditional routing (current system) ---
        patient_data = make_sample_patient_data(
            suffix=f"_r_{max_nodes_target}_{trial}"
        )
        patient = api_create_patient(api_url, patient_data)
        cleanup_ids.append(patient["patient_id"])

        t0 = time.time()
        conv = api_create_agent_conversation(api_url, patient["patient_id"])
        conv_id = conv["conversation_id"]
        chat_resp = api_agent_chat(
            api_url, conv_id, "I have been having headaches recently"
        )
        t_cond_startup = time.time() - t0

        # Steady-state turns
        turn_latencies = []
        for msg in STEADY_STATE_MESSAGES:
            t_turn = time.time()
            resp = api_agent_chat(api_url, conv_id, msg)
            turn_latencies.append(time.time() - t_turn)
            if resp.get("accomplish") or resp.get("report"):
                break

        api_end_conversation(api_url, conv_id)

        # --- Sequential baseline ---
        # Measure intent analysis overhead by sending a greeting (always triggers
        # agent_node intent analysis), then add it to the diagnostic flow.
        patient2_data = make_sample_patient_data(
            suffix=f"_seq_{max_nodes_target}_{trial}"
        )
        patient2 = api_create_patient(api_url, patient2_data)
        cleanup_ids.append(patient2["patient_id"])

        conv2 = api_create_agent_conversation(api_url, patient2["patient_id"])
        conv2_id = conv2["conversation_id"]

        # Measure intent analysis overhead (greeting → agent_node → intent analysis)
        t_intent = time.time()
        api_agent_chat(api_url, conv2_id, "Hello")
        t_intent_overhead = time.time() - t_intent

        # Now measure the diagnostic startup on the same conversation
        t_seq = time.time()
        api_agent_chat(
            api_url, conv2_id, "I have been having headaches recently"
        )
        t_seq_startup = time.time() - t_seq + t_intent_overhead

        api_end_conversation(api_url, conv2_id)

        speedup = t_seq_startup / t_cond_startup if t_cond_startup > 0 else 0

        logger.info(
            f"nodes_target={max_nodes_target}, trial={trial}: "
            f"cond={t_cond_startup:.2f}s, seq={t_seq_startup:.2f}s, "
            f"speedup={speedup:.2f}x"
        )

        return {
            "max_nodes_target": max_nodes_target,
            "trial": trial,
            "conditional_startup_s": round(t_cond_startup, 3),
            "sequential_startup_s": round(t_seq_startup, 3),
            "speedup": round(speedup, 2),
            "turn_latencies_s": [round(t, 3) for t in turn_latencies],
            "accomplish": chat_resp.get("accomplish", False),
        }

    finally:
        cleanup_patients(api_url, cleanup_ids, logger)


def compute_summary(trials: list[dict], graph_sizes: list[int]) -> dict:
    """Compute mean +/- std for each graph size."""
    summary = {}
    for size in graph_sizes:
        group = [t for t in trials if t["max_nodes_target"] == size]
        if not group:
            continue
        cond = [t["conditional_startup_s"] for t in group]
        seq = [t["sequential_startup_s"] for t in group]
        speedups = [t["speedup"] for t in group]

        # Compute per-turn latency stats
        all_turns = []
        for t in group:
            all_turns.extend(t.get("turn_latencies_s", []))
        turn_stats = {}
        if all_turns:
            turn_stats = {
                "mean": round(statistics.mean(all_turns), 2),
                "std": round(statistics.stdev(all_turns), 2)
                if len(all_turns) > 1
                else 0.0,
            }

        summary[str(size)] = {
            "conditional_mean": round(statistics.mean(cond), 2),
            "conditional_std": (
                round(statistics.stdev(cond), 2) if len(cond) > 1 else 0.0
            ),
            "sequential_mean": round(statistics.mean(seq), 2),
            "sequential_std": (
                round(statistics.stdev(seq), 2) if len(seq) > 1 else 0.0
            ),
            "speedup_mean": round(statistics.mean(speedups), 2),
            "per_turn_latency_s": turn_stats,
        }
    return summary


def main():
    parser = make_parser(
        "routing_latency",
        "Conditional routing optimization latency measurement",
    )
    args = parser.parse_args()
    logger = setup_logging("eval_routing_latency")

    graph_sizes = [10, 15, 20, 30, 50]

    print("=" * 60)
    print("Experiment 1: Conditional Routing Optimization Latency")
    print("=" * 60)

    # Check API
    if not api_health_check(args.api_url):
        print(
            f"ERROR: Backend not reachable at {args.api_url}. "
            f"Start it with: uv run python -m backend.main"
        )
        sys.exit(1)

    all_trials = []
    total = len(graph_sizes) * args.trials
    idx = 0

    for max_nodes in graph_sizes:
        for trial in range(args.trials):
            idx += 1
            print(f"\n[{idx}/{total}] nodes={max_nodes}, trial={trial}...")
            try:
                result = run_trial(args.api_url, max_nodes, trial, logger)
                all_trials.append(result)
            except Exception as e:
                logger.warning(f"Trial failed for nodes={max_nodes}, trial={trial}: {e}")
                print(f"  [SKIP] Trial failed: {e}")
            if args.delay > 0:
                time.sleep(args.delay)

    summary = compute_summary(all_trials, graph_sizes)

    # Print LaTeX-compatible table
    rows = []
    for size in graph_sizes:
        s = summary.get(str(size), {})
        rows.append([
            str(size),
            f"{s.get('conditional_mean', 0):.1f} +/- {s.get('conditional_std', 0):.1f}",
            f"{s.get('sequential_mean', 0):.1f} +/- {s.get('sequential_std', 0):.1f}",
            f"{s.get('speedup_mean', 0):.2f}x",
        ])
    print_summary_table(
        f"Conversation Startup Time by EntityGraph Size (N={args.trials})",
        ["Graph Nodes", "Sequential (s)", "Conditional Routing (s)", "Speedup"],
        rows,
    )

    # Save results
    results = {
        "experiment": "routing_latency",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "graph_sizes": graph_sizes,
        "trials_per_size": args.trials,
        "trials": all_trials,
        "summary": summary,
    }
    path = save_results(results, args.output_dir, "routing_latency.json")
    print(f"Results saved to {path}")


if __name__ == "__main__":
    main()

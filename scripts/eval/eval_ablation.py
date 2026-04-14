#!/usr/bin/env python
"""
Experiment 2: Ablation Study

Isolates each optimization's contribution to conversation startup time:
(A) Full system
(B) w/o conditional routing (sequential mode)
(C) w/o metric preset injection
(D) w/o LRU cache (cache_size=1)

Hybrid: (A,B) via API, (C,D) via direct DB/service access.

Usage:
    uv run python scripts/eval/eval_ablation.py [--trials 10] [--api-url http://localhost:8000]
"""

import os
import statistics
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.eval.eval_common import (
    api_agent_chat,
    api_create_agent_conversation,
    api_create_patient,
    api_end_conversation,
    cleanup_patients,
    db_create_patient,
    db_delete_patient,
    make_parser,
    make_sample_patient_data,
    print_summary_table,
    save_results,
    setup_logging,
)

CONFIGURATIONS = ["full", "no_routing", "no_presets", "no_cache"]
CONFIG_LABELS = {
    "full": "Full system (A)",
    "no_routing": "w/o conditional routing (B)",
    "no_presets": "w/ metric presets (C)",
    "no_cache": "w/o in-memory cache (D)",
}


def run_full(api_url: str, trial: int, logger) -> dict:
    """Config (A): Full system via API."""
    cleanup_ids = []
    try:
        patient_data = make_sample_patient_data(suffix=f"_abl_full_{trial}")
        patient = api_create_patient(api_url, patient_data)
        cleanup_ids.append(patient["patient_id"])

        t0 = time.time()
        conv = api_create_agent_conversation(api_url, patient["patient_id"])
        api_agent_chat(
            api_url,
            conv["conversation_id"],
            "I have been having headaches recently",
        )
        t_startup = time.time() - t0

        api_end_conversation(api_url, conv["conversation_id"])
        return {"startup_time_s": round(t_startup, 3)}
    finally:
        cleanup_patients(api_url, cleanup_ids, logger)


def run_no_routing(api_url: str, trial: int, logger) -> dict:
    """Config (B): Sequential mode -- greeting forces agent_node first."""
    cleanup_ids = []
    try:
        patient_data = make_sample_patient_data(suffix=f"_abl_noroute_{trial}")
        patient = api_create_patient(api_url, patient_data)
        cleanup_ids.append(patient["patient_id"])

        t0 = time.time()
        conv = api_create_agent_conversation(api_url, patient["patient_id"])
        conv_id = conv["conversation_id"]

        # Greeting forces intent analysis through agent_node
        api_agent_chat(api_url, conv_id, "Hello")
        # Then diagnostic message (still goes through agent_node since
        # workflow state is incomplete after greeting)
        api_agent_chat(
            api_url, conv_id, "I have been having headaches recently"
        )
        t_startup = time.time() - t0

        api_end_conversation(api_url, conv_id)
        return {"startup_time_s": round(t_startup, 3)}
    finally:
        cleanup_patients(api_url, cleanup_ids, logger)


def run_no_presets(trial: int, _logger) -> dict:
    """Config (C): Skip metric preset injection via monkey-patch."""
    from backend.database.base import SessionLocal, init_database
    from backend.services.entity_graph_manager import EntityGraphManager

    init_database()

    import backend.services.metric_presets as mp_module

    original_inject = mp_module.inject_metric_presets

    def skip_inject(*_args, **_kwargs):
        return []

    mp_module.inject_metric_presets = skip_inject

    try:
        with SessionLocal() as db:
            patient_id = db_create_patient(
                db,
                name=f"AblNoPre_{trial}",
                medical_history_text="10-year hypertension history",
            )

        t0 = time.time()
        egm = EntityGraphManager(cache_size=100)
        eg = egm.get_or_create(
            conversation_id=str(uuid.uuid4()),
            patient_id=patient_id,
            target="Hypertension diagnosis",
        )
        t_startup = time.time() - t0

        node_count = eg.entity_graph.number_of_nodes() if eg else 0

        with SessionLocal() as db:
            db_delete_patient(db, patient_id)

        return {
            "startup_time_s": round(t_startup, 3),
            "node_count": node_count,
        }
    finally:
        mp_module.inject_metric_presets = original_inject


def run_no_cache(trial: int, _logger) -> dict:
    """Config (D): Cache size=1, forcing eviction on every access."""
    from backend.database.base import SessionLocal, init_database
    from backend.services.entity_graph_manager import EntityGraphManager

    init_database()

    with SessionLocal() as db:
        patient_id = db_create_patient(
            db,
            name=f"AblNoCache_{trial}",
            medical_history_text="10-year hypertension history",
        )

    t0 = time.time()
    egm = EntityGraphManager(cache_size=1)
    eg = egm.get_or_create(
        conversation_id=str(uuid.uuid4()),
        patient_id=patient_id,
        target="Hypertension diagnosis",
    )
    t_startup = time.time() - t0

    node_count = eg.entity_graph.number_of_nodes() if eg else 0

    with SessionLocal() as db:
        db_delete_patient(db, patient_id)

    return {
        "startup_time_s": round(t_startup, 3),
        "node_count": node_count,
    }


def main():
    parser = make_parser(
        "ablation", "Ablation study isolating each optimization's contribution"
    )
    args = parser.parse_args()
    logger = setup_logging("eval_ablation")

    print("=" * 60)
    print("Experiment 2: Ablation Study")
    print("=" * 60)

    all_trials = []

    for config in CONFIGURATIONS:
        print(f"\n--- Configuration: {CONFIG_LABELS[config]} ---")
        for trial in range(args.trials):
            print(f"  trial {trial + 1}/{args.trials}...", end=" ", flush=True)

            try:
                if config == "full":
                    result = run_full(args.api_url, trial, logger)
                elif config == "no_routing":
                    result = run_no_routing(args.api_url, trial, logger)
                elif config == "no_presets":
                    result = run_no_presets(trial, logger)
                elif config == "no_cache":
                    result = run_no_cache(trial, logger)

                result["configuration"] = config
                result["trial"] = trial
                all_trials.append(result)
                print(f"{result['startup_time_s']:.2f}s")
            except Exception as e:
                logger.warning(f"Trial failed for config={config}, trial={trial}: {e}")
                print(f"[SKIP] {e}")

            if args.delay > 0:
                time.sleep(args.delay)

    # Summary
    summary = {}
    for config in CONFIGURATIONS:
        times = [
            t["startup_time_s"]
            for t in all_trials
            if t["configuration"] == config
        ]
        summary[config] = {
            "mean": round(statistics.mean(times), 2) if times else 0,
            "std": round(statistics.stdev(times), 2) if len(times) > 1 else 0.0,
        }

    # Print table
    rows = []
    for config in CONFIGURATIONS:
        s = summary[config]
        rows.append([
            CONFIG_LABELS[config],
            f"{s['mean']:.1f} +/- {s['std']:.1f}",
        ])
    print_summary_table(
        f"Ablation Study: Startup Time Contribution (N={args.trials}, 15-node target)",
        ["Configuration", "Startup Time (s, mean +/- std)"],
        rows,
    )

    # Save
    results = {
        "experiment": "ablation",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "configurations": CONFIGURATIONS,
        "trials_per_config": args.trials,
        "trials": all_trials,
        "summary": summary,
    }
    path = save_results(results, args.output_dir, "ablation.json")
    print(f"Results saved to {path}")


if __name__ == "__main__":
    main()

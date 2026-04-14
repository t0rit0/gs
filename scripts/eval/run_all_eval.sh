#!/usr/bin/env bash
#
# Run all evaluation experiments and capture output.
#
# Standalone scripts run first (no backend needed).
# API-based scripts require a running backend at localhost:8000.
#
# Usage:
#   bash scripts/eval/run_all_eval.sh [--trials N] [--api-url http://localhost:8000]
#
# Output:
#   scripts/eval/results/eval_all_output.txt

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
RESULT_DIR="$SCRIPT_DIR/results"
OUTPUT_FILE="$RESULT_DIR/eval_all_output.txt"

# Parse arguments
TRIALS=10
API_URL="http://localhost:8000"
while [[ $# -gt 0 ]]; do
    case $1 in
        --trials)   TRIALS="$2"; shift 2 ;;
        --api-url)  API_URL="$2"; shift 2 ;;
        *) echo "Unknown option: $1"; exit 1 ;;
    esac
done

mkdir -p "$RESULT_DIR"

{
echo "============================================================"
echo " Evaluation Experiments - Full Run"
echo " Started at: $(date '+%Y-%m-%d %H:%M:%S')"
echo " API URL: $API_URL"
echo " Project: $PROJECT_ROOT"
echo "============================================================"

cd "$PROJECT_ROOT"

# ---------- Standalone experiments (no backend) ----------

echo ""
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
echo " Experiment 5: EntityGraph Serialization & Cache Performance"
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
echo "Started: $(date '+%Y-%m-%d %H:%M:%S')"
uv run python scripts/eval/eval_serialization_cache.py --trials "$TRIALS" --output-dir "$RESULT_DIR" 2>&1 || echo "[WARN] Experiment 5 failed with exit code $?"
echo "Finished: $(date '+%Y-%m-%d %H:%M:%S')"

echo ""
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
echo " Experiment 3: Metric Preset Injection Coverage"
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
echo "Started: $(date '+%Y-%m-%d %H:%M:%S')"
uv run python scripts/eval/eval_preset_coverage.py --trials "$TRIALS" --output-dir "$RESULT_DIR" 2>&1 || echo "[WARN] Experiment 3 failed with exit code $?"
echo "Finished: $(date '+%Y-%m-%d %H:%M:%S')"

# ---------- API-based experiments (require backend) ----------

echo ""
echo "============================================================"
echo " Checking backend at $API_URL ..."
echo "============================================================"
if ! curl -sf "${API_URL}/health" > /dev/null 2>&1; then
    echo "[ERROR] Backend not reachable at $API_URL"
    echo "        Start it with: uv run python -m backend.main"
    echo "        Skipping API-dependent experiments."
    echo ""
    echo "============================================================"
    echo " Skipping Experiment 1 (requires backend)"
    echo " Skipping Experiment 2 (requires backend)"
    echo " Skipping Experiment 4 (requires backend)"
    echo " Skipping Experiment 6 Part 1 (requires backend)"
    echo "============================================================"
else
    echo "Backend is healthy."

    echo ""
    echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
    echo " Experiment 1: Conditional Routing Optimization Latency"
    echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
    echo "Started: $(date '+%Y-%m-%d %H:%M:%S')"
    uv run python scripts/eval/eval_routing_latency.py --trials "$TRIALS" --api-url "$API_URL" --output-dir "$RESULT_DIR" 2>&1 || echo "[WARN] Experiment 1 failed with exit code $?"
    echo "Finished: $(date '+%Y-%m-%d %H:%M:%S')"

    echo ""
    echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
    echo " Experiment 2: Ablation Study"
    echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
    echo "Started: $(date '+%Y-%m-%d %H:%M:%S')"
    uv run python scripts/eval/eval_ablation.py --trials "$TRIALS" --api-url "$API_URL" --output-dir "$RESULT_DIR" 2>&1 || echo "[WARN] Experiment 2 failed with exit code $?"
    echo "Finished: $(date '+%Y-%m-%d %H:%M:%S')"

    echo ""
    echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
    echo " Experiment 4: End-to-End Conversation Quality"
    echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
    echo "Started: $(date '+%Y-%m-%d %H:%M:%S')"
    uv run python scripts/eval/eval_conversation_quality.py --api-url "$API_URL" --output-dir "$RESULT_DIR" 2>&1 || echo "[WARN] Experiment 4 failed with exit code $?"
    echo "Finished: $(date '+%Y-%m-%d %H:%M:%S')"

    echo ""
    echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
    echo " Experiment 6: Failure Rate Measurements"
    echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
    echo "Started: $(date '+%Y-%m-%d %H:%M:%S')"
    uv run python scripts/eval/eval_failure_rates.py --trials "$TRIALS" --api-url "$API_URL" --output-dir "$RESULT_DIR" 2>&1 || echo "[WARN] Experiment 6 failed with exit code $?"
    echo "Finished: $(date '+%Y-%m-%d %H:%M:%S')"
fi

echo ""
echo "============================================================"
echo " All experiments completed at: $(date '+%Y-%m-%d %H:%M:%S')"
echo "============================================================"

} | tee "$OUTPUT_FILE"

echo ""
echo "Full output saved to: $OUTPUT_FILE"
echo "JSON results saved to: $RESULT_DIR/"
ls -la "$RESULT_DIR"/*.json 2>/dev/null || true

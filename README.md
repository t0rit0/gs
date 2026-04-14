# Medical Assistant System (医疗助手系统)

A full-stack AI-powered medical assistant system for hypertension diagnosis, built on the [DrHyper](./drhyper/) diagnostic engine. The system wraps DrHyper's dual-graph architecture (Entity Graph + Relation Graph) with patient management, long-term health monitoring, multi-modal image analysis, and human-in-the-loop approval workflows.

> **Disclaimer:** This is a research prototype and has not undergone clinical validation. No claims of diagnostic accuracy or clinical utility are made.

## Table of Contents

- [Architecture](#architecture)
- [Evaluation Experiments](#evaluation-experiments)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [Evaluation Scripts](#evaluation-scripts)
- [Development](#development)
- [Tech Stack](#tech-stack)

## Architecture

The system adopts a three-layer architecture separating concerns across Frontend, Backend, and Core:

```
┌─────────────────────────────────────────────────┐
│  Frontend (Streamlit)                           │
│  main.py / frontend/ (pages, components, utils) │
└────────────────────┬────────────────────────────┘
                     │ HTTP
┌────────────────────▼────────────────────────────┐
│  Backend (FastAPI)                               │
│  api/  agents/  services/  database/  prompts/   │
└────────────────────┬────────────────────────────┘
                     │
┌────────────────────▼────────────────────────────┐
│  Core (DrHyper, git submodule)                   │
│  core/  minRAG/  model/  utils/  prompts/        │
└─────────────────────────────────────────────────┘
```

### Key Components

- **MainAgent** — LangGraph StateGraph with checkpointer for state persistence. Implements conditional routing that skips redundant LLM intent analysis when workflow state is complete, achieving a **2.19x mean startup time reduction** (from 395.5s to 180.9s).
- **EntityGraph** — Session-scoped diagnostic roadmap. Each conversation creates a fresh graph that grows as the dialogue progresses. Nodes have a three-level status model (Unknown → Low Confidence → Accomplished) with uncertainty quantification guiding next-question selection.
- **EntityGraphManager** — Singleton managing EntityGraph instances with in-memory LRU cache (100 entries) and database persistence.
- **DataManagerCodeAgent** — smolagents-based agent for database operations with sandbox mechanism requiring clinician approval for all writes.
- **Metric Preset Injection** — YAML-driven system that injects longitudinal patient health data into EntityGraph during initialization.

### Project Structure

```
gs/
├── main.py                     # Streamlit frontend entry point
├── frontend/                   # Frontend (Streamlit multi-page app)
│   ├── app.py                  # Main app
│   ├── pages/                  # chat, patients, long_term_management, settings
│   ├── components/             # Reusable UI components
│   └── utils/                  # HTTP clients, helpers
├── backend/                    # Backend (FastAPI)
│   ├── api/server.py           # FastAPI app with all REST endpoints
│   ├── agents/main_agent/      # MainAgent (LangGraph StateGraph)
│   ├── agents/data_manager.py  # DataManagerCodeAgent (smolagents)
│   ├── services/               # Business logic (conversation, patient, medication, etc.)
│   ├── database/               # SQLAlchemy ORM models, CRUD, schemas
│   └── prompts/                # LLM prompt templates
├── drhyper/                    # DrHyper core engine (git submodule)
├── config/                     # Configuration files
│   ├── config.yaml             # Main application config
│   └── metric/                 # YAML metric preset definitions
├── scripts/eval/               # Evaluation experiment scripts
├── documents/report/           # LaTeX report source
└── pyproject.toml              # Python project config
```

## Evaluation Experiments

The system includes six evaluation experiments. Results are from pilot runs with small sample sizes (N ≤ 5 per configuration); see the full report in `documents/report/` for details.

### Experiment 1: Conditional Routing Optimization Latency

Measures conversation startup time (EntityGraph creation + metric preset injection + initial LLM interactions) comparing conditional routing vs. sequential baseline.

| Graph Nodes | Conditional (s) | Sequential (s) | Speedup |
|:-----------:|:---------------:|:--------------:|:-------:|
| 10          | 187.0 ± 29.9    | 405.3 ± 58.3   | 2.17x   |
| 20          | 189.6           | 366.0          | 1.93x   |
| 30          | 166.6 ± 19.0    | 373.9 ± 30.1   | 2.24x   |
| 50          | 189.8 ± 16.8    | 417.3 ± 33.3   | 2.20x   |
| **Mean**    | **180.9**       | **395.5**      | **2.19x** |

### Experiment 2: Ablation Study

Measures startup time contribution by disabling individual components (N=5, 15-node graph).

| Configuration | Startup Time (s) | Change |
|:------------- |:----------------:|:------:|
| Full system (A) | 214.4 ± 47.4 | --- |
| w/o conditional routing (B) | 338.9 ± 31.2 | +58.1% |
| w/o in-memory cache (D) | 142.3 ± 10.3 | --- |
| w/ metric presets (C) | 191.5 ± 49.7 | +34.6% vs D |

### Experiment 3: Metric Preset Injection Coverage

Tests how many patient health metrics get injected into EntityGraph across varying record counts (N=1 per group).

| Patient Records | Presets Created | Propagation Coverage | Injection Latency (s) |
|:---------------:|:--------------:|:-------------------:|:--------------------:|
| 0 metrics       | 0              | ---                 | 52.7                 |
| 3 metrics       | 5              | 60.0%               | 117.0                |
| 5 metrics       | 7              | 42.9%               | 79.6                 |
| 10 metrics      | 7              | 85.7%               | 165.6                |
| 20 metrics      | 4              | 100.0%              | 115.8                |

### Experiment 4: End-to-End Conversation Quality

Simulated patient cases for common hypertension scenarios (N=5).

| Scenario | Turns | Time (s) | Accomplish | Report Sections |
|:---------|:-----:|:--------:|:----------:|:--------------:|
| essential_htn_1 | 11 | 1791.4 | No | 0 |
| essential_htn_2 | 2 | 330.2 | Yes | 6 (7,940 chars) |
| white_coat_htn | 8 | 525.6 | Yes | 6 (5,291 chars) |
| secondary_htn* | 1 | 9.7 | Err | 0 |
| resistant_htn* | 1 | 12.0 | Err | 0 |

*Failed with EntityGraph initialization errors.*

### Experiment 5: EntityGraph Serialization & Cache Performance

Serialization/deserialization latency and JSON size (N=5 per size).

| Graph Nodes | Serialize (ms) | Deserialize (ms) | JSON Size (KB) |
|:-----------:|:--------------:|:----------------:|:--------------:|
| 10  | 0.6 ± 0.4 | 1.4 ± 0.8 | 9.4 ± 0.2  |
| 25  | 0.9 ± 0.2 | 1.9 ± 0.3 | 24.3 ± 0.8 |
| 50  | 1.6 ± 0.4 | 2.6 ± 0.3 | 49.0 ± 0.9 |
| 100 | 2.9 ± 0.9 | 4.1 ± 0.3 | 97.6 ± 2.1 |

Cache hit rate under simulated concurrent access: **76–80%** across 5–20 simultaneous conversations.

### Design Note: 15-Entity Limit

The DrHyper prompt template limits EntityGraph initialization to **at most 15 entities** (see `drhyper/prompts/templates.py`). This constraint focuses the diagnostic graph on the most clinically critical information and significantly reduces startup latency, since fewer nodes means fewer LLM calls for entity extraction and graph construction. The `max_nodes` parameter in `config.yaml` (default: 20) controls the upper bound, but the prompt-level 15-entity limit is the practical bottleneck during initialization.

## Quick Start

### Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) package manager

### 1. Clone and Initialize

```bash
# Clone with submodule (recommended)
git clone --recursive https://github.com/t0rit0/gs
cd gs

# If already cloned without submodule:
git submodule update --init
```

### 2. Install Dependencies

```bash
uv sync
```

### 3. Configure the System

The system has two configuration files:

**a) Main application config: `config/config.yaml`**

Copy the example config and edit with your settings:

```bash
cp config/config.example.yaml config/config.yaml
```

Then edit `config/config.yaml` to set your LLM provider, model, and API key.

Key settings to configure:

```yaml
llm:
  provider: openai
  model: <your-model-name>           # e.g., gpt-4o, qwen3.5-flash
  api_key: <your-api-key>            # or set OPENAI_API_KEY env var
  base_url: <your-api-base-url>      # e.g., https://api.openai.com/v1
  temperature: 0.7
  max_tokens: 2000

main_agent:
  model: <your-model-name>           # LLM for MainAgent (can differ from llm.model)
  max_nodes: 20                      # Max EntityGraph nodes

langgraph:
  checkpoint:
    type: sqlite                     # sqlite (dev) | postgres (prod) | memory (test)
    connection_string: data/checkpoints.db
```

**b) DrHyper engine config: `drhyper/config/config.cfg`**

Edit this file to configure three LLM roles:

```ini
[CONVERSATION LLM]     # Dialog generation + information extraction
provider = custom
api_key = <your-api-key>
base_url = <your-api-base-url>
model = <model-name>

[GRAPH LLM]            # Entity extraction / graph update
provider = custom
api_key = <your-api-key>
base_url = <your-api-base-url>
model = <model-name>

[VISION LLM]           # Medical image analysis (optional)
provider = custom
api_key = <your-api-key>
base_url = <your-api-base-url>
model = <model-name>
```

All LLM configs use OpenAI-compatible APIs. You can use different models for different roles (e.g., a faster model for graph operations, a more capable model for conversation).

> **Tip:** Environment variables `OPENAI_API_KEY` and `OPENAI_BASE_URL` override the YAML config values. `DATABASE_URL` overrides the database connection.

### 4. Start the Backend

```bash
uv run python -m backend.main
# or:
uv run uvicorn backend.api.server:app --reload --host 0.0.0.0 --port 8000
```

API docs available at http://localhost:8000/docs (Swagger) and http://localhost:8000/redoc (ReDoc).

### 5. Start the Frontend

```bash
uv run streamlit run main.py
```

Open http://localhost:8501 in your browser.

### 6. (Optional) DrHyper CLI

```bash
cd drhyper
uv run python cli.py create-graph --verbose   # Create knowledge graph
uv run python cli.py start --verbose          # Interactive diagnostic session
```

## Evaluation Scripts

Evaluation scripts are in `scripts/eval/`. Some require a running backend; others are standalone.

```bash
# Run all experiments (standalone first, then API-based)
bash scripts/eval/run_all_eval.sh --trials 5 --api-url http://localhost:8000

# Individual experiments:
uv run python scripts/eval/eval_serialization_cache.py --trials 5   # Standalone
uv run python scripts/eval/eval_preset_coverage.py --trials 5       # Standalone
uv run python scripts/eval/eval_routing_latency.py --trials 5       # Requires backend
uv run python scripts/eval/eval_ablation.py --trials 5              # Requires backend
uv run python scripts/eval/eval_conversation_quality.py              # Requires backend
uv run python scripts/eval/eval_failure_rates.py --trials 5         # Requires backend
```

Results are saved as JSON to `scripts/eval/results/`.

## Development

### Testing

```bash
uv run pytest                    # All tests
uv run pytest -m unit            # Unit tests only
uv run pytest -m integration     # Integration tests only
uv run pytest -m "not slow"      # Skip slow tests
```

### Linting

```bash
uv run ruff check .
uv run ruff check --fix .
```

### Database

SQLite is used for development (auto-created at `data/demo.db`). PostgreSQL is supported for production via the `DATABASE_URL` environment variable or `langgraph.checkpoint.connection_string` in config.

## Tech Stack

| Category | Technology |
|:---------|:-----------|
| Backend | FastAPI, Uvicorn |
| Frontend | Streamlit |
| AI/LLM | LangChain, LangGraph, OpenAI-compatible API |
| Agent Framework | smolagents (DataManager), LangGraph (MainAgent) |
| Database | SQLAlchemy ORM (SQLite dev / PostgreSQL prod) |
| Graph | NetworkX, python-igraph, leidenalg |
| Retrieval | rank_bm25, NLTK |
| Dependency Mgmt | uv |
| Linting | Ruff |
| Testing | pytest, pytest-asyncio |

## More Information

- [DrHyper Documentation](./drhyper/README.md) — DrHyper diagnostic engine details
- [Full Report](./documents/report/main.tex) — LaTeX source of the CS6535 Guided Study final report
- [API Docs](http://localhost:8000/docs) — Swagger UI (requires running backend)

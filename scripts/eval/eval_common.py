"""
Shared utilities for evaluation scripts.

Provides CLI parsing, logging, API/DB helpers, synthetic graph builder,
and result persistence used by all eval scripts.
"""

import argparse
import json
import logging
import os
import random
import sys
from datetime import datetime, timedelta
from typing import Any

import networkx as nx
import requests

# -- Constants --
DEFAULT_API_URL = "http://localhost:8000"
DEFAULT_TRIALS = 10
DEFAULT_OUTPUT_DIR = "scripts/eval/results"


# -- CLI --
def make_parser(script_name: str, description: str) -> argparse.ArgumentParser:
    """Create standardized argparser with --api-url, --trials, --output-dir, --delay."""
    parser = argparse.ArgumentParser(
        prog=f"eval_{script_name}",
        description=description,
    )
    parser.add_argument(
        "--api-url", default=DEFAULT_API_URL, help="Backend API URL"
    )
    parser.add_argument(
        "--trials", type=int, default=DEFAULT_TRIALS, help="Number of trials"
    )
    parser.add_argument(
        "--output-dir", default=DEFAULT_OUTPUT_DIR, help="Results output directory"
    )
    parser.add_argument(
        "--delay", type=float, default=2.0, help="Delay between trials (seconds)"
    )
    return parser


# -- Logging --
def setup_logging(script_name: str, level: int = logging.INFO) -> logging.Logger:
    """Configure Python logging and return a named logger."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        stream=sys.stderr,
    )
    return logging.getLogger(script_name)


# -- Results --
def save_results(results: dict, output_dir: str, filename: str) -> str:
    """Save JSON results to output_dir/filename, creating directory if needed."""
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2, default=str)
    return path


def print_summary_table(title: str, headers: list[str], rows: list[list]) -> None:
    """Print a formatted ASCII table to stdout."""
    col_widths = [
        max(len(str(h)), max((len(str(r[i])) for r in rows), default=0))
        for i, h in enumerate(headers)
    ]
    header_line = " | ".join(str(h).ljust(w) for h, w in zip(headers, col_widths, strict=True))
    sep_line = "-+-".join("-" * w for w in col_widths)
    print(f"\n{title}")
    print(header_line)
    print(sep_line)
    for row in rows:
        print(" | ".join(str(v).ljust(w) for v, w in zip(row, col_widths, strict=True)))
    print()


# -- Patient data factory --
def make_sample_patient_data(suffix: str = "") -> dict:
    """Generate patient creation payload for testing."""
    return {
        "name": f"EvalTest{suffix}",
        "age": 58,
        "gender": "male",
        "phone": "13800000000",
        "address": "Test Address",
        "medical_history_text": "10-year history of hypertension, no diabetes",
        "medical_history": [
            {
                "condition": "Essential Hypertension",
                "diagnosis_date": "2016-05-01T00:00:00",
                "status": "chronic",
            }
        ],
        "allergies": [],
        "symptoms": [],
    }


# -- API helpers (for scripts 1, 2, 4) --
def api_health_check(api_url: str) -> bool:
    """Check if the backend API is reachable."""
    try:
        resp = requests.get(f"{api_url}/health", timeout=5)
        return resp.status_code == 200
    except Exception:
        return False


def api_create_patient(api_url: str, patient_data: dict) -> dict:
    """Create patient via REST API."""
    resp = requests.post(f"{api_url}/api/patients", json=patient_data, timeout=30)
    resp.raise_for_status()
    return resp.json()


def api_delete_patient(api_url: str, patient_id: str) -> None:
    """Delete patient (cascades to conversations)."""
    import contextlib

    with contextlib.suppress(Exception):
        requests.delete(f"{api_url}/api/patients/{patient_id}", timeout=30)


def api_create_agent_conversation(
    api_url: str, patient_id: str, target: str = "Hypertension diagnosis"
) -> dict:
    """Create MainAgent conversation."""
    resp = requests.post(
        f"{api_url}/api/conversations/agent",
        json={"patient_id": patient_id, "target": target},
        timeout=300,
    )
    resp.raise_for_status()
    return resp.json()


def api_agent_chat(api_url: str, conversation_id: str, message: str) -> dict:
    """Send message to MainAgent."""
    resp = requests.post(
        f"{api_url}/api/conversations/{conversation_id}/agent-chat",
        json={"message": message},
        timeout=600,
    )
    resp.raise_for_status()
    return resp.json()


def api_end_conversation(api_url: str, conversation_id: str) -> dict:
    """End MainAgent conversation."""
    resp = requests.post(
        f"{api_url}/api/conversations/{conversation_id}/agent-end",
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def api_create_metric(
    api_url: str, patient_id: str, metric_data: dict
) -> dict:
    """Create health metric record via API."""
    resp = requests.post(
        f"{api_url}/api/patients/{patient_id}/metrics",
        json=metric_data,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


# -- DB helpers (for scripts 3, 5, 6 -- standalone) --
def db_create_patient(
    db_session,
    name: str = "EvalTest",
    age: int = 55,
    gender: str = "male",
    medical_history_text: str = "",
) -> str:
    """Create patient directly in DB, return patient_id."""
    from backend.database.models import Patient

    patient = Patient(
        name=name,
        age=age,
        gender=gender,
        medical_history=(
            [{"condition": medical_history_text}] if medical_history_text else []
        ),
        symptoms=[],
    )
    db_session.add(patient)
    db_session.commit()
    db_session.refresh(patient)
    return patient.patient_id


def db_delete_patient(db_session, patient_id: str) -> None:
    """Delete patient directly from DB."""
    from backend.database.models import Patient

    patient = (
        db_session.query(Patient)
        .filter(Patient.patient_id == patient_id)
        .first()
    )
    if patient:
        db_session.delete(patient)
        db_session.commit()


def db_create_metric_records(
    db_session, patient_id: str, count: int
) -> list[str]:
    """Create N health metric records for a patient. Returns list of record ids."""
    from backend.database.models import HealthMetricRecord

    records = []
    base_time = datetime.now() - timedelta(days=max(count, 1))
    metric_templates = [
        {
            "metric_name": "Blood Pressure",
            "value_string": "145/92",
            "component_1_name": "Systolic",
            "component_1_value": 145.0,
            "component_2_name": "Diastolic",
            "component_2_value": 92.0,
            "unit": "mmHg",
            "context": "morning_reading",
        },
        {
            "metric_name": "Heart Rate",
            "value_numeric": 78.0,
            "value_string": "78",
            "unit": "bpm",
            "context": "morning_reading",
        },
        {
            "metric_name": "Blood Glucose",
            "value_numeric": 105.0,
            "value_string": "105",
            "unit": "mg/dL",
            "context": "fasting",
        },
        {
            "metric_name": "Weight",
            "value_numeric": 75.0,
            "value_string": "75.0",
            "unit": "kg",
            "context": "morning_reading",
        },
        {
            "metric_name": "BMI",
            "value_numeric": 26.5,
            "value_string": "26.5",
            "unit": "kg/m2",
            "context": "clinical_exam",
        },
    ]
    for i in range(count):
        tpl = metric_templates[i % len(metric_templates)]
        measured_at = base_time + timedelta(days=i)
        rec = HealthMetricRecord(
            patient_id=patient_id,
            metric_category="vital-signs",
            source="manual",
            measured_at=measured_at,
            **tpl,
        )
        db_session.add(rec)
        records.append(rec)
    db_session.commit()
    return [r.record_id for r in records]


# -- Synthetic EntityGraph builder --
class _DummyModel:
    """Placeholder model for EntityGraph serialization tests.

    Not a mock of LLM behavior -- used only when no LLM calls are needed.
    """

    def invoke(self, *_args, **_kwargs):
        raise RuntimeError("DummyModel.invoke should not be called")


def create_synthetic_entity_graph(node_count: int) -> Any:
    """Create an EntityGraph with synthetic NetworkX graphs of exact size."""
    from drhyper.core.graph import EntityGraph

    eg = EntityGraph(
        target="Hypertension diagnosis",
        graph_model=_DummyModel(),
        conv_model=_DummyModel(),
    )

    entity_g = nx.DiGraph()
    relation_g = nx.DiGraph()

    node_names = [
        "Blood Pressure", "Heart Rate", "Age", "Gender", "Weight",
        "Family History", "Smoking Status", "Alcohol Use", "Exercise",
        "Salt Intake", "Sleep Quality", "Stress Level", "Medication",
        "Headache", "Dizziness", "Chest Pain", "Shortness of Breath",
        "Kidney Function", "Blood Glucose", "Cholesterol",
        "BMI", "Waist Circumference", "Potassium Level",
        "Sodium Level", "Creatinine", "Uric Acid", "Proteinuria",
        "Retinal Changes", "LVH", "Carotid IMT",
        "Ankle Edema", "Nocturia", "Epistaxis",
        "Tinnitus", "Visual Disturbance", "Fatigue",
        "Palpitation", "Nausea", "Back Pain",
        "Abdominal Bruit", "Renal Artery Stenosis",
        "Pheochromocytoma", "Cushing Syndrome",
        "Primary Aldosteronism", "Thyroid Function",
        "Sleep Apnea", "Medication Compliance",
        "Side Effects", "Drug Interactions",
        "Target Organ Damage", "Cardiovascular Risk",
    ]

    now = datetime.now()
    for i in range(node_count):
        node_id = f"v{i + 1}"
        name = node_names[i % len(node_names)]
        data = {
            "id": node_id,
            "name": name,
            "description": f"Diagnostic entity: {name}",
            "value": f"test_value_{i}" if i % 3 == 0 else "",
            "weight": 0.5 + (i / max(node_count, 1)) * 0.5,
            "uncertainty": 1.0 - (i / max(node_count, 1)) * 0.5,
            "confidential_level": 0.3 + (i / max(node_count, 1)) * 0.5,
            "status": 2 if i % 3 == 0 else 0,
            "hit": i % 5,
            "community": i % 4,
            "extracted_at": now,
            "last_updated_at": now,
            "source": "conversation",
            "original_confidential_level": 0.3 + (i / max(node_count, 1)) * 0.5,
        }
        entity_g.add_node(node_id, **data)
        relation_g.add_node(node_id, **data)

    # Add edges with controlled connectivity
    for i in range(node_count):
        for j in range(i + 1, min(i + 4, node_count)):
            if random.random() < 0.5:
                src, tgt = f"v{i + 1}", f"v{j + 1}"
                entity_g.add_edge(src, tgt, weight=0.7, description="depends on")
                if random.random() < 0.7:
                    relation_g.add_edge(
                        src, tgt, weight=0.6, description="related to"
                    )
                if random.random() < 0.3:
                    relation_g.add_edge(
                        tgt, src, weight=0.5, description="influences"
                    )

    eg.entity_graph = entity_g
    eg.relation_graph = relation_g
    eg.step = node_count
    eg.accomplish = False

    return eg


def cleanup_patients(api_url: str, patient_ids: list[str], logger: logging.Logger):
    """Delete all test patients via API."""
    for pid in patient_ids:
        try:
            api_delete_patient(api_url, pid)
        except Exception:
            logger.warning(f"Failed to delete patient {pid}")


def cleanup_patients_db(patient_ids: list[str], logger: logging.Logger):
    """Delete all test patients directly from DB."""
    from backend.database.base import SessionLocal

    for pid in patient_ids:
        try:
            with SessionLocal() as db:
                db_delete_patient(db, pid)
        except Exception:
            logger.warning(f"Failed to delete patient {pid} from DB")

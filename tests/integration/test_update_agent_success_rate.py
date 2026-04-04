"""
Integration Test: UpdateAgent First-Attempt Success Rate

Tests that UpdateAgent achieves >= 90% first-attempt success rate across
a diverse set of typical diagnostic nodes (metric, symptom, time_decay).

Requires valid LLM API configuration in config.yaml and real database.
Uses real LLM calls (no mocks) per project TDD rules.

Run with: uv run pytest tests/integration/test_update_agent_success_rate.py -v -s
"""

import logging
from datetime import datetime, timedelta

import pytest

from backend.database.crud import patient_crud
from backend.database.schemas import PatientCreate
from backend.services.metric_crud import MetricCRUD
from backend.services.update_agents.registry import HandlerRegistry
from drhyper.config.settings import ConfigManager as DrHyperConfig
from drhyper.core.graph import EntityGraph
from drhyper.utils.llm_loader import load_chat_model

logger = logging.getLogger(__name__)

SUCCESS_RATE_THRESHOLD = 0.9


# ============================================
# Fixtures
# ============================================

@pytest.fixture(scope="function")
def db_session():
    """Provide fresh database session for each test"""
    from backend.database.base import SessionLocal
    session = SessionLocal()
    session.begin()
    yield session
    session.rollback()
    session.close()


@pytest.fixture
def clean_db(db_session):
    """Clean database before each test"""
    from backend.database.models import (
        Conversation,
        HealthMetricRecord,
        Message,
        Patient,
    )
    db_session.query(HealthMetricRecord).delete()
    db_session.query(Message).delete()
    db_session.query(Conversation).delete()
    db_session.query(Patient).delete()
    db_session.commit()
    yield db_session


@pytest.fixture
def patient_with_metrics(clean_db):
    """Create patient with diverse metric records for testing."""
    patient = patient_crud.create(clean_db, PatientCreate(
        name="成功率测试患者",
        age=55,
        gender="male",
        phone="13700000001"
    ))

    now = datetime.now()

    # Blood Pressure — composite value
    MetricCRUD.create_record(
        db=clean_db, patient_id=patient.patient_id,
        metric_name="Blood Pressure", value="145/92",
        measured_at=now - timedelta(hours=2),
        component_1_name="Systolic", component_1_value=145,
        component_2_name="Diastolic", component_2_value=92,
    )

    # Heart Rate
    MetricCRUD.create_record(
        db=clean_db, patient_id=patient.patient_id,
        metric_name="Heart Rate", value=78,
        unit="bpm", measured_at=now - timedelta(hours=1),
    )

    # Glucose
    MetricCRUD.create_record(
        db=clean_db, patient_id=patient.patient_id,
        metric_name="Glucose", value=6.5,
        unit="mmol/L", measured_at=now - timedelta(days=1),
        context="fasting",
    )

    # Weight
    MetricCRUD.create_record(
        db=clean_db, patient_id=patient.patient_id,
        metric_name="Weight", value=75.5,
        unit="kg", measured_at=now - timedelta(days=3),
    )

    # HbA1c
    MetricCRUD.create_record(
        db=clean_db, patient_id=patient.patient_id,
        metric_name="HbA1c", value=7.2,
        unit="%", measured_at=now - timedelta(days=45),
    )

    # Total Cholesterol
    MetricCRUD.create_record(
        db=clean_db, patient_id=patient.patient_id,
        metric_name="Total Cholesterol", value=5.8,
        unit="mmol/L", measured_at=now - timedelta(days=10),
    )

    # Creatinine
    MetricCRUD.create_record(
        db=clean_db, patient_id=patient.patient_id,
        metric_name="Creatinine", value=88,
        unit="umol/L", measured_at=now - timedelta(days=5),
    )

    # BMI (via value_numeric)
    MetricCRUD.create_record(
        db=clean_db, patient_id=patient.patient_id,
        metric_name="BMI", value=25.3,
        unit="kg/m2", measured_at=now - timedelta(days=3),
    )

    # Symptoms
    patient_crud.add_symptom(
        db=clean_db, patient_id=patient.patient_id,
        symptom="headache", description="mild, 3 days",
        status="active",
    )
    patient_crud.add_symptom(
        db=clean_db, patient_id=patient.patient_id,
        symptom="dizziness", description="occasional",
        status="active",
    )

    clean_db.commit()
    return patient


@pytest.fixture
def handlers(db_session):
    """Create handler instances with real DB session."""
    registry = HandlerRegistry()
    handler_list = registry.create_handlers(lambda: db_session)
    return handler_list


@pytest.fixture
def entity_graph_with_nodes():
    """Create an EntityGraph with typical diagnostic nodes for hypertension."""
    drhyper_config = DrHyperConfig()
    conv_model = load_chat_model(
        provider=drhyper_config.conversation_llm.provider,
        model_name=drhyper_config.conversation_llm.model,
        api_key=drhyper_config.conversation_llm.api_key,
        base_url=drhyper_config.conversation_llm.base_url,
        temperature=drhyper_config.conversation_llm.temperature,
        max_tokens=drhyper_config.conversation_llm.max_tokens,
    )
    graph_model = load_chat_model(
        provider=drhyper_config.graph_llm.provider,
        model_name=drhyper_config.graph_llm.model,
        api_key=drhyper_config.graph_llm.api_key,
        base_url=drhyper_config.graph_llm.base_url,
        temperature=drhyper_config.graph_llm.temperature,
        max_tokens=drhyper_config.graph_llm.max_tokens,
    )

    eg = EntityGraph(
        target="Hypertension diagnosis",
        graph_model=graph_model,
        conv_model=conv_model,
    )
    eg.entity_graph.clear()

    # Metric nodes with various query patterns
    metric_nodes = {
        "m1": {"name": "Blood Pressure", "value": "", "confidence": 0.5,
                "description": "Current blood pressure measurement"},
        "m2": {"name": "Systolic Blood Pressure", "value": "", "confidence": 0.5,
                "description": "Systolic blood pressure value"},
        "m3": {"name": "Heart Rate", "value": "", "confidence": 0.5,
                "description": "Current heart rate"},
        "m4": {"name": "Fasting Blood Glucose", "value": "", "confidence": 0.5,
                "description": "Fasting blood glucose level"},
        "m5": {"name": "Body Weight", "value": "", "confidence": 0.5,
                "description": "Current body weight"},
        "m6": {"name": "HbA1c", "value": "", "confidence": 0.5,
                "description": "Glycated hemoglobin level"},
        "m7": {"name": "Total Cholesterol", "value": "", "confidence": 0.5,
                "description": "Total cholesterol level"},
        "m8": {"name": "Serum Creatinine", "value": "", "confidence": 0.5,
                "description": "Serum creatinine level"},
        "m9": {"name": "BMI", "value": "", "confidence": 0.5,
                "description": "Body mass index"},
    }

    for nid, attrs in metric_nodes.items():
        eg.entity_graph.add_node(nid, **attrs)

    # Symptom nodes
    symptom_nodes = {
        "s1": {"name": "headache", "value": "", "confidence": 0.5,
                "description": "Headache symptom"},
        "s2": {"name": "dizziness", "value": "", "confidence": 0.5,
                "description": "Dizziness symptom"},
    }

    for nid, attrs in symptom_nodes.items():
        eg.entity_graph.add_node(nid, **attrs)

    # Abstract nodes (should be skipped by MetricUpdateHandler)
    abstract_nodes = {
        "a1": {"name": "number of blood pressure readings", "value": "",
                "confidence": 0.5},
        "a2": {"name": "trend of blood pressure over time", "value": "",
                "confidence": 0.5},
    }

    for nid, attrs in abstract_nodes.items():
        eg.entity_graph.add_node(nid, **attrs)

    return eg


# ============================================
# Core Test: First-Attempt Success Rate
# ============================================

@pytest.mark.integration
@pytest.mark.slow
class TestUpdateAgentSuccessRate:
    """Verify UpdateAgent achieves >= 90% first-attempt success rate."""

    def test_first_attempt_success_rate(
        self, db_session, patient_with_metrics, entity_graph_with_nodes, handlers
    ):
        """
        Test that a single attempt (max_retries=1) succeeds for >= 90% of nodes.

        This is the core acceptance test for the dynamic few-shot optimization.
        Each node gets exactly one chance — no retries allowed.
        """
        results = {"success": 0, "skipped": 0, "failed": 0, "details": []}

        registry = HandlerRegistry()
        handler_list = registry.create_handlers(lambda: db_session)

        for node_id, node_data in list(entity_graph_with_nodes.entity_graph.nodes(data=True)):
            # Find matching handler
            handler = None
            for h in handler_list:
                if h.match_node(node_data):
                    handler = h
                    break

            if handler is None:
                results["skipped"] += 1
                results["details"].append({
                    "node_id": node_id,
                    "name": node_data.get("name", ""),
                    "result": "no_handler",
                })
                continue

            # Limit to single attempt
            handler.max_retries = 1

            try:
                success = handler.update_node(
                    entity_graph_with_nodes, node_id,
                    patient_with_metrics.patient_id, node_data,
                )

                if success:
                    results["success"] += 1
                    results["details"].append({
                        "node_id": node_id,
                        "name": node_data.get("name", ""),
                        "result": "success",
                        "value": node_data.get("value", ""),
                    })
                else:
                    results["failed"] += 1
                    results["details"].append({
                        "node_id": node_id,
                        "name": node_data.get("name", ""),
                        "result": "failed",
                    })
            except Exception as e:
                results["failed"] += 1
                results["details"].append({
                    "node_id": node_id,
                    "name": node_data.get("name", ""),
                    "result": f"exception: {e}",
                })
                logger.error(f"Exception updating node {node_id}: {e}", exc_info=True)

        # Log results
        total_actionable = results["success"] + results["failed"]
        success_rate = results["success"] / total_actionable if total_actionable > 0 else 0

        logger.info("=" * 60)
        logger.info("First-Attempt Success Rate Test Results")
        logger.info(f"  Total nodes: {results['success'] + results['failed'] + results['skipped']}")
        logger.info(f"  Success: {results['success']}")
        logger.info(f"  Failed: {results['failed']}")
        logger.info(f"  Skipped (abstract/no handler): {results['skipped']}")
        logger.info(f"  Success rate: {success_rate:.1%} (threshold: {SUCCESS_RATE_THRESHOLD:.0%})")
        logger.info("-" * 60)
        for d in results["details"]:
            logger.info(f"  {d['node_id']:5s} | {d['name'][:35]:35s} | {d['result']}")
        logger.info("=" * 60)

        # Core assertion
        assert success_rate >= SUCCESS_RATE_THRESHOLD, (
            f"First-attempt success rate {success_rate:.1%} is below "
            f"{SUCCESS_RATE_THRESHOLD:.0%}. Failed nodes:\n"
            + "\n".join(
                f"  - {d['node_id']} ({d['name']}): {d['result']}"
                for d in results["details"]
                if d["result"] in ("failed",) or d["result"].startswith("exception")
            )
        )

    def test_metric_nodes_have_correct_values(
        self, db_session, patient_with_metrics, entity_graph_with_nodes, handlers
    ):
        """
        Verify that successfully updated metric nodes contain meaningful values.
        """
        handler_list = handlers

        for node_id, node_data in list(entity_graph_with_nodes.entity_graph.nodes(data=True)):
            handler = None
            for h in handler_list:
                if h.match_node(node_data):
                    handler = h
                    break
            if handler is None:
                continue

            handler.max_retries = 3  # Allow retries for this validation test
            handler.update_node(
                entity_graph_with_nodes, node_id,
                patient_with_metrics.patient_id, node_data,
            )

        # Check specific metric nodes have non-empty values
        bp_value = entity_graph_with_nodes.entity_graph.nodes["m1"].get("value", "")
        assert bp_value, "Blood Pressure node should have a value after update"

        hr_value = entity_graph_with_nodes.entity_graph.nodes["m3"].get("value", "")
        assert hr_value, "Heart Rate node should have a value after update"

        glucose_value = entity_graph_with_nodes.entity_graph.nodes["m4"].get("value", "")
        assert glucose_value, "Glucose node should have a value after update"

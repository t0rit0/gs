"""
Integration Tests for Update Handlers - End to End with Real LLM API

Tests the complete update workflow for each handler:
- MetricUpdateHandler: LLM generates code -> exec -> graph updated
- SymptomUpdateHandler: LLM generates code -> exec -> graph updated

Requires valid LLM API configuration in config.yaml.
Uses real database (test data is created and cleaned up per test).

Run with: uv run pytest tests/integration/test_handlers_e2e.py -v -s
"""

import pytest
import logging
from datetime import datetime, timedelta
from unittest.mock import Mock

from backend.services.update_agents.metric_handler import MetricUpdateHandler
from backend.services.update_agents.symptom_handler import SymptomUpdateHandler
from backend.services.metric_crud import MetricCRUD
from backend.database.crud import patient_crud
from backend.database.schemas import PatientCreate
from drhyper.core.graph import EntityGraph
from drhyper.utils.llm_loader import load_chat_model
from drhyper.config.settings import ConfigManager as DrHyperConfig

logger = logging.getLogger(__name__)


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
    from backend.database.models import Patient, Conversation, Message, HealthMetricRecord
    db_session.query(HealthMetricRecord).delete()
    db_session.query(Message).delete()
    db_session.query(Conversation).delete()
    db_session.query(Patient).delete()
    db_session.commit()
    yield db_session


@pytest.fixture
def patient_with_data(clean_db):
    """Create patient with metric records and symptoms"""
    patient = patient_crud.create(clean_db, PatientCreate(
        name="E2E测试患者",
        age=55,
        gender="male",
        phone="13700000001"
    ))

    # Blood Pressure record
    MetricCRUD.create_record(
        db=clean_db,
        patient_id=patient.patient_id,
        metric_name="Blood Pressure",
        value="145/92",
        measured_at=datetime.now()
    )

    # Glucose record
    MetricCRUD.create_record(
        db=clean_db,
        patient_id=patient.patient_id,
        metric_name="Blood Glucose",
        value=6.5,
        unit="mmol/L",
        measured_at=datetime.now()
    )

    # Active symptom
    patient_crud.add_symptom(
        db=clean_db,
        patient_id=patient.patient_id,
        symptom="头痛",
        description="持续 3 天，轻度疼痛",
        status="active"
    )

    # Resolved symptom
    patient_crud.add_symptom(
        db=clean_db,
        patient_id=patient.patient_id,
        symptom="恶心",
        description="已缓解",
        status="resolved"
    )

    clean_db.commit()
    return patient


@pytest.fixture
def entity_graph():
    """Create a real EntityGraph instance"""
    drhyper_config = DrHyperConfig()

    conv_model = load_chat_model(
        provider=drhyper_config.conversation_llm.provider,
        model_name=drhyper_config.conversation_llm.model,
        api_key=drhyper_config.conversation_llm.api_key,
        base_url=drhyper_config.conversation_llm.base_url,
        temperature=drhyper_config.conversation_llm.temperature
    )

    graph_model = load_chat_model(
        provider=drhyper_config.graph_llm.provider,
        model_name=drhyper_config.graph_llm.model,
        api_key=drhyper_config.graph_llm.api_key,
        base_url=drhyper_config.graph_llm.base_url,
        temperature=drhyper_config.graph_llm.temperature
    )

    eg = EntityGraph(
        target="Hypertension diagnosis",
        graph_model=graph_model,
        conv_model=conv_model
    )
    eg.entity_graph.clear()
    return eg


# ============================================
# MetricUpdateHandler E2E Tests
# ============================================

@pytest.mark.integration
@pytest.mark.slow
class TestMetricUpdateHandlerE2E:
    """End-to-end tests for MetricUpdateHandler with real LLM"""

    def test_update_bp_with_real_llm(self, db_session, patient_with_data, entity_graph):
        """
        Patient has BP record 145/92.
        LLM should generate code that updates the node value to 145/92.
        """
        entity_graph.entity_graph.add_node(
            "metric_bp",
            name="Blood Pressure",
            value="120/80",  # Old value
            metric_name="Blood Pressure",
            confidence=0.5,
        )

        handler = MetricUpdateHandler(db_session)
        node_data = entity_graph.entity_graph.nodes["metric_bp"]
        success = handler.update_node(
            entity_graph, "metric_bp", patient_with_data.patient_id, node_data
        )

        assert success is True
        updated_node = entity_graph.entity_graph.nodes["metric_bp"]
        assert "145" in str(updated_node["value"])
        assert updated_node["last_updated"] is not None

    def test_update_abstract_node_skipped(self, db_session, patient_with_data, entity_graph):
        """
        Abstract nodes (e.g., "number of readings") should be skipped.
        """
        entity_graph.entity_graph.add_node(
            "abstract_node",
            name="number of blood pressure readings",
            value="",
        )

        handler = MetricUpdateHandler(db_session)
        node_data = entity_graph.entity_graph.nodes["abstract_node"]
        success = handler.update_node(
            entity_graph, "abstract_node", patient_with_data.patient_id, node_data
        )

        # Abstract nodes are "skipped" (returns True) but not updated via LLM
        assert success is True
        assert "Abstract" in entity_graph.entity_graph.nodes["abstract_node"]["value"]

    def test_update_no_record_metric(self, db_session, patient_with_data, entity_graph):
        """
        Metric with no records should result in updated=False.
        """
        entity_graph.entity_graph.add_node(
            "metric_cholesterol",
            name="Total Cholesterol",
            value="",
            confidence=0.8,
        )

        handler = MetricUpdateHandler(db_session)
        node_data = entity_graph.entity_graph.nodes["metric_cholesterol"]
        success = handler.update_node(
            entity_graph, "metric_cholesterol", patient_with_data.patient_id, node_data
        )

        # No records available - LLM should set updated=False
        assert success is False


# ============================================
# SymptomUpdateHandler E2E Tests
# ============================================

@pytest.mark.integration
@pytest.mark.slow
class TestSymptomUpdateHandlerE2E:
    """End-to-end tests for SymptomUpdateHandler with real LLM"""

    def test_update_active_symptom(self, db_session, patient_with_data, entity_graph):
        """
        Patient has active symptom "头痛".
        LLM should generate code that sets status=2.
        """
        entity_graph.entity_graph.add_node(
            "symptom_headache",
            name="头痛",
            status=0,  # Unconfirmed
            value="",
            confidence=0.5,
        )

        handler = SymptomUpdateHandler(db_session)
        node_data = entity_graph.entity_graph.nodes["symptom_headache"]
        success = handler.update_node(
            entity_graph, "symptom_headache", patient_with_data.patient_id, node_data
        )

        assert success is True
        updated_node = entity_graph.entity_graph.nodes["symptom_headache"]
        assert updated_node["status"] == 2  # Active -> confirmed

    def test_update_resolved_symptom(self, db_session, patient_with_data, entity_graph):
        """
        Patient has resolved symptom "恶心".
        LLM should generate code that sets status=0.
        """
        entity_graph.entity_graph.add_node(
            "symptom_nausea",
            name="恶心",
            status=2,  # Currently confirmed
            value="",
        )

        handler = SymptomUpdateHandler(db_session)
        node_data = entity_graph.entity_graph.nodes["symptom_nausea"]
        success = handler.update_node(
            entity_graph, "symptom_nausea", patient_with_data.patient_id, node_data
        )

        assert success is True
        updated_node = entity_graph.entity_graph.nodes["symptom_nausea"]
        assert updated_node["status"] == 0  # Resolved -> unconfirmed

    def test_update_missing_symptom(self, db_session, patient_with_data, entity_graph):
        """
        Symptom not in patient records should result in updated=False.
        """
        entity_graph.entity_graph.add_node(
            "symptom_missing",
            name="视力模糊",
            status=0,
            value="",
        )

        handler = SymptomUpdateHandler(db_session)
        node_data = entity_graph.entity_graph.nodes["symptom_missing"]
        success = handler.update_node(
            entity_graph, "symptom_missing", patient_with_data.patient_id, node_data
        )

        # No matching symptom in records
        assert success is False


# ============================================
# Mixed Node Type E2E Test
# ============================================

@pytest.mark.integration
@pytest.mark.slow
class TestMixedNodesE2E:
    """Test both handlers together with mixed node types"""

    def test_all_handlers_update_correctly(self, db_session, patient_with_data, entity_graph):
        """
        Graph with metric and symptom nodes.
        All should be updated correctly via their respective handlers.
        """
        old_date = datetime.now() - timedelta(days=7)

        # Metric node
        entity_graph.entity_graph.add_node(
            "metric_bp",
            name="Blood Pressure",
            value="120/80",
            metric_name="Blood Pressure",
            confidence=1.0,
            last_updated=old_date,
        )

        # Symptom node
        entity_graph.entity_graph.add_node(
            "symptom_headache",
            name="头痛",
            status=0,
            value="",
            confidence=1.0,
        )

        # Test handlers individually
        bp_handler = MetricUpdateHandler(db_session)
        bp_data = entity_graph.entity_graph.nodes["metric_bp"]
        bp_success = bp_handler.update_node(
            entity_graph, "metric_bp", patient_with_data.patient_id, bp_data
        )
        assert bp_success is True
        assert "145" in str(entity_graph.entity_graph.nodes["metric_bp"]["value"])

        symptom_handler = SymptomUpdateHandler(db_session)
        symptom_data = entity_graph.entity_graph.nodes["symptom_headache"]
        symptom_success = symptom_handler.update_node(
            entity_graph, "symptom_headache", patient_with_data.patient_id, symptom_data
        )
        assert symptom_success is True
        assert entity_graph.entity_graph.nodes["symptom_headache"]["status"] == 2

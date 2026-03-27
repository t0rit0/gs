"""
Integration Tests for Update Agent with Real LLM API

These tests make REAL LLM API calls to verify code generation works correctly.
Tests use the new handler architecture (BaseUpdateAgent + subclasses).

Requires valid LLM API configuration in config.yaml.

Run with: uv run pytest tests/integration/test_update_agent_llm.py -v -s
"""

import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock

from backend.services.update_agent import UpdateAgent
from backend.services.update_agents.metric_handler import MetricUpdateHandler
from backend.services.update_agents.symptom_handler import SymptomUpdateHandler
from backend.services.update_agents.time_decay_handler import TimeDecayUpdateHandler
from backend.services.node_type_matcher import NodeTypeMatcher
from backend.services.metric_crud import MetricCRUD
from backend.database.crud import patient_crud
from backend.database.schemas import PatientCreate
from drhyper.core.graph import EntityGraph
from drhyper.utils.llm_loader import load_chat_model
from drhyper.config.settings import ConfigManager as DrHyperConfig


@pytest.mark.integration
@pytest.mark.slow
class TestUpdateAgentWithRealLLM:
    """Integration tests with real LLM API calls"""

    @pytest.fixture
    def db_session(self):
        from backend.database.base import SessionLocal
        session = SessionLocal()
        session.begin()
        yield session
        session.rollback()
        session.close()

    @pytest.fixture
    def clean_db(self, db_session):
        from backend.database.models import Patient, Conversation, Message, HealthMetricRecord
        db_session.query(HealthMetricRecord).delete()
        db_session.query(Message).delete()
        db_session.query(Conversation).delete()
        db_session.query(Patient).delete()
        db_session.commit()
        yield db_session

    @pytest.fixture
    def patient_with_metrics(self, clean_db):
        """Create patient with health metrics for testing"""
        patient = patient_crud.create(clean_db, PatientCreate(
            name="测试患者 UpdateAgent",
            age=45,
            gender="male",
            phone="13900000000"
        ))

        MetricCRUD.create_record(
            db=clean_db,
            patient_id=patient.patient_id,
            metric_name="Blood Pressure",
            value="145/92",
            measured_at=datetime.now()
        )

        MetricCRUD.create_record(
            db=clean_db,
            patient_id=patient.patient_id,
            metric_name="Blood Glucose",
            value=6.5,
            unit="mmol/L",
            measured_at=datetime.now()
        )

        patient_crud.add_symptom(
            db=clean_db,
            patient_id=patient.patient_id,
            symptom="头痛",
            description="持续 3 天，轻度疼痛",
            status="active"
        )

        clean_db.commit()
        return patient

    @pytest.fixture
    def entity_graph(self):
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

    def test_update_metric_node_with_real_llm(self, db_session, patient_with_metrics, entity_graph):
        """Patient has BP record 145/92. LLM should update node value."""
        entity_graph.entity_graph.add_node(
            "metric_bp",
            name="Blood Pressure",
            value="120/80",
            metric_name="Blood Pressure"
        )

        agent = UpdateAgent(db_session)
        success = agent._update_metric_node(
            entity_graph=entity_graph,
            node_id="metric_bp",
            metric_name="Blood Pressure",
            patient_id=patient_with_metrics.patient_id
        )

        assert success is True
        assert "145" in str(entity_graph.entity_graph.nodes["metric_bp"]["value"])
        assert entity_graph.entity_graph.nodes["metric_bp"]["last_updated"] is not None

    def test_update_symptom_node_with_real_llm(self, db_session, patient_with_metrics, entity_graph):
        """Patient has symptom "头痛" active. LLM should set status=2."""
        entity_graph.entity_graph.add_node(
            "symptom_headache",
            name="头痛",
            status=0,
            value=""
        )

        agent = UpdateAgent(db_session)
        success = agent._update_symptom_node(
            entity_graph=entity_graph,
            node_id="symptom_headache",
            patient_id=patient_with_metrics.patient_id
        )

        assert success is True
        assert entity_graph.entity_graph.nodes["symptom_headache"]["status"] == 2

    def test_update_all_nodes_mixed_types(self, db_session, patient_with_metrics, entity_graph):
        """Graph with metric, symptom, and demographic nodes."""
        old_date = datetime.now() - timedelta(days=7)

        entity_graph.entity_graph.add_node(
            "metric_bp",
            name="Blood Pressure",
            value="120/80",
            metric_name="Blood Pressure",
            confidence=1.0,
        )

        entity_graph.entity_graph.add_node(
            "symptom_headache",
            name="头痛",
            status=0,
            value="",
            confidence=1.0,
        )

        entity_graph.entity_graph.add_node(
            "demo_age",
            name="年龄",
            value=55,
            confidence=1.0,
            last_updated=old_date,
        )

        agent = UpdateAgent(db_session)
        stats = agent.update_all_nodes(entity_graph, patient_with_metrics.patient_id)

        assert stats["metric_updated"] >= 1
        assert stats["symptom_updated"] >= 1
        assert stats["time_decay_applied"] >= 3

        assert "145" in str(entity_graph.entity_graph.nodes["metric_bp"]["value"])
        assert entity_graph.entity_graph.nodes["symptom_headache"]["status"] == 2


@pytest.mark.integration
@pytest.mark.slow
class TestNodeTypeMatcherIntegration:
    """Integration tests for NodeTypeMatcher with real data"""

    def test_classify_node_from_real_entity_graph(self):
        metric_node = {
            "name": "Blood Pressure",
            "value": "145/92",
            "status": 2,
            "confidence": 0.9,
            "metric_name": "Blood Pressure",
            "last_updated": datetime.now()
        }
        symptom_node = {
            "name": "头痛",
            "value": "持续 3 天",
            "status": 1,
            "confidence": 0.7,
            "last_updated": datetime.now()
        }
        demo_node = {
            "name": "年龄",
            "value": "55",
            "status": 2,
            "confidence": 1.0
        }

        assert NodeTypeMatcher.classify_node(metric_node) == ("metric", "Blood Pressure")
        assert NodeTypeMatcher.classify_node(symptom_node) == ("symptom", None)
        assert NodeTypeMatcher.classify_node(demo_node) == ("time_decay", None)

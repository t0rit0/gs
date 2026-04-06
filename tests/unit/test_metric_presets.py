"""
Tests for Metric Preset Injection

TDD for metric_presets.py - YAML-driven metric data injection into EntityGraph.
Metric node list comes from YAML config + DB data (NOT from LLM entity extraction).
"""

from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.base import Base
from backend.database.models import Patient
from backend.services.metric_crud import MetricCRUD
from backend.services.metric_presets import (
    MetricPresetRegistry,
    _make_generic_preset,
    get_metric_node_list,
    inject_metric_presets,
)

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_metric_presets.db"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(scope="function")
def db_session():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()

    patient = Patient(
        patient_id="test-patient-456", name="Test Patient 456", age=50, gender="female"
    )
    db.add(patient)
    db.commit()

    yield db

    db.close()
    Base.metadata.drop_all(bind=engine)


# ---------------------------------------------------------------------------
# _make_generic_preset
# ---------------------------------------------------------------------------


class TestGenericPreset:
    """Tests for _make_generic_preset (fallback for unknown metrics)"""

    def test_returns_none_when_no_record(self, db_session):
        preset_func = _make_generic_preset("Custom Metric")

        result = preset_func(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Custom Metric",
            parent_id="v3",
            parent_name="Custom Metric",
        )

        assert result is None

    def test_returns_data_when_record_exists(self, db_session):
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Custom Metric",
            value=1.5,
            unit="mg/dL",
            measured_at=datetime.now(),
            source="lab",
        )

        preset_func = _make_generic_preset("Custom Metric")

        result = preset_func(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Custom Metric",
            parent_id="v3",
            parent_name="Custom Metric",
        )

        assert result is not None
        assert result["value"] == "1.5"
        assert result["metric_name"] == "Custom Metric"


# ---------------------------------------------------------------------------
# MetricPresetRegistry
# ---------------------------------------------------------------------------


class TestMetricPresetRegistry:
    """Tests for MetricPresetRegistry (YAML-driven)"""

    def test_registry_loads_from_yaml(self):
        """Registry should load presets from YAML config files"""
        registry = MetricPresetRegistry()

        # Should have loaded presets from config/metric/ YAML files
        assert "Blood Pressure" in registry._registry
        assert "Blood Glucose" in registry._registry
        assert "Heart Rate" in registry._registry
        assert "Weight" in registry._registry

    def test_get_presets_returns_yaml_presets(self):
        """get_presets should return YAML-defined presets"""
        registry = MetricPresetRegistry()

        presets = registry.get_presets("Heart Rate")

        assert len(presets) > 0
        assert presets[0][0] == "latest"

    def test_get_presets_fallback_for_unknown(self):
        """get_presets should create generic fallback for unknown metrics"""
        registry = MetricPresetRegistry()

        presets = registry.get_presets("Unknown Metric XYZ")

        assert len(presets) > 0
        assert presets[0][0] == "_fallback"

    def test_fallback_is_cached(self):
        """Same unknown metric should return cached fallback"""
        registry = MetricPresetRegistry()

        presets1 = registry.get_presets("Cached Metric")
        presets2 = registry.get_presets("Cached Metric")

        assert presets1[0][1] is presets2[0][1]


# ---------------------------------------------------------------------------
# get_metric_node_list
# ---------------------------------------------------------------------------


class TestGetMetricNodeList:
    """Tests for get_metric_node_list (YAML + DB union)"""

    def test_includes_yaml_metrics(self, db_session):
        """Should include metrics defined in YAML even without DB records"""
        metric_list = get_metric_node_list(db_session, "test-patient-456")

        # These are defined in YAML files
        assert "Blood Pressure" in metric_list
        assert "Blood Glucose" in metric_list
        assert "Heart Rate" in metric_list
        assert "Weight" in metric_list

    def test_includes_db_metrics_not_in_yaml(self, db_session):
        """Should include metrics found in DB but not in YAML config"""
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Serum Ferritin",
            value=45.0,
            unit="ng/mL",
            measured_at=datetime.now(),
            source="lab",
        )

        metric_list = get_metric_node_list(db_session, "test-patient-456")

        assert "Serum Ferritin" in metric_list

    def test_returns_union_of_yaml_and_db(self, db_session):
        """Should return union of YAML-defined and DB-discovered metrics"""
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Custom Lab Test",
            value=1.5,
            unit="mg/dL",
            measured_at=datetime.now(),
            source="lab",
        )

        metric_list = get_metric_node_list(db_session, "test-patient-456")

        # YAML metrics should be present
        assert "Blood Pressure" in metric_list
        # DB-only metric should be present
        assert "Custom Lab Test" in metric_list

    def test_returns_sorted_list(self, db_session):
        """Should return sorted deduplicated list"""
        metric_list = get_metric_node_list(db_session, "test-patient-456")

        assert metric_list == sorted(metric_list)


# ---------------------------------------------------------------------------
# inject_metric_presets
# ---------------------------------------------------------------------------


class TestInjectMetricPresets:
    """Tests for inject_metric_presets function (YAML + DB driven)"""

    def test_injects_preset_for_yaml_metric_with_data(self, db_session):
        """Should inject preset for YAML-defined metric when DB has data"""
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Heart Rate",
            value=75,
            unit="bpm",
            measured_at=datetime.now(),
            source="manual",
        )

        result = inject_metric_presets(
            patient_id="test-patient-456",
            db=db_session,
        )

        assert len(result) >= 1
        hr_nodes = [n for n in result if "Heart Rate" in n["name"]]
        assert len(hr_nodes) == 1
        assert hr_nodes[0]["value"] == "75"

    def test_injects_preset_for_bp_composite(self, db_session):
        """Should inject BP preset with composite value from YAML config"""
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Blood Pressure",
            value="138/88",
            unit="mmHg",
            measured_at=datetime.now(),
            source="manual",
        )

        result = inject_metric_presets(
            patient_id="test-patient-456",
            db=db_session,
        )

        bp_nodes = [n for n in result if "Blood Pressure" in n["name"]]
        assert len(bp_nodes) >= 1
        latest_node = next(n for n in bp_nodes if n["name"].split("(")[-1].rstrip(")") == "latest")
        assert latest_node["value"] == "138/88"

    def test_bp_systolic_and_diastolic_dimensions(self, db_session):
        """Blood Pressure YAML should create systolic and diastolic preset nodes"""
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Blood Pressure",
            value="148/91",
            unit="mmHg",
            measured_at=datetime.now(),
            source="manual",
        )

        result = inject_metric_presets(
            patient_id="test-patient-456",
            db=db_session,
        )

        bp_nodes = [n for n in result if "Blood Pressure" in n["name"]]
        suffixes = [n["name"].split("(")[-1].rstrip(")") for n in bp_nodes]

        assert "latest_systolic" in suffixes
        assert "latest_diastolic" in suffixes

        systolic_node = next(n for n in bp_nodes if "latest_systolic" in n["name"])
        diastolic_node = next(n for n in bp_nodes if "latest_diastolic" in n["name"])

        assert systolic_node["value"] == "148"
        assert diastolic_node["value"] == "91"

    def test_skips_yaml_metric_with_no_data(self, db_session):
        """Should not create preset node for YAML metric with no DB records"""
        # Don't create any records for Heart Rate
        result = inject_metric_presets(
            patient_id="test-patient-456",
            db=db_session,
        )

        hr_nodes = [n for n in result if "Heart Rate" in n["name"]]
        assert len(hr_nodes) == 0

    def test_injects_generic_preset_for_db_metric_not_in_yaml(self, db_session):
        """Should inject generic fallback for DB metric not in YAML config"""
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Custom Lab Test",
            value=1.5,
            unit="mg/dL",
            measured_at=datetime.now(),
            source="lab",
        )

        result = inject_metric_presets(
            patient_id="test-patient-456",
            db=db_session,
        )

        custom_nodes = [n for n in result if "Custom Lab Test" in n["name"]]
        assert len(custom_nodes) == 1
        assert custom_nodes[0]["value"] == "1.5"

    def test_handles_multiple_metrics(self, db_session):
        """Should create presets for multiple metrics with data"""
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Heart Rate",
            value=76,
            unit="bpm",
            measured_at=datetime.now(),
            source="manual",
        )
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Weight",
            value=71.5,
            unit="kg",
            measured_at=datetime.now(),
            source="manual",
        )
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Blood Glucose",
            value=112,
            unit="mg/dL",
            measured_at=datetime.now(),
            source="manual",
        )

        result = inject_metric_presets(
            patient_id="test-patient-456",
            db=db_session,
        )

        metric_names = {n["metric_name"] for n in result}
        assert "Heart Rate" in metric_names
        assert "Weight" in metric_names
        assert "Blood Glucose" in metric_names

    def test_graph_model_param_accepted(self, db_session):
        """Should accept graph_model parameter without error"""
        from unittest.mock import Mock

        result = inject_metric_presets(
            patient_id="test-patient-456",
            db=db_session,
            graph_model=Mock(),
        )

        # No data → no presets, but should not error
        assert isinstance(result, list)

    def test_preset_nodes_have_correct_structure(self, db_session):
        """Preset nodes should have all required fields"""
        MetricCRUD.create_record(
            db=db_session,
            patient_id="test-patient-456",
            metric_name="Weight",
            value=65.5,
            unit="kg",
            measured_at=datetime.now(),
            source="manual",
        )

        result = inject_metric_presets(
            patient_id="test-patient-456",
            db=db_session,
        )

        assert len(result) == 1
        node = result[0]
        assert node["source"] == "preset"
        assert node["type"] == "health_metric"
        assert node["metric_name"] == "Weight"
        assert "id" in node
        assert "name" in node
        assert "value" in node
        assert "weight" in node
        assert node["status"] == 2

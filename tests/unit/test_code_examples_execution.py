"""
Tests for code_examples.py — verify examples execute correctly against real DB.

Tests that each example code can be executed with real database data
and produces the expected result dict format.
"""

import pytest
from datetime import datetime, timedelta

from backend.services.update_agents.code_examples import (
    BP_EXAMPLE,
    DEFAULT_METRIC_EXAMPLE,
    GLUCOSE_EXAMPLE,
    METRIC_EXAMPLES,
)
from backend.services.metric_crud import MetricCRUD
from backend.database.crud import patient_crud
from backend.database.schemas import PatientCreate
from backend.database.base import SessionLocal


def _extract_first_example(full_code: str) -> str:
    """Extract only the first example variant from a multi-example code block."""
    # Split on "=== Example" markers, keep only the first block
    parts = full_code.split("# === Example")
    if len(parts) <= 1:
        return full_code

    # Re-add the marker and everything before the second marker
    return "# === Example" + parts[1]


@pytest.fixture(scope="function")
def db_session():
    """Provide fresh database session for each test"""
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
def patient_with_metrics(clean_db):
    """Create patient with metric records matching all example metric names."""
    patient = patient_crud.create(clean_db, PatientCreate(
        name="示例验证患者",
        age=55,
        gender="male",
        phone="13700000001",
    ))
    now = datetime.now()

    records = [
        ("Blood Pressure", "145/92", None, "Systolic", 145.0, "Diastolic", 92.0, "mmHg", now - timedelta(hours=2)),
        ("Systolic BP", "145", 145.0, None, None, None, None, "mmHg", now - timedelta(hours=2)),
        ("Diastolic BP", "92", 92.0, None, None, None, None, "mmHg", now - timedelta(hours=2)),
        ("Heart Rate", "78", 78.0, None, None, None, None, "bpm", now - timedelta(hours=1)),
        ("Weight", "75.5", 75.5, None, None, None, None, "kg", now - timedelta(days=3)),
        ("BMI", "25.3", 25.3, None, None, None, None, "kg/m2", now - timedelta(days=3)),
        ("Glucose", "6.5", 6.5, None, None, None, None, "mmol/L", now - timedelta(days=1), "fasting"),
        ("HbA1c", "7.2", 7.2, None, None, None, None, "%", now - timedelta(days=45)),
        ("Creatinine", "88", 88.0, None, None, None, None, "umol/L", now - timedelta(days=5)),
        ("eGFR", "90", 90.0, None, None, None, None, "mL/min", now - timedelta(days=5)),
        ("Total Cholesterol", "5.8", 5.8, None, None, None, None, "mmol/L", now - timedelta(days=10)),
        ("LDL Cholesterol", "3.5", 3.5, None, None, None, None, "mmol/L", now - timedelta(days=10)),
        ("HDL Cholesterol", "1.2", 1.2, None, None, None, None, "mmol/L", now - timedelta(days=10)),
        ("Triglycerides", "1.8", 1.8, None, None, None, None, "mmol/L", now - timedelta(days=10)),
        ("TSH", "2.5", 2.5, None, None, None, None, "mIU/L", now - timedelta(days=7)),
    ]

    for metric_name, value, value_numeric, c1n, c1v, c2n, c2v, unit, measured_at, *context in records:
        MetricCRUD.create_record(
            db=clean_db,
            patient_id=patient.patient_id,
            metric_name=metric_name,
            value=value,
            measured_at=measured_at,
            unit=unit,
            component_1_name=c1n,
            component_1_value=c1v,
            component_2_name=c2n,
            component_2_value=c2v,
            context=context[0] if context else None,
        )

    clean_db.commit()
    return patient


# Metric names where we inserted test data, and their expected value patterns
METRIC_NAMES_WITH_DATA = {
    "Blood Pressure": "145/92",
    "Systolic BP": "145",
    "Diastolic BP": "92",
    "Heart Rate": "78",
    "Weight": "75.5",
    "BMI": "25.3",
    "Glucose": "6.5",
    "HbA1c": "7.2",
    "Creatinine": "88",
    "eGFR": "90",
    "Total Cholesterol": "5.8",
    "LDL Cholesterol": "3.5",
    "HDL Cholesterol": "1.2",
    "Triglycerides": "1.8",
    "TSH": "2.5",
}


class TestExampleCodeExecution:
    """Verify each example code actually executes correctly against real DB data."""

    @pytest.mark.parametrize("metric_name", list(METRIC_NAMES_WITH_DATA.keys()))
    def test_example_executes_and_reads_data(self, db_session, patient_with_metrics, metric_name):
        """First example variant of each metric should execute and read correct data."""
        full_code = METRIC_EXAMPLES[metric_name]
        # Only execute the first variant (Example 1: get latest record)
        code = _extract_first_example(full_code)

        exec_globals = {
            "patient_id": patient_with_metrics.patient_id,
            "sandbox": db_session,
            "MetricCRUD": MetricCRUD,
            "patient_crud": patient_crud,
            "node_id": "test_node",
            "datetime": datetime,
            "result": {},
        }

        exec(code, exec_globals)
        result = exec_globals["result"]

        # Must have set updated=True
        assert result.get("updated") is True, (
            f"{metric_name}: example code did not set result['updated']=True. "
            f"Result: {result}"
        )

        # Must have a non-empty node_value
        node_value = result.get("node_value", "")
        assert node_value and str(node_value).strip(), (
            f"{metric_name}: example code returned empty node_value. Result: {result}"
        )

        # Value should contain expected pattern
        expected = METRIC_NAMES_WITH_DATA[metric_name]
        assert expected in str(node_value), (
            f"{metric_name}: expected '{expected}' in node_value '{node_value}'"
        )

        # Must have node_status (2 = high confidence for recent data)
        assert "node_status" in result, (
            f"{metric_name}: example code missing result['node_status']. Result: {result}"
        )
        assert result["node_status"] in (1, 2), (
            f"{metric_name}: unexpected status {result['node_status']}"
        )

    def test_default_example_executes(self, db_session, patient_with_metrics):
        """Default fallback example should also work with any metric name."""
        code = DEFAULT_METRIC_EXAMPLE.format(metric_name="Glucose")
        code = _extract_first_example(code)

        exec_globals = {
            "patient_id": patient_with_metrics.patient_id,
            "sandbox": db_session,
            "MetricCRUD": MetricCRUD,
            "patient_crud": patient_crud,
            "node_id": "test_node",
            "datetime": datetime,
            "result": {},
        }

        exec(code, exec_globals)
        result = exec_globals["result"]

        assert result.get("updated") is True
        assert "6.5" in str(result.get("node_value", ""))

    def test_bp_example_composite_fallback(self, db_session, patient_with_metrics):
        """BP example should fall through to component_1/component_2 if value_string empty."""
        # Create a BP record with NO value_string but WITH components
        MetricCRUD.create_record(
            db=db_session,
            patient_id=patient_with_metrics.patient_id,
            metric_name="Blood Pressure",
            value="",  # empty value_string
            measured_at=datetime.now(),
            component_1_name="Systolic",
            component_1_value=130.0,
            component_2_name="Diastolic",
            component_2_value=85.0,
        )
        db_session.commit()

        code = _extract_first_example(BP_EXAMPLE)
        exec_globals = {
            "patient_id": patient_with_metrics.patient_id,
            "sandbox": db_session,
            "MetricCRUD": MetricCRUD,
            "patient_crud": patient_crud,
            "node_id": "test_node",
            "datetime": datetime,
            "result": {},
        }

        exec(code, exec_globals)
        result = exec_globals["result"]

        # Should have constructed value from components
        assert result.get("updated") is True, f"BP composite fallback failed: {result}"
        node_value = str(result.get("node_value", ""))
        assert "130" in node_value and "85" in node_value, (
            f"Expected 130/85 in '{node_value}'"
        )

    def test_example_no_data_fails_gracefully(self, db_session, patient_with_metrics):
        """Example should handle missing data gracefully (updated=False)."""
        code = _extract_first_example(GLUCOSE_EXAMPLE)

        # Use a metric name that has no records
        exec_globals = {
            "patient_id": patient_with_metrics.patient_id,
            "sandbox": db_session,
            "MetricCRUD": MetricCRUD,
            "patient_crud": patient_crud,
            "node_id": "test_node",
            "datetime": datetime,
            "result": {},
        }

        # Override metric name to one that doesn't exist
        code = code.replace('"Glucose"', '"NonExistent Metric"')

        exec(code, exec_globals)
        result = exec_globals["result"]

        # Should gracefully set updated=False with a reason
        assert result.get("updated") is False
        assert "reason" in result
        assert len(result["reason"]) > 0

    def test_result_format_compatible_with_base_handler(self, db_session, patient_with_metrics):
        """Result dict format must be compatible with _apply_result_to_graph()."""
        # This verifies the result format matches what BaseUpdateAgent expects
        code = _extract_first_example(METRIC_EXAMPLES["Blood Pressure"])

        exec_globals = {
            "patient_id": patient_with_metrics.patient_id,
            "sandbox": db_session,
            "MetricCRUD": MetricCRUD,
            "patient_crud": patient_crud,
            "node_id": "test_node",
            "datetime": datetime,
            "result": {},
        }

        exec(code, exec_globals)
        result = exec_globals["result"]

        # Fields expected by _apply_result_to_graph() in base.py
        assert "updated" in result
        assert "node_value" in result
        assert "node_status" in result

        # node_status must be valid: str in STATUS_MAP or int in (0, 1, 2)
        status = result["node_status"]
        assert isinstance(status, (int, float)) and status in (0, 1, 2) or isinstance(status, str), (
            f"Invalid node_status: {status}"
        )

        # measured_at must be a valid ISO string (if present)
        if "measured_at" in result:
            datetime.fromisoformat(result["measured_at"])  # Should not raise

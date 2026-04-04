"""
Tests for code_examples.py — pre-written code examples for UpdateAgent.

Verifies that all example code is compilable and the example registry
returns correct examples for known/unknown metric names.
"""

import pytest

from backend.services.update_agents.code_examples import (
    BP_EXAMPLE,
    DEFAULT_METRIC_EXAMPLE,
    GLUCOSE_EXAMPLE,
    HBA1C_EXAMPLE,
    HEART_RATE_EXAMPLE,
    METRIC_EXAMPLES,
    WEIGHT_EXAMPLE,
    get_metric_example,
)


class TestCodeExamplesCompilable:
    """All example code strings must be valid Python (compilable)."""

    @pytest.mark.parametrize("metric_name,example_code", list(METRIC_EXAMPLES.items()), ids=lambda x: x[0])
    def test_known_metric_examples_compile(self, metric_name, example_code):
        """Every registered metric example must compile as valid Python."""
        compile(example_code, f"<example:{metric_name}>", "exec")

    def test_default_example_compiles(self):
        """The default fallback example must compile."""
        code = DEFAULT_METRIC_EXAMPLE.format(metric_name="TestMetric")
        compile(code, "<default_example>", "exec")


class TestGetMetricExample:
    """Tests for the get_metric_example() lookup function."""

    @pytest.mark.parametrize("metric_name", [
        "Blood Pressure",
        "Systolic BP",
        "Diastolic BP",
        "Heart Rate",
        "Weight",
        "BMI",
        "Glucose",
        "HbA1c",
        "Creatinine",
        "eGFR",
        "Total Cholesterol",
        "LDL Cholesterol",
        "HDL Cholesterol",
        "Triglycerides",
        "TSH",
    ])
    def test_known_metric_returns_specific_example(self, metric_name):
        """Known metrics must return their dedicated example (not default)."""
        result = get_metric_example(metric_name)
        assert result is not DEFAULT_METRIC_EXAMPLE
        assert metric_name in METRIC_EXAMPLES
        assert result == METRIC_EXAMPLES[metric_name]

    def test_unknown_metric_returns_default(self):
        """Unknown metric names must fall back to the default example."""
        result = get_metric_example("Unknown Super Rare Metric")
        assert result == DEFAULT_METRIC_EXAMPLE

    def test_empty_string_returns_default(self):
        """Empty metric name falls back to default."""
        result = get_metric_example("")
        assert result == DEFAULT_METRIC_EXAMPLE

    def test_blood_pressure_example_covers_composite_values(self):
        """BP example must reference component_1/component_2 for composite values."""
        assert "component_1_value" in BP_EXAMPLE
        assert "component_2_value" in BP_EXAMPLE

    def test_glucose_example_uses_value_string(self):
        """Glucose example must use value_string as primary field."""
        assert "value_string" in GLUCOSE_EXAMPLE

    def test_hba1c_example_has_90_day_freshness(self):
        """HbA1c example must allow 90-day freshness (quarterly measurement)."""
        assert "90" in HBA1C_EXAMPLE

    def test_heart_rate_example_covers_today_query(self):
        """Heart Rate example must include a today-query variant."""
        assert "today_start" in HEART_RATE_EXAMPLE or "replace(hour=0" in HEART_RATE_EXAMPLE

    def test_weight_example_covers_recent_range(self):
        """Weight example must include a recent-range query variant."""
        assert "timedelta" in WEIGHT_EXAMPLE

    def test_all_examples_use_result_variable(self):
        """All examples must set result variables (not return statements)."""
        for name, code in METRIC_EXAMPLES.items():
            assert "result[" in code, f"{name} example missing result[] assignment"
            assert "return " not in code, f"{name} example contains return statement"

    def test_all_examples_no_entity_graph_access(self):
        """No example should directly access entity_graph."""
        for name, code in METRIC_EXAMPLES.items():
            assert "entity_graph.nodes[" not in code, f"{name} example accesses entity_graph directly"

    def test_all_examples_use_patient_id_variable(self):
        """All examples must reference patient_id (not hardcoded)."""
        for name, code in METRIC_EXAMPLES.items():
            assert "patient_id" in code, f"{name} example missing patient_id reference"

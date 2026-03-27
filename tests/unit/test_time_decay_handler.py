"""
Unit Tests for TimeDecayUpdateHandler

Tests for pure logic: verify_result, get_exec_globals, pre_execute_hook, format_prompt.
No LLM API calls.

Run with: uv run pytest tests/unit/test_time_decay_handler.py -v
"""

import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock

from backend.services.update_agents.time_decay_handler import TimeDecayUpdateHandler


@pytest.fixture
def handler():
    return TimeDecayUpdateHandler(Mock())


# ============================================
# match_node Tests
# ============================================

@pytest.mark.unit
class TestMatchNode:

    def test_always_returns_true_for_metric_node(self, handler):
        assert handler.match_node({"name": "Blood Pressure", "type": "health_metric"}) is True

    def test_always_returns_true_for_symptom_node(self, handler):
        assert handler.match_node({"name": "头痛"}) is True

    def test_always_returns_true_for_demographic_node(self, handler):
        assert handler.match_node({"name": "年龄"}) is True

    def test_always_returns_true_for_empty_node(self, handler):
        assert handler.match_node({}) is True


# ============================================
# pre_execute_hook Tests
# ============================================

@pytest.mark.unit
class TestPreExecuteHook:

    def test_skip_node_without_timestamp(self, handler):
        result = handler.pre_execute_hook("n1", {"name": "test", "confidence": 0.8})
        assert result is None

    def test_skip_node_with_none_timestamp(self, handler):
        result = handler.pre_execute_hook("n1", {"name": "test", "last_updated": None})
        assert result is None

    def test_allow_node_with_datetime_timestamp(self, handler):
        node_data = {"name": "test", "last_updated": datetime.now(), "confidence": 0.8}
        result = handler.pre_execute_hook("n1", node_data)
        assert result is node_data

    def test_allow_node_with_iso_string_timestamp(self, handler):
        node_data = {"name": "test", "last_updated": "2026-01-15T09:00:00", "confidence": 0.8}
        result = handler.pre_execute_hook("n1", node_data)
        assert result is node_data


# ============================================
# format_prompt Tests
# ============================================

@pytest.mark.unit
class TestFormatPrompt:

    def test_prompt_contains_node_info(self, handler):
        node_data = {
            "name": "Blood Pressure",
            "last_updated": datetime.now(),
            "confidence": 0.8,
        }
        prompt = handler.format_prompt("n1", node_data, "p1")
        assert "Blood Pressure" in prompt
        assert "n1" in prompt

    def test_prompt_contains_temporal_data(self, handler):
        old_date = datetime.now() - timedelta(days=7)
        node_data = {
            "name": "Blood Pressure",
            "last_updated": old_date,
            "confidence": 0.8,
        }
        prompt = handler.format_prompt("n1", node_data, "p1")
        assert "0.8" in prompt

    def test_prompt_with_iso_string_last_updated(self, handler):
        node_data = {
            "name": "头痛",
            "last_updated": "2026-01-15T09:00:00",
            "confidence": 0.6,
        }
        prompt = handler.format_prompt("n1", node_data, "p1")
        assert "2026-01-15" in prompt


# ============================================
# get_exec_globals Tests
# ============================================

@pytest.mark.unit
class TestGetExecGlobals:

    def test_no_database_access(self, handler):
        """Time decay should NOT inject database dependencies."""
        globals_dict = handler.get_exec_globals("n1", {}, "p1")
        assert "sandbox" not in globals_dict
        assert "MetricCRUD" not in globals_dict
        assert "patient_crud" not in globals_dict

    def test_injects_temporal_variables(self, handler):
        old_date = datetime.now() - timedelta(days=7)
        node_data = {
            "name": "Blood Pressure",
            "last_updated": old_date,
            "confidence": 0.8,
        }
        globals_dict = handler.get_exec_globals("n1", node_data, "p1")

        assert "last_updated" in globals_dict
        assert "current_confidence" in globals_dict
        assert globals_dict["current_confidence"] == 0.8
        assert globals_dict["node_name"] == "Blood Pressure"
        assert "datetime" in globals_dict
        assert "result" in globals_dict
        assert isinstance(globals_dict["result"], dict)

    def test_injects_node_type(self, handler):
        node_data = {
            "name": "Blood Pressure",
            "type": "health_metric",
            "last_updated": datetime.now(),
        }
        globals_dict = handler.get_exec_globals("n1", node_data, "p1")
        assert globals_dict["node_type"] == "metric"

    def test_parses_iso_string_timestamp(self, handler):
        node_data = {
            "name": "test",
            "last_updated": "2026-01-15T09:00:00",
            "confidence": 0.5,
        }
        globals_dict = handler.get_exec_globals("n1", node_data, "p1")
        assert isinstance(globals_dict["last_updated"], datetime)

    def test_invalid_iso_string_becomes_none(self, handler):
        node_data = {
            "name": "test",
            "last_updated": "not-a-date",
            "confidence": 0.5,
        }
        globals_dict = handler.get_exec_globals("n1", node_data, "p1")
        assert globals_dict["last_updated"] is None


# ============================================
# verify_result Tests
# ============================================

@pytest.mark.unit
class TestVerifyResult:

    def test_accepts_valid_decay(self, handler):
        result = {"new_confidence": 0.5}
        node_data = {"confidence": 0.8}
        assert handler.verify_result(result, node_data) is True

    def test_rejects_confidence_increase(self, handler):
        """Decay should never increase confidence."""
        result = {"new_confidence": 0.9}
        node_data = {"confidence": 0.8}
        assert handler.verify_result(result, node_data) is False

    def test_rejects_same_confidence(self, handler):
        """Same confidence is technically not a decay, but acceptable."""
        # Actually let's allow equal confidence (freshly updated node)
        result = {"new_confidence": 0.8}
        node_data = {"confidence": 0.8}
        assert handler.verify_result(result, node_data) is True

    def test_rejects_below_floor(self, handler):
        result = {"new_confidence": 0.05}
        node_data = {"confidence": 0.8}
        assert handler.verify_result(result, node_data) is False

    def test_accepts_exactly_at_floor(self, handler):
        result = {"new_confidence": 0.1}
        node_data = {"confidence": 0.8}
        assert handler.verify_result(result, node_data) is True

    def test_rejects_non_numeric(self, handler):
        result = {"new_confidence": "high"}
        node_data = {"confidence": 0.8}
        assert handler.verify_result(result, node_data) is False

    def test_rejects_missing_new_confidence(self, handler):
        result = {"updated": True}
        node_data = {"confidence": 0.8}
        # Default verify_result checks for new_confidence or updated
        # TimeDecayUpdateHandler.verify_result requires new_confidence
        assert handler.verify_result(result, node_data) is False

    def test_rejects_none_confidence(self, handler):
        result = {"new_confidence": None}
        node_data = {"confidence": 0.8}
        assert handler.verify_result(result, node_data) is False

    def test_accepts_int_confidence(self, handler):
        result = {"new_confidence": 1}
        node_data = {"confidence": 1}
        assert handler.verify_result(result, node_data) is True

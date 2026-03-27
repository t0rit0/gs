"""
Unit Tests for BaseUpdateAgent

Tests for pure logic methods in the abstract base class:
- _extract_code: Extract Python code from LLM responses
- _validate_code: Validate generated code before execution
- _apply_result_to_graph: Apply result variables to entity graph
- Template method: update_node orchestrates the workflow

No LLM API calls in these tests.

Run with: uv run pytest tests/unit/test_update_agents_base.py -v
"""

import pytest
from datetime import datetime
from unittest.mock import Mock, MagicMock, patch, call
from collections import UserDict

from backend.services.update_agents.base import BaseUpdateAgent


# ============================================
# Concrete Test Implementation
# ============================================

class ConcreteTestHandler(BaseUpdateAgent):
    """Minimal concrete implementation for testing BaseUpdateAgent"""

    @property
    def handler_name(self) -> str:
        return "test"

    def match_node(self, node_data: dict) -> bool:
        return node_data.get("type") == "test"

    def format_prompt(self, node_id: str, node_data: dict, patient_id: str) -> str:
        return f"Update node {node_id} with {node_data.get('name', '')}"

    def get_exec_globals(self, node_id: str, node_data: dict, patient_id: str) -> dict:
        return {
            "patient_id": patient_id,
            "node_id": node_id,
            "result": {},
            "sandbox": self.db,
        }


@pytest.fixture
def handler(db_session):
    """Create a concrete test handler"""
    return ConcreteTestHandler(db_session)


def _make_mock_graph():
    """Create a mock EntityGraph with nodes dict"""
    graph = Mock()
    graph.entity_graph = Mock()
    nodes = {}
    graph.entity_graph.nodes = nodes
    return graph


def _make_handler():
    """Helper to create a ConcreteTestHandler without db_session (for tests that don't need db)"""
    mock_db = Mock()
    return ConcreteTestHandler(mock_db)


# ============================================
# _extract_code Tests
# ============================================

@pytest.mark.unit
class TestExtractCode:
    """Test Python code extraction from LLM responses"""

    def test_extract_from_python_markdown_block(self):
        handler = _make_handler()
        response = '```python\nresult["updated"] = True\nresult["node_value"] = "145/92"\n```'
        code = handler._extract_code(response)
        assert 'result["updated"] = True' in code
        assert 'result["node_value"] = "145/92"' in code
        assert '```' not in code

    def test_extract_from_generic_code_block(self):
        handler = _make_handler()
        response = '```\nrecord = MetricCRUD.get_latest_record(sandbox, patient_id, "BP")\n```'
        code = handler._extract_code(response)
        assert 'MetricCRUD.get_latest_record' in code
        assert '```' not in code

    def test_extract_plain_text_code(self):
        handler = _make_handler()
        response = 'result["updated"] = True\nresult["node_value"] = "test"'
        code = handler._extract_code(response)
        assert code.strip() == response.strip()

    def test_extract_with_surrounding_text(self):
        handler = _make_handler()
        response = 'Here is the code:\n```python\nresult["updated"] = True\n```\nThat should work.'
        code = handler._extract_code(response)
        assert 'result["updated"] = True' in code
        assert 'Here is the code' not in code

    def test_extract_empty_response(self):
        handler = _make_handler()
        code = handler._extract_code("")
        assert code == ""

    def test_extract_whitespace_only(self):
        handler = _make_handler()
        code = handler._extract_code("   \n\n   ")
        assert code.strip() == ""


# ============================================
# _validate_code Tests
# ============================================

@pytest.mark.unit
class TestValidateCode:
    """Test code validation before execution"""

    def test_reject_return_statement(self):
        handler = _make_handler()
        code = 'return result["updated"]'
        is_valid, error = handler._validate_code(code, "test_node")
        assert is_valid is False
        assert "return" in error.lower()

    def test_reject_entity_graph_direct_access(self):
        handler = _make_handler()
        code = 'entity_graph.nodes["test"] = "value"'
        is_valid, error = handler._validate_code(code, "test_node")
        assert is_valid is False
        assert "entity_graph" in error.lower()

    def test_reject_entity_graph_entity_graph_access(self):
        handler = _make_handler()
        code = 'entity_graph.entity_graph.nodes["test"] = "value"'
        is_valid, error = handler._validate_code(code, "test_node")
        assert is_valid is False

    def test_reject_syntax_error(self):
        handler = _make_handler()
        code = 'result["updated" = True'  # Missing closing bracket
        is_valid, error = handler._validate_code(code, "test_node")
        assert is_valid is False
        assert "syntax" in error.lower()

    def test_accept_valid_code(self):
        handler = _make_handler()
        code = 'result["updated"] = True\nresult["node_value"] = "145/92"'
        is_valid, error = handler._validate_code(code, "test_node")
        assert is_valid is True
        assert error is None

    def test_accept_code_with_variables(self):
        handler = _make_handler()
        code = '''record = MetricCRUD.get_latest_record(sandbox, patient_id, "BP")
if record:
    result["node_value"] = record.value_string
    result["updated"] = True
else:
    result["updated"] = False'''
        is_valid, error = handler._validate_code(code, "test_node")
        assert is_valid is True

    def test_accept_confidence_assignment(self):
        handler = _make_handler()
        code = 'result["new_confidence"] = 0.5'
        is_valid, error = handler._validate_code(code, "test_node")
        assert is_valid is True


# ============================================
# _apply_result_to_graph Tests
# ============================================

@pytest.mark.unit
class TestApplyResultToGraph:
    """Test applying result variables to entity graph"""

    def test_apply_value_update(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"value": "old"}

        success = handler._apply_result_to_graph(graph, "n1", "test", {
            "updated": True, "node_value": "new"
        })

        assert success is True
        assert graph.entity_graph.nodes["n1"]["value"] == "new"

    def test_apply_status_numeric(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"status": 0}

        success = handler._apply_result_to_graph(graph, "n1", "test", {
            "updated": True, "node_status": 2
        })

        assert success is True
        assert graph.entity_graph.nodes["n1"]["status"] == 2

    def test_apply_status_string_to_numeric(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"status": 0}

        success = handler._apply_result_to_graph(graph, "n1", "test", {
            "updated": True, "node_status": "active"
        })

        assert success is True
        assert graph.entity_graph.nodes["n1"]["status"] == 2

    def test_apply_status_string_resolved(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"status": 2}

        success = handler._apply_result_to_graph(graph, "n1", "test", {
            "updated": True, "node_status": "resolved"
        })

        assert success is True
        assert graph.entity_graph.nodes["n1"]["status"] == 0

    def test_apply_confidence(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"confidence": 1.0}

        success = handler._apply_result_to_graph(graph, "n1", "time_decay", {
            "new_confidence": 0.5
        })

        assert success is True
        assert graph.entity_graph.nodes["n1"]["confidence"] == 0.5

    def test_apply_measured_at_iso(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {}

        iso_str = "2026-01-15T09:00:00"
        success = handler._apply_result_to_graph(graph, "n1", "test", {
            "updated": True, "measured_at": iso_str
        })

        assert success is True
        assert graph.entity_graph.nodes["n1"]["last_updated"] is not None

    def test_apply_last_updated_default_to_now(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {}

        success = handler._apply_result_to_graph(graph, "n1", "test", {
            "updated": True, "node_value": "test"
        })

        assert success is True
        assert "last_updated" in graph.entity_graph.nodes["n1"]

    def test_reject_when_updated_false(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"value": "old"}

        success = handler._apply_result_to_graph(graph, "n1", "test", {
            "updated": False, "reason": "No data"
        })

        assert success is False
        assert graph.entity_graph.nodes["n1"]["value"] == "old"

    def test_accept_updated_missing_for_time_decay(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"confidence": 1.0}

        # Time decay doesn't need "updated" flag
        success = handler._apply_result_to_graph(graph, "n1", "time_decay", {
            "new_confidence": 0.8
        })

        assert success is True

    def test_invalid_status_defaults_to_one(self):
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"status": 0}

        success = handler._apply_result_to_graph(graph, "n1", "test", {
            "updated": True, "node_status": 5  # Invalid: not 0, 1, or 2
        })

        assert success is True
        assert graph.entity_graph.nodes["n1"]["status"] == 1


# ============================================
# _execute_code Tests
# ============================================

@pytest.mark.unit
class TestExecuteCode:
    """Test code execution in sandbox environment"""

    def test_execute_simple_result_assignment(self):
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"value": "old"}
        handler = ConcreteTestHandler(graph)
        # Override get_exec_globals for this test
        handler._test_exec_globals = {"result": {}, "sandbox": Mock()}

        code = 'result["updated"] = True\nresult["node_value"] = "new_value"'
        success, result = handler._execute_code(
            code, "patient_1", graph, "n1", "test"
        )

        assert success is True
        assert result["node_value"] == "new_value"
        assert graph.entity_graph.nodes["n1"]["value"] == "new_value"

    def test_execute_with_syntax_error(self):
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {}
        handler = ConcreteTestHandler(graph)

        code = 'invalid python {{{'
        success, result = handler._execute_code(
            code, "patient_1", graph, "n1", "test"
        )

        assert success is False
        assert "error" in result

    def test_execute_code_sets_result_variables(self):
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {}
        handler = ConcreteTestHandler(graph)

        code = '''result["new_confidence"] = 0.5
result["updated"] = True'''
        success, result = handler._execute_code(
            code, "patient_1", graph, "n1", "time_decay"
        )

        assert success is True
        assert result["new_confidence"] == 0.5


# ============================================
# Template Method (update_node) Tests
# ============================================

@pytest.mark.unit
class TestUpdateNodeTemplate:
    """Test the template method orchestration"""

    def test_pre_execute_hook_none_skips_node(self):
        """pre_execute_hook returning None should skip the node"""
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"type": "test", "name": "test"}

        def skip_hook(node_id, node_data):
            return None

        handler.pre_execute_hook = skip_hook

        success = handler.update_node(graph, "n1", "patient_1", {"type": "test"})
        assert success is True  # Skipped, not failed

    def test_update_node_calls_hooks_in_order(self):
        """Verify hook call order: pre -> format_prompt -> execute -> verify -> post"""
        handler = _make_handler()
        graph = _make_mock_graph()
        graph.entity_graph.nodes["n1"] = {"type": "test", "name": "test"}

        calls = []

        original_pre = handler.pre_execute_hook
        def track_pre(node_id, node_data):
            calls.append("pre")
            return original_pre(node_id, node_data)
        handler.pre_execute_hook = track_pre

        original_format = handler.format_prompt
        def track_format(node_id, node_data, patient_id):
            calls.append("format_prompt")
            return original_format(node_id, node_data, patient_id)
        handler.format_prompt = track_format

        original_verify = handler.verify_result
        def track_verify(result, node_data):
            calls.append("verify")
            return original_verify(result, node_data)
        handler.verify_result = track_verify

        original_post = handler.post_execute_hook
        def track_post(*args, **kwargs):
            calls.append("post")
            return original_post(*args, **kwargs)
        handler.post_execute_hook = track_post

        # Mock _generate_and_execute_code to avoid LLM call
        handler._generate_and_execute_code = Mock(return_value=(True, {"updated": True}))

        handler.update_node(graph, "n1", "patient_1", {"type": "test"})

        assert calls == ["pre", "format_prompt", "verify", "post"]

    def test_update_node_stores_patient_id(self):
        """update_node should store patient_id for subclass use"""
        handler = _make_handler()
        handler._generate_and_execute_code = Mock(return_value=(True, {"updated": True}))

        handler.update_node(Mock(), "n1", "patient_123", {"type": "test"})
        assert handler._current_patient_id == "patient_123"

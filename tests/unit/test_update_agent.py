"""
Unit Tests for Update Agent

Tests for:
- NodeTypeMatcher: Node type classification

TimeDecayExecutor tests have been moved to tests/unit/test_time_decay_handler.py
(now testing TimeDecayUpdateHandler with LLM-based decay).

Run with: uv run pytest tests/unit/test_update_agent.py -v
"""

import pytest

from backend.services.node_type_matcher import NodeTypeMatcher


# ============================================
# NodeTypeMatcher Tests
# ============================================

@pytest.mark.unit
class TestNodeTypeMatcher:
    """Test node type classification"""

    def test_classify_metric_by_type_field(self):
        """Test metric node detection via type field"""
        node_data = {"type": "health_metric", "metric_name": "Blood Pressure"}
        node_type, metric_name = NodeTypeMatcher.classify_node(node_data)
        assert node_type == "metric"
        assert metric_name == "Blood Pressure"

    def test_classify_metric_by_metric_name_field(self):
        """Test metric node detection via metric_name field"""
        node_data = {"name": "血压", "metric_name": "Blood Pressure"}
        node_type, metric_name = NodeTypeMatcher.classify_node(node_data)
        assert node_type == "metric"
        assert metric_name == "Blood Pressure"

    def test_classify_symptom_by_type_field(self):
        """Test symptom node detection via type field"""
        node_data = {"type": "symptom", "name": "头痛"}
        node_type, metric_name = NodeTypeMatcher.classify_node(node_data)
        assert node_type == "symptom"
        assert metric_name is None

    def test_classify_symptom_by_keyword(self):
        """Test symptom node detection via keyword matching"""
        node_data = {"name": "头痛", "value": "持续 3 天"}
        node_type, metric_name = NodeTypeMatcher.classify_node(node_data)
        assert node_type == "symptom"
        assert metric_name is None

    def test_classify_metric_by_name_keyword(self):
        """Test metric node detection via name keyword"""
        node_data = {"name": "Blood Pressure", "value": "145/92"}
        node_type, metric_name = NodeTypeMatcher.classify_node(node_data)
        assert node_type == "metric"
        assert metric_name == "Blood Pressure"

    def test_classify_time_decay_only(self):
        """Test nodes that only need time decay"""
        node_data = {"name": "年龄", "value": "55", "type": "demographic"}
        node_type, metric_name = NodeTypeMatcher.classify_node(node_data)
        assert node_type == "time_decay"
        assert metric_name is None

    def test_classify_english_symptom_keywords(self):
        """Test English symptom keyword matching"""
        node_data = {"name": "Headache", "value": "severe"}
        node_type, metric_name = NodeTypeMatcher.classify_node(node_data)
        assert node_type == "symptom"

    def test_classify_english_metric_keywords(self):
        """Test English metric keyword matching"""
        node_data = {"name": "Heart Rate", "value": "72"}
        node_type, metric_name = NodeTypeMatcher.classify_node(node_data)
        assert node_type == "metric"
        assert metric_name == "Heart Rate"

    def test_is_metric_node_helper(self):
        """Test is_metric_node helper method"""
        assert NodeTypeMatcher.is_metric_node({"type": "health_metric"}) is True
        assert NodeTypeMatcher.is_metric_node({"name": "血压"}) is True
        assert NodeTypeMatcher.is_metric_node({"name": "头痛"}) is False

    def test_is_symptom_node_helper(self):
        """Test is_symptom_node helper method"""
        assert NodeTypeMatcher.is_symptom_node({"type": "symptom"}) is True
        assert NodeTypeMatcher.is_symptom_node({"name": "头痛"}) is True
        assert NodeTypeMatcher.is_symptom_node({"name": "血压"}) is False

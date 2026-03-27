"""
Unit Tests for HandlerRegistry

Tests handler matching priority and registry creation.
No LLM API calls.

Run with: uv run pytest tests/unit/test_handler_registry.py -v
"""

import pytest
from unittest.mock import Mock

from backend.services.update_agents.registry import HandlerRegistry
from backend.services.update_agents.base import BaseUpdateAgent
from backend.services.update_agents.time_decay_handler import TimeDecayUpdateHandler


# ============================================
# Stub Handlers for Testing
# ============================================

class StubHighPriorityHandler(BaseUpdateAgent):
    """High priority handler - matches only specific nodes."""

    @property
    def handler_name(self) -> str:
        return "high_priority"

    def match_node(self, node_data):
        return node_data.get("priority") == "high"

    def format_prompt(self, node_id, node_data, patient_id):
        return "high priority prompt"

    def get_exec_globals(self, node_id, node_data, patient_id):
        return {"result": {}}


class StubLowPriorityHandler(BaseUpdateAgent):
    """Low priority handler - matches everything."""

    @property
    def handler_name(self) -> str:
        return "low_priority"

    def match_node(self, node_data):
        return True

    def format_prompt(self, node_id, node_data, patient_id):
        return "low priority prompt"

    def get_exec_globals(self, node_id, node_data, patient_id):
        return {"result": {}}


# ============================================
# _resolve_class Tests
# ============================================

@pytest.mark.unit
class TestResolveClass:

    def test_resolve_class_object(self):
        """Resolving an actual class object returns it directly."""
        cls = HandlerRegistry._resolve_class(TimeDecayUpdateHandler)
        assert cls is TimeDecayUpdateHandler

    def test_resolve_import_path(self):
        """Resolving a valid import path string."""
        cls = HandlerRegistry._resolve_class(
            "backend.services.update_agents.time_decay_handler.TimeDecayUpdateHandler"
        )
        assert cls is TimeDecayUpdateHandler

    def test_resolve_invalid_path(self):
        """Resolving an invalid import path returns None."""
        cls = HandlerRegistry._resolve_class("nonexistent.module.ClassName")
        assert cls is None

    def test_resolve_none(self):
        cls = HandlerRegistry._resolve_class(None)
        assert cls is None


# ============================================
# find_handler Tests
# ============================================

@pytest.mark.unit
class TestFindHandler:

    def test_first_match_wins(self):
        """First handler in list whose match_node returns True is selected."""
        high = StubHighPriorityHandler(Mock())
        low = StubLowPriorityHandler(Mock())
        handlers = [high, low]

        registry = HandlerRegistry(handler_classes=[])
        handler, name = registry.find_handler({"priority": "high"}, handlers)

        assert handler is high
        assert name == "high_priority"

    def test_fallback_to_low_priority(self):
        """If no high-priority handler matches, low priority (fallback) is used."""
        high = StubHighPriorityHandler(Mock())
        low = StubLowPriorityHandler(Mock())
        handlers = [high, low]

        registry = HandlerRegistry(handler_classes=[])
        handler, name = registry.find_handler({"priority": "low"}, handlers)

        assert handler is low
        assert name == "low_priority"

    def test_time_decay_fallback(self):
        """TimeDecayUpdateHandler matches all nodes (fallback)."""
        decay_handler = TimeDecayUpdateHandler(Mock())
        registry = HandlerRegistry(handler_classes=[])
        handler, name = registry.find_handler(
            {"name": "random_node", "type": "unknown"},
            [decay_handler],
        )

        assert handler is decay_handler
        assert name == "time_decay"

    def test_empty_handlers_returns_unmatched(self):
        """No handlers means no match."""
        registry = HandlerRegistry(handler_classes=[])
        handler, name = registry.find_handler({}, [])

        assert handler is None
        assert name == "unmatched"


# ============================================
# create_handlers Tests
# ============================================

@pytest.mark.unit
class TestCreateHandlers:

    def test_create_from_classes(self):
        """Create handlers from class objects."""
        mock_db = Mock()
        registry = HandlerRegistry(handler_classes=[
            StubHighPriorityHandler,
            StubLowPriorityHandler,
        ])
        handlers = registry.create_handlers(mock_db)

        assert len(handlers) == 2
        assert isinstance(handlers[0], StubHighPriorityHandler)
        assert isinstance(handlers[1], StubLowPriorityHandler)

    def test_create_from_import_paths(self):
        """Create handlers from import path strings."""
        mock_db = Mock()
        registry = HandlerRegistry(handler_classes=[
            "backend.services.update_agents.time_decay_handler.TimeDecayUpdateHandler",
        ])
        handlers = registry.create_handlers(mock_db)

        assert len(handlers) == 1
        assert isinstance(handlers[0], TimeDecayUpdateHandler)

    def test_create_skips_invalid_classes(self):
        """Invalid class references are skipped with a warning."""
        mock_db = Mock()
        registry = HandlerRegistry(handler_classes=[
            "nonexistent.module.BadHandler",
        ])
        handlers = registry.create_handlers(mock_db)

        assert len(handlers) == 0

    def test_default_handler_classes(self):
        """Default handler classes are defined."""
        registry = HandlerRegistry()
        # Default includes metric, symptom, time_decay paths
        assert len(registry._handler_classes) == 3

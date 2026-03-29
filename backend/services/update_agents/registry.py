"""
Handler Registry - Ordered registry of update handlers.

For each node, the first handler whose match_node() returns True
is used to process that node.
"""

import logging
from typing import Dict, Any, List, Optional, Tuple, Type, Callable

from drhyper.utils.logging import get_logger

logger = get_logger(__name__)


class HandlerRegistry:
    """
    Ordered registry of update handlers.

    Default order: MetricUpdateHandler > SymptomUpdateHandler > TimeDecayUpdateHandler
    TimeDecayUpdateHandler matches all nodes (fallback).
    """

    DEFAULT_HANDLER_CLASSES: List[str] = [
        "backend.services.update_agents.metric_handler.MetricUpdateHandler",
        "backend.services.update_agents.symptom_handler.SymptomUpdateHandler",
        "backend.services.update_agents.time_decay_handler.TimeDecayUpdateHandler",
    ]

    def __init__(self, handler_classes: Optional[List] = None):
        """
        Args:
            handler_classes: List of handler classes or import paths.
                             If None, uses DEFAULT_HANDLER_CLASSES.
        """
        self._handler_classes = handler_classes or self.DEFAULT_HANDLER_CLASSES

    def create_handlers(self, session_factory: Callable, config_path=None) -> list:
        """Instantiate all handlers with the given session factory."""
        handlers = []
        for cls_ref in self._handler_classes:
            handler_cls = self._resolve_class(cls_ref)
            if handler_cls:
                handlers.append(handler_cls(session_factory, config_path))
            else:
                logger.warning(f"Could not resolve handler class: {cls_ref}")
        return handlers

    def find_handler(
        self,
        node_data: Dict[str, Any],
        handlers: list,
    ) -> Tuple[Optional[object], str]:
        """
        Find the first handler that matches the node.

        Returns (handler, handler_name) or (None, "unmatched").
        """
        for handler in handlers:
            if handler.match_node(node_data):
                return handler, handler.handler_name
        return None, "unmatched"

    @staticmethod
    def _resolve_class(cls_ref):
        """Resolve a class reference (class object or import path string)."""
        if isinstance(cls_ref, type):
            return cls_ref

        if isinstance(cls_ref, str):
            try:
                parts = cls_ref.rsplit(".", 1)
                module_path, class_name = parts[0], parts[1]
                import importlib
                module = importlib.import_module(module_path)
                return getattr(module, class_name)
            except (ImportError, AttributeError, ValueError):
                return None

        return None

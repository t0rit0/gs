"""
Update Agent - Facade for backward compatibility.

Delegates to the handler registry and individual handlers.
Maintains the exact same public API as the original UpdateAgent.

Usage:
    agent = UpdateAgent(session_factory)
    stats = agent.update_all_nodes(entity_graph, patient_id)
    # or for parallel execution:
    stats = await agent.update_all_nodes_async(entity_graph, patient_id)
"""

import asyncio
from collections.abc import Callable

from sqlalchemy.orm import Session

from backend.config.config_manager import get_config
from backend.services.update_agents.base import BaseUpdateAgent
from backend.services.update_agents.registry import HandlerRegistry
from drhyper.utils.logging import get_logger

logger = get_logger(__name__)


class UpdateAgent:
    """
    Facade for backward compatibility.

    Delegates to handler registry for node updates.
    Public API is identical to the original UpdateAgent.
    """

    def __init__(self, session_factory: Callable[[], Session], config_path: str | None = None):
        self.db = None
        self.config = get_config(config_path)
        self._registry = HandlerRegistry()
        self._handlers: list[BaseUpdateAgent] = self._registry.create_handlers(
            session_factory, config_path
        )
        self._current_patient_id: str | None = None
        logger.info(f"UpdateAgent facade initialized with {len(self._handlers)} handlers")

    def update_all_nodes(
        self,
        entity_graph,
        patient_id: str,
    ) -> dict[str, int]:
        """
        Update all nodes in EntityGraph.

        Returns dict with:
        - metric_updated: Number of metric nodes updated
        - symptom_updated: Number of symptom nodes updated
        - time_decay_applied: Number of nodes with time decay applied
        """
        stats = {
            "metric_updated": 0,
            "symptom_updated": 0,
            "time_decay_applied": 0,
        }

        self._current_patient_id = patient_id
        logger.info(f"[SYNC] Starting update for {entity_graph.entity_graph.number_of_nodes()} nodes")

        for node_id, node_data in entity_graph.entity_graph.nodes(data=True):
            # Skip preset nodes — they already have DB values from init
            if node_data.get("source") == "preset":
                stats["time_decay_applied"] += 1
                continue

            handler, handler_name = self._registry.find_handler(node_data, self._handlers)

            if handler:
                success = handler.update_node(
                    entity_graph, node_id, patient_id, node_data
                )

                if handler_name == "metric" and success:
                    stats["metric_updated"] += 1
                elif handler_name == "symptom" and success:
                    stats["symptom_updated"] += 1

            # Time decay is always applied (TimeDecayUpdateHandler is the fallback)
            stats["time_decay_applied"] += 1

        logger.info(
            f"Update complete: {stats['metric_updated']} metrics, "
            f"{stats['symptom_updated']} symptoms, "
            f"{stats['time_decay_applied']} time decay applied"
        )

        return stats

    async def update_all_nodes_async(
        self,
        entity_graph,
        patient_id: str,
        max_concurrency: int = 5,
    ) -> dict[str, int]:
        """
        Update all nodes in EntityGraph using async parallel execution.

        Returns same stats dict as update_all_nodes.
        """
        stats = {
            "metric_updated": 0,
            "symptom_updated": 0,
            "time_decay_applied": 0,
        }

        self._current_patient_id = patient_id
        logger.info(f"[ASYNC] Starting parallel update for {entity_graph.entity_graph.number_of_nodes()} nodes")

        semaphore = asyncio.Semaphore(max_concurrency)

        # Pre-classify all nodes
        node_info = []
        for node_id, node_data in entity_graph.entity_graph.nodes(data=True):
            # Skip preset nodes — they already have DB values from init
            if node_data.get("source") == "preset":
                continue

            handler, handler_name = self._registry.find_handler(node_data, self._handlers)
            node_info.append((node_id, node_data, handler, handler_name))

        # Execute in parallel
        async def update_single(node_id, node_data, handler, handler_name):
            async with semaphore:
                try:
                    if handler:
                        success = await asyncio.to_thread(
                            handler.update_node,
                            entity_graph, node_id, patient_id, node_data,
                        )
                    else:
                        success = False
                    return (node_id, success, handler_name)
                except Exception as e:
                    logger.error(f"[ASYNC] Error updating node {node_id}: {e}")
                    return (node_id, False, handler_name)

        tasks = [
            update_single(node_id, node_data, handler, handler_name)
            for node_id, node_data, handler, handler_name in node_info
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, Exception):
                continue
            node_id, success, handler_name = result
            if handler_name == "metric" and success:
                stats["metric_updated"] += 1
            elif handler_name == "symptom" and success:
                stats["symptom_updated"] += 1
            stats["time_decay_applied"] += 1

        logger.info(
            f"[ASYNC] Update complete: {stats['metric_updated']} metrics, "
            f"{stats['symptom_updated']} symptoms, "
            f"{stats['time_decay_applied']} time decay applied"
        )

        return stats

    # ---- Backward compatibility proxies ----

    def _normalize_metric_name(self, node_name: str):
        """Proxy to MetricUpdateHandler for backward compatibility."""
        metric_handler = self._find_handler_by_name("metric")
        if metric_handler:
            return metric_handler._normalize_metric_name(node_name)
        raise RuntimeError("MetricUpdateHandler not found")

    def _apply_result_to_graph(self, entity_graph, node_id, node_type, result):
        """Proxy for backward compatibility."""
        if self._handlers:
            return self._handlers[0]._apply_result_to_graph(entity_graph, node_id, node_type, result)
        raise RuntimeError("No handlers available")

    def _validate_code(self, code: str, node_id: str):
        """Proxy for backward compatibility."""
        # Use any handler's _validate_code (they all inherit from BaseUpdateAgent)
        if self._handlers:
            return self._handlers[0]._validate_code(code, node_id)
        raise RuntimeError("No handlers available")

    def _extract_code(self, response_content: str):
        """Proxy for backward compatibility."""
        if self._handlers:
            return self._handlers[0]._extract_code(response_content)
        raise RuntimeError("No handlers available")

    def _update_metric_node(self, entity_graph, node_id, metric_name, patient_id):
        """Proxy for backward compatibility."""
        metric_handler = self._find_handler_by_name("metric")
        if metric_handler:
            node_data = entity_graph.entity_graph.nodes[node_id]
            return metric_handler.update_node(entity_graph, node_id, patient_id, node_data)
        return False

    def _update_symptom_node(self, entity_graph, node_id, patient_id):
        """Proxy for backward compatibility."""
        symptom_handler = self._find_handler_by_name("symptom")
        if symptom_handler:
            node_data = entity_graph.entity_graph.nodes[node_id]
            return symptom_handler.update_node(entity_graph, node_id, patient_id, node_data)
        return False

    def _apply_time_decay(self, entity_graph, node_id, node_type):
        """Proxy for backward compatibility."""
        decay_handler = self._find_handler_by_name("time_decay")
        if decay_handler:
            node_data = entity_graph.entity_graph.nodes[node_id]
            return decay_handler.update_node(entity_graph, node_id, "system", node_data)
        return False

    def _find_handler_by_name(self, name: str) -> BaseUpdateAgent | None:
        """Find handler by name."""
        for handler in self._handlers:
            if handler.handler_name == name:
                return handler
        return None

    def __repr__(self):
        return f"UpdateAgent(handlers={len(self._handlers)})"

"""
Time Decay Update Handler - LLM-based confidence decay for all nodes.

Replaces the hardcoded TimeDecayExecutor with LLM-generated code.
Uses the existing update_agent_time_decay.txt prompt template.

Key differences from metric/symptom handlers:
- match_node() always returns True (fallback handler, all nodes need decay)
- No database access in exec_globals (pure calculation)
- pre_execute_hook skips nodes without timestamps
- verify_result checks confidence is in valid range [0.1, current_confidence]
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime

from backend.services.node_type_matcher import NodeTypeMatcher
from drhyper.utils.logging import get_logger

from backend.services.update_agents.base import BaseUpdateAgent

logger = get_logger(__name__)


class TimeDecayUpdateHandler(BaseUpdateAgent):
    """
    Handles time-based confidence decay using LLM-generated code.

    Applies to ALL nodes as a fallback handler (placed last in registry).
    """

    CONFIDENCE_FLOOR = 0.1

    @property
    def handler_name(self) -> str:
        return "time_decay"

    def match_node(self, node_data: Dict[str, Any]) -> bool:
        """Always matches - every node gets time decay applied."""
        return True

    def pre_execute_hook(
        self,
        node_id: str,
        node_data: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Skip nodes without a valid timestamp (can't compute decay)."""
        last_updated = node_data.get("last_updated")
        if not last_updated:
            logger.debug(f"[time_decay] Skipping node {node_id}: no timestamp")
            return None
        return node_data

    def format_prompt(
        self,
        node_id: str,
        node_data: Dict[str, Any],
        patient_id: str,
    ) -> str:
        """Format prompt with temporal data for decay calculation."""
        last_updated = node_data.get("last_updated")
        if isinstance(last_updated, datetime):
            last_updated_str = last_updated.isoformat()
        elif isinstance(last_updated, str):
            last_updated_str = last_updated
        else:
            last_updated_str = "Unknown"

        node_type_str, _ = NodeTypeMatcher.classify_node(node_data)

        template = self._load_template("time_decay")
        return template.format(
            node_id=node_id,
            node_type=node_type_str,
            node_name=node_data.get("name", ""),
            last_updated=last_updated_str,
            current_confidence=node_data.get("confidence", 1.0),
        )

    def get_exec_globals(
        self,
        node_id: str,
        node_data: Dict[str, Any],
        patient_id: str,
    ) -> Dict[str, Any]:
        """
        Execution environment for time decay.

        No database access needed - pure calculation.
        Injects temporal variables for decay computation.
        """
        last_updated = node_data.get("last_updated")
        if isinstance(last_updated, str):
            try:
                last_updated = datetime.fromisoformat(last_updated)
            except (ValueError, TypeError):
                last_updated = None

        node_type_str, _ = NodeTypeMatcher.classify_node(node_data)

        return {
            "patient_id": patient_id,
            "node_id": node_id,
            "node_name": node_data.get("name", ""),
            "node_type": node_type_str,
            "last_updated": last_updated,
            "current_confidence": node_data.get("confidence", 1.0),
            "datetime": datetime,
            "result": {},
        }

    def verify_result(
        self,
        result: Dict[str, Any],
        node_data: Dict[str, Any],
    ) -> bool:
        """
        Verify new_confidence is within valid range.

        Rules:
        - Must be a number
        - Must be >= CONFIDENCE_FLOOR (0.1)
        - Must be <= current_confidence (decay only decreases)
        """
        new_confidence = result.get("new_confidence")
        if new_confidence is None:
            return False

        if not isinstance(new_confidence, (int, float)):
            logger.warning(f"[time_decay] new_confidence is not numeric: {new_confidence}")
            return False

        current_confidence = node_data.get("confidence", 1.0)

        if new_confidence > current_confidence:
            logger.warning(
                f"[time_decay] new_confidence {new_confidence} > current {current_confidence}, "
                f"decay should not increase confidence"
            )
            return False

        if new_confidence < self.CONFIDENCE_FLOOR:
            logger.warning(
                f"[time_decay] new_confidence {new_confidence} < floor {self.CONFIDENCE_FLOOR}"
            )
            return False

        return True

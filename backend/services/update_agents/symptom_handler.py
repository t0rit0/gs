"""
Symptom Update Handler - LLM-based symptom node updates.

Handles nodes classified as symptoms (headache, fever, etc.).
Uses patient_crud.get_symptoms() to query patient symptom records.

Key features:
- Case-insensitive symptom name matching
- Status mapping (active -> 2, resolved -> 0)
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime

from sqlalchemy.orm import Session

from backend.services.node_type_matcher import NodeTypeMatcher
from backend.services.metric_crud import MetricCRUD
from backend.database.crud import patient_crud
from drhyper.utils.logging import get_logger

from backend.services.update_agents.base import BaseUpdateAgent

logger = get_logger(__name__)


class SymptomUpdateHandler(BaseUpdateAgent):
    """Handles symptom node updates using LLM-generated code."""

    @property
    def handler_name(self) -> str:
        return "symptom"

    def match_node(self, node_data: Dict[str, Any]) -> bool:
        return NodeTypeMatcher.is_symptom_node(node_data)

    def format_prompt(
        self,
        node_id: str,
        node_data: Dict[str, Any],
        patient_id: str,
    ) -> str:
        """Format prompt with symptom node info."""
        template = self._load_template("symptom")
        return template.format(
            node_id=node_id,
            node_name=node_data.get("name", ""),
            current_status=node_data.get("status", 0),
            current_value=node_data.get("value", ""),
        )

    def get_exec_globals(
        self,
        node_id: str,
        node_data: Dict[str, Any],
        patient_id: str,
    ) -> Dict[str, Any]:
        """Inject database dependencies for symptom queries."""
        return {
            "patient_id": patient_id,
            "sandbox": self.db,
            "MetricCRUD": MetricCRUD,
            "patient_crud": patient_crud,
            "node_id": node_id,
            "datetime": datetime,
            "result": {},
        }

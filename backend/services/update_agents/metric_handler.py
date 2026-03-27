"""
Metric Update Handler - LLM-based health metric node updates.

Handles nodes classified as health metrics (blood pressure, glucose, etc.).
Uses MetricCRUD to query latest database records.

Key features:
- Node name normalization via NODE_TO_METRIC_MAPPING
- Abstract node detection and skipping
- Dynamic metadata injection into prompts
"""

import re
import logging
from typing import Dict, Any, Optional, Tuple
from datetime import datetime

from sqlalchemy.orm import Session

from backend.services.node_type_matcher import NodeTypeMatcher
from backend.services.metric_crud import MetricCRUD
from backend.database.crud import patient_crud
from drhyper.utils.logging import get_logger

from backend.services.update_agents.base import BaseUpdateAgent

logger = get_logger(__name__)


# Map DrHyper entity node names to database metric names
NODE_TO_METRIC_MAPPING = {
    "systolic blood pressure": "Systolic BP",
    "systolic": "Systolic BP",
    "systolic bp": "Systolic BP",
    "systolic blood pressure value": "Systolic BP",
    "diastolic blood pressure": "Diastolic BP",
    "diastolic": "Diastolic BP",
    "diastolic bp": "Diastolic BP",
    "diastolic blood pressure value": "Diastolic BP",
    "blood pressure": "Blood Pressure",
    "bp": "Blood Pressure",
    "blood pressure value": "Blood Pressure",
    "blood pressure values": "Blood Pressure",
    "blood pressure readings": "Blood Pressure",
    "heart rate": "Heart Rate",
    "hr": "Heart Rate",
    "pulse": "Heart Rate",
    "pulse rate": "Heart Rate",
    "glucose": "Glucose",
    "blood glucose": "Glucose",
    "blood sugar": "Glucose",
    "fasting glucose": "Glucose",
    "fasting blood glucose": "Glucose",
    "weight": "Weight",
    "body weight": "Weight",
    "patient weight": "Weight",
    "bmi": "BMI",
    "body mass index": "BMI",
    "total cholesterol": "Total Cholesterol",
    "cholesterol": "Total Cholesterol",
    "ldl": "LDL Cholesterol",
    "ldl cholesterol": "LDL Cholesterol",
    "hdl": "HDL Cholesterol",
    "hdl cholesterol": "HDL Cholesterol",
    "triglycerides": "Triglycerides",
    "hba1c": "HbA1c",
    "glycated hemoglobin": "HbA1c",
    "creatinine": "Creatinine",
    "egfr": "eGFR",
    "estimated gfr": "eGFR",
    "tsh": "TSH",
    "thyroid stimulating hormone": "TSH",
}

# Abstract node patterns (no direct database records)
ABSTRACT_NODE_PATTERNS = [
    r"number of.*readings",
    r"time period of.*measurements",
    r"count of.*",
    r"frequency of.*",
    r"duration of.*",
    r"trend of.*",
    r"pattern of.*",
    r"current medications.*",
    r"medication compliance",
    r"lifestyle factors",
    r"risk factors",
]


class MetricUpdateHandler(BaseUpdateAgent):
    """Handles health metric node updates using LLM-generated code."""

    @property
    def handler_name(self) -> str:
        return "metric"

    def match_node(self, node_data: Dict[str, Any]) -> bool:
        return NodeTypeMatcher.is_metric_node(node_data)

    def pre_execute_hook(
        self,
        node_id: str,
        node_data: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Normalize metric name and skip abstract nodes."""
        metric_name = node_data.get("name", "")
        normalized_name, is_abstract = self._normalize_metric_name(metric_name)

        if is_abstract:
            logger.info(f"[metric] Skipping abstract node: {metric_name} -> {normalized_name}")
            node_data["value"] = f"[Abstract: {metric_name}]"
            node_data["last_updated"] = datetime.now()
            return None  # Skip

        node_data["_normalized_metric_name"] = normalized_name
        return node_data

    def format_prompt(
        self,
        node_id: str,
        node_data: Dict[str, Any],
        patient_id: str,
    ) -> str:
        """Format prompt with node info and database metadata."""
        normalized = node_data.get("_normalized_metric_name", node_data.get("name", ""))
        metric_metadata = MetricCRUD.get_metric_metadata(self.db, patient_id, normalized)
        metadata_text = self._format_metadata_for_prompt(metric_metadata)

        template = self._load_template("metric")
        return template.format(
            node_id=node_id,
            node_name=node_data.get("name", ""),
            metric_name=normalized,
            current_value=node_data.get("value", ""),
            metric_metadata=metadata_text,
        )

    def get_exec_globals(
        self,
        node_id: str,
        node_data: Dict[str, Any],
        patient_id: str,
    ) -> Dict[str, Any]:
        """Inject database dependencies for metric queries."""
        return {
            "patient_id": patient_id,
            "sandbox": self.db,
            "MetricCRUD": MetricCRUD,
            "patient_crud": patient_crud,
            "node_id": node_id,
            "datetime": datetime,
            "result": {},
        }

    def verify_result(
        self,
        result: Dict[str, Any],
        node_data: Dict[str, Any],
    ) -> bool:
        """Verify metric update result has valid value."""
        if not result.get("updated"):
            return False
        value = result.get("node_value", "")
        return bool(value and str(value).strip())

    def _normalize_metric_name(self, node_name: str) -> Tuple[str, bool]:
        """
        Normalize DrHyper node name to database metric name.

        Returns (normalized_name, is_abstract).
        """
        node_name_lower = node_name.lower().strip()

        # Direct mapping
        if node_name_lower in NODE_TO_METRIC_MAPPING:
            return NODE_TO_METRIC_MAPPING[node_name_lower], False

        # Abstract node patterns
        for pattern in ABSTRACT_NODE_PATTERNS:
            if re.match(pattern, node_name_lower, re.IGNORECASE):
                return node_name, True

        # Fuzzy matching with available metrics
        try:
            metadata = MetricCRUD.get_metric_metadata(self.db, self._current_patient_id)
            if metadata.get("available"):
                available_metrics = metadata.get("unique_metrics", [])
                for metric in available_metrics:
                    metric_lower = metric.lower()
                    if metric_lower in node_name_lower or node_name_lower in metric_lower:
                        return metric, False
                    node_words = set(node_name_lower.split())
                    metric_words = set(metric_lower.split())
                    if len(node_words & metric_words) >= 2:
                        return metric, False
        except Exception as e:
            logger.debug(f"Error during fuzzy matching: {e}")

        return node_name, False

    def _format_metadata_for_prompt(self, metadata: Dict[str, Any]) -> str:
        """Format metric metadata for inclusion in prompt."""
        if not metadata.get("available"):
            return "No metric records available for this patient."

        lines = [
            f"- Record count: {metadata['record_count']} records",
            f"- Date range: {metadata['date_range']['earliest']} to {metadata['date_range']['latest']}",
            f"- Available fields: {', '.join(metadata['available_fields'])}",
            f"- Value types: {', '.join(metadata['value_types'])}",
        ]
        if metadata.get('unique_metrics'):
            lines.append(f"- Available metrics: {', '.join(metadata['unique_metrics'][:5])}")
        return "\n".join(lines)

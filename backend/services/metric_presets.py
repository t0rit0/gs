"""
Metric Preset Nodes — Template-based direct metric data injection.

Replaces UpdateAgent LLM code generation during EntityGraph initialization.
Each preset is a pure Python function that queries the DB and returns node_data.

Key design:
- Built-in preset functions for all known metric types (no LLM needed)
- YAML-generated presets for new metric types (via PresetGeneratorAgent)
- Generic fallback for unknown metrics using _single_value_latest pattern
- 3-tier precedence: built-in > YAML > generic fallback
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from backend.services.metric_crud import MetricCRUD
from drhyper.utils.logging import get_logger

logger = get_logger(__name__)

# --- Preset function signature ---
PresetFunc = Callable[
    [Session, str, str, str, str],
    dict[str, Any] | None,
]

# Built-in metric names that never need YAML/agent generation
BUILTIN_METRIC_NAMES = frozenset({
    "Blood Pressure",
    "Systolic BP",
    "Diastolic BP",
    "Heart Rate",
    "Weight",
    "BMI",
    "Body Temperature",
    "Glucose",
    "Blood Glucose",
    "HbA1c",
    "Creatinine",
    "eGFR",
    "Total Cholesterol",
    "LDL Cholesterol",
    "HDL Cholesterol",
    "Triglycerides",
    "TSH",
})


class MetricPresetRegistry:
    """
    Registry of metric preset functions.

    Each metric type maps to a list of (preset_suffix, preset_func) tuples.
    Precedence: built-in presets > YAML presets > generic fallback.
    """

    def __init__(self):
        self._registry: dict[str, list[tuple[str, PresetFunc]]] = {}
        self._yaml_presets: dict[str, list[tuple[str, PresetFunc]]] = {}
        self._fallback_cache: dict[str, PresetFunc] = {}
        self._register_builtin_presets()
        self._load_yaml_presets()

    def _register_builtin_presets(self) -> None:
        """Register all known metric type presets."""
        builtin: dict[str, list[tuple[str, PresetFunc]]] = {
            "Blood Pressure": [("latest", _bp_latest)],
            "Systolic BP": [("latest", _systolic_latest)],
            "Diastolic BP": [("latest", _diastolic_latest)],
            "Heart Rate": [("latest", _single_value_latest)],
            "Weight": [("latest", _single_value_latest)],
            "BMI": [("latest", _single_value_latest)],
            "Body Temperature": [("latest", _single_value_latest)],
            "Glucose": [("latest", _single_value_latest)],
            "Blood Glucose": [("latest", _single_value_latest)],
            "HbA1c": [("latest", _quarterly_latest)],
            "Creatinine": [("latest", _single_value_latest)],
            "eGFR": [("latest", _single_value_latest)],
            "Total Cholesterol": [("latest", _single_value_latest)],
            "LDL Cholesterol": [("latest", _single_value_latest)],
            "HDL Cholesterol": [("latest", _single_value_latest)],
            "Triglycerides": [("latest", _single_value_latest)],
            "TSH": [("latest", _single_value_latest)],
        }
        self._registry = builtin

    def _load_yaml_presets(self) -> None:
        """Load presets from metric_presets.yaml."""
        try:
            from backend.services.preset_func_factory import (
                create_preset_funcs_from_yaml,
            )
            from backend.services.preset_yaml_loader import load_yaml_presets

            yaml_configs = load_yaml_presets()
            for metric_name, dimensions in yaml_configs.items():
                # Skip metrics that already have built-in presets
                if metric_name in self._registry:
                    continue
                self._yaml_presets[metric_name] = create_preset_funcs_from_yaml(
                    metric_name, dimensions
                )
            if self._yaml_presets:
                logger.info(f"Loaded {len(self._yaml_presets)} YAML metric presets")
        except Exception as e:
            logger.warning(f"Failed to load YAML presets: {e}")

    def get_presets(self, metric_name: str) -> list[tuple[str, PresetFunc]]:
        """
        Get preset functions for a metric name.

        Returns list of (preset_suffix, preset_func) tuples.
        Precedence: built-in > YAML > generic fallback.
        """
        # Priority 1: Built-in presets
        if metric_name in self._registry:
            return self._registry[metric_name]

        # Priority 2: YAML-generated presets
        if metric_name in self._yaml_presets:
            return self._yaml_presets[metric_name]

        # Priority 3: Generic fallback
        if metric_name not in self._fallback_cache:
            self._fallback_cache[metric_name] = _make_generic_preset(metric_name)

        return [("_fallback", self._fallback_cache[metric_name])]

    def reload_yaml_presets(self) -> None:
        """Reload YAML presets from file (call when file changes)."""
        self._yaml_presets.clear()
        self._fallback_cache.clear()
        self._load_yaml_presets()
        logger.info("YAML presets reloaded")

    @staticmethod
    def build_preset_node_data(
        node_id: str,
        name: str,
        description: str,
        value: str,
        metric_name: str = "",
        extracted_at: datetime | None = None,
        parent_id: str = "",
        weight: float = 1.0,
        **extra_fields: Any,
    ) -> dict[str, Any]:
        """
        Construct a complete node_data dictionary for a preset node.

        Ensures all required fields are present and consistent with
        the node data structure expected by EntityGraph.
        """
        now = extracted_at or datetime.now()
        return {
            "id": node_id,
            "name": name,
            "description": description,
            "value": value,
            "weight": weight,
            "uncertainty": 0.3,
            "confidential_level": 0.7,
            "status": 2,
            "hit": 0,
            "community": 0,
            "extracted_at": now,
            "last_updated_at": now,
            "source": "preset",
            "type": "health_metric",
            "metric_name": metric_name,
            "parent_entity_id": parent_id,
            **extra_fields,
        }


# ---------------------------------------------------------------------------
# Preset functions — pure Python, no LLM
# ---------------------------------------------------------------------------


def _extract_measured_at(record: Any) -> datetime:
    """Safely extract measured_at from a HealthMetricRecord."""
    if isinstance(record.measured_at, datetime):
        return record.measured_at
    return datetime.fromisoformat(record.measured_at)


def _single_value_latest(
    db: Session,
    patient_id: str,
    metric_name: str,
    parent_id: str,
    _parent_name: str,
) -> dict[str, Any] | None:
    """Generic single-value latest preset. Works for most lab/vital metrics."""
    record = MetricCRUD.get_latest_record(db, patient_id, metric_name)
    if not record:
        return None

    # Extract value
    value = ""
    if record.value_string and record.value_string.strip():
        value = record.value_string
    elif record.value_numeric is not None:
        value = str(record.value_numeric)
    else:
        return None

    measured_at = _extract_measured_at(record)

    return MetricPresetRegistry.build_preset_node_data(
        node_id=f"preset_{parent_id}_latest",
        name=f"{metric_name} (latest)",
        description=f"Latest {metric_name} measurement for patient",
        value=value,
        metric_name=metric_name,
        extracted_at=measured_at,
        parent_id=parent_id,
    )


def _bp_latest(
    db: Session,
    patient_id: str,
    metric_name: str,
    parent_id: str,
    _parent_name: str,
) -> dict[str, Any] | None:
    """Blood Pressure latest preset. Handles composite values."""
    record = MetricCRUD.get_latest_record(db, patient_id, metric_name)
    if not record:
        return None

    # Extract value (composite)
    value = ""
    if record.value_string and record.value_string.strip():
        value = record.value_string
    elif record.component_1_value is not None and record.component_2_value is not None:
        value = f"{int(record.component_1_value)}/{int(record.component_2_value)}"
    else:
        return None

    measured_at = _extract_measured_at(record)

    return MetricPresetRegistry.build_preset_node_data(
        node_id=f"preset_{parent_id}_latest",
        name=f"{metric_name} (latest)",
        description=f"Latest {metric_name} reading",
        value=value,
        metric_name=metric_name,
        extracted_at=measured_at,
        parent_id=parent_id,
    )


def _systolic_latest(
    db: Session,
    patient_id: str,
    _metric_name: str,
    parent_id: str,
    parent_name: str,
) -> dict[str, Any] | None:
    """Systolic BP — try specific metric first, fall back to BP composite."""
    result = _single_value_latest(db, patient_id, "Systolic BP", parent_id, parent_name)
    if result is not None:
        return result
    return _bp_latest(db, patient_id, "Blood Pressure", parent_id, parent_name)


def _diastolic_latest(
    db: Session,
    patient_id: str,
    _metric_name: str,
    parent_id: str,
    parent_name: str,
) -> dict[str, Any] | None:
    """Diastolic BP — try specific metric first, fall back to BP composite."""
    result = _single_value_latest(db, patient_id, "Diastolic BP", parent_id, parent_name)
    if result is not None:
        return result
    return _bp_latest(db, patient_id, "Blood Pressure", parent_id, parent_name)


def _quarterly_latest(
    db: Session,
    patient_id: str,
    metric_name: str,
    parent_id: str,
    _parent_name: str,
) -> dict[str, Any] | None:
    """Quarterly metrics (HbA1c) — 90-day stale threshold."""
    record = MetricCRUD.get_latest_record(db, patient_id, metric_name)
    if not record:
        return None

    value = ""
    if record.value_string and record.value_string.strip():
        value = record.value_string
    elif record.value_numeric is not None:
        value = str(record.value_numeric)
    else:
        return None

    measured_at = _extract_measured_at(record)

    return MetricPresetRegistry.build_preset_node_data(
        node_id=f"preset_{parent_id}_latest",
        name=f"{metric_name} (latest)",
        description=f"Latest {metric_name} result",
        value=value,
        metric_name=metric_name,
        extracted_at=measured_at,
        parent_id=parent_id,
    )


def _make_generic_preset(metric_name: str) -> PresetFunc:
    """Create a generic preset function for an unknown metric name."""

    def generic_preset(
        db: Session,
        patient_id: str,
        _metric_name: str,
        parent_id: str,
        parent_name: str,
    ) -> dict[str, Any] | None:
        return _single_value_latest(db, patient_id, metric_name, parent_id, parent_name)

    generic_preset.__name__ = f"generic_preset_{metric_name.replace(' ', '_')}"
    return generic_preset


# ---------------------------------------------------------------------------
# Top-level injection function
# ---------------------------------------------------------------------------


def inject_metric_presets(
    nodes: list[dict[str, Any]],
    patient_id: str,
    db: Session,
    _graph_model: Any = None,
) -> list[dict[str, Any]]:
    """
    Create metric preset nodes for all metric-type entities.

    Called after _initialize_entity_attributes(), before edge creation.

    Args:
        nodes: The original entity nodes from LLM attribute initialization.
        patient_id: Patient ID for DB queries.
        db: Database session.
        graph_model: Unused (kept for backward compatibility).

    Returns:
        List of preset node_data dicts to be added to both graphs.
    """
    from backend.services.node_type_matcher import NodeTypeMatcher

    registry = MetricPresetRegistry()
    preset_nodes: list[dict[str, Any]] = []
    stats = {"created": 0, "skipped": 0, "no_data": 0, "error": 0}

    for node in nodes:
        node_id = node.get("id", "")
        node_name = node.get("name", "")

        # Classify node
        node_type, _ = NodeTypeMatcher.classify_node(node)
        if node_type != "metric":
            continue

        # Use node name directly as metric_name
        metric_name = node_name

        # Get preset functions (3-tier: built-in > YAML > fallback)
        presets = registry.get_presets(metric_name)

        # Execute preset functions
        for _suffix, preset_func in presets:
            try:
                preset_node_data = preset_func(
                    db=db,
                    patient_id=patient_id,
                    metric_name=metric_name,
                    parent_id=node_id,
                    parent_name=node_name,
                )
                if preset_node_data is not None:
                    preset_nodes.append(preset_node_data)
                    stats["created"] += 1
                    logger.debug(
                        f"Created preset {preset_node_data['id']} for {metric_name}: "
                        f"value={preset_node_data['value'][:30]}, status={preset_node_data['status']}"
                    )
                else:
                    stats["no_data"] += 1
            except Exception as e:
                logger.warning(f"Error creating preset for {metric_name} (parent={node_id}): {e}")
                stats["error"] += 1

    logger.info(
        f"Metric preset injection: {stats['created']} created, "
        f"{stats['no_data']} no data, {stats['error']} errors"
    )

    return preset_nodes

"""
Metric Preset Nodes — YAML-driven metric data injection into EntityGraph.

Replaces built-in Python preset functions with YAML configuration.
Each metric's preset behavior is defined in per-metric YAML files under config/metric/.

Key design:
- Metric node list comes from YAML config + DB data (not LLM entity extraction)
- All preset functions are generated from YAML via preset_func_factory
- Generic fallback for metrics found in DB but not yet configured in YAML
- New metrics get YAML configs auto-generated on first DB write via PresetGeneratorAgent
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


class MetricPresetRegistry:
    """
    Registry of metric preset functions loaded from YAML config.

    All presets come from YAML files in config/metric/ directory.
    For metrics found in DB but not in YAML, a generic fallback is used.
    """

    def __init__(self):
        self._registry: dict[str, list[tuple[str, PresetFunc]]] = {}
        self._fallback_cache: dict[str, PresetFunc] = {}
        self._load_yaml_presets()

    def _load_yaml_presets(self) -> None:
        """Load all presets from YAML config directory."""
        try:
            from backend.services.preset_func_factory import (
                create_preset_funcs_from_yaml,
            )
            from backend.services.preset_yaml_loader import load_yaml_presets_full

            yaml_configs = load_yaml_presets_full()
            for metric_name, config in yaml_configs.items():
                self._registry[metric_name] = create_preset_funcs_from_yaml(
                    metric_name,
                    config["dimensions"],
                )
            if self._registry:
                logger.info(f"Loaded {len(self._registry)} metric presets from YAML")
        except Exception as e:
            logger.warning(f"Failed to load YAML presets: {e}")

    def get_presets(self, metric_name: str) -> list[tuple[str, PresetFunc]]:
        """
        Get preset functions for a metric name.

        Returns YAML-defined presets if available, otherwise generic fallback.
        """
        if metric_name in self._registry:
            return self._registry[metric_name]

        if metric_name not in self._fallback_cache:
            self._fallback_cache[metric_name] = _make_generic_preset(metric_name)

        return [("_fallback", self._fallback_cache[metric_name])]

    def reload_yaml_presets(self) -> None:
        """Reload YAML presets from directory."""
        self._registry.clear()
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


def _make_generic_preset(metric_name: str) -> PresetFunc:
    """Create a generic preset function for an unknown metric name."""

    def generic_preset(
        db: Session,
        patient_id: str,
        metric_name: str,
        parent_id: str,
        parent_name: str,  # noqa: ARG001
    ) -> dict[str, Any] | None:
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
            description=f"Latest {metric_name} measurement for patient",
            value=value,
            metric_name=metric_name,
            extracted_at=measured_at,
            parent_id=parent_id,
        )

    generic_preset.__name__ = f"generic_preset_{metric_name.replace(' ', '_')}"
    return generic_preset


def _extract_measured_at(record: Any) -> datetime:
    """Safely extract measured_at from a HealthMetricRecord."""
    if isinstance(record.measured_at, datetime):
        return record.measured_at
    return datetime.fromisoformat(record.measured_at)


def get_metric_node_list(db: Session, patient_id: str) -> list[str]:
    """
    Get the complete list of metric types to create nodes for.

    Combines:
    1. Metric names defined in YAML config (schema)
    2. Metric names found in DB for this patient (actual data)

    Returns sorted deduplicated list of metric names.
    """
    from backend.services.preset_yaml_loader import get_yaml_metric_names

    yaml_metrics = get_yaml_metric_names()

    metadata = MetricCRUD.get_metric_metadata(db, patient_id)
    db_metrics = set(metadata.get("unique_metrics", []))

    all_metrics = yaml_metrics | db_metrics

    return sorted(all_metrics)


# ---------------------------------------------------------------------------
# Top-level injection function
# ---------------------------------------------------------------------------


def inject_metric_presets(
    patient_id: str,
    db: Session,
    graph_model: Any = None,  # noqa: ARG001
) -> list[dict[str, Any]]:
    """
    Create metric preset nodes for all known metric types.

    Metric types come from YAML config + DB data (NOT from LLM entity extraction).
    Each metric becomes an independent node, not a child of an LLM-extracted entity.

    Args:
        patient_id: Patient ID for DB queries.
        db: Database session.
        graph_model: Unused (kept for backward compatibility).

    Returns:
        List of preset node_data dicts to be added to both graphs.
    """
    registry = MetricPresetRegistry()
    metric_names = get_metric_node_list(db, patient_id)
    preset_nodes: list[dict[str, Any]] = []
    stats = {"created": 0, "no_data": 0, "error": 0}

    for metric_name in metric_names:
        node_id = f"metric_{metric_name.lower().replace(' ', '_').replace('/', '_')}"
        node_name = metric_name

        presets = registry.get_presets(metric_name)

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
                logger.warning(
                    f"Error creating preset for {metric_name}: {e}"
                )
                stats["error"] += 1

    logger.info(
        f"Metric preset injection: {len(metric_names)} metric types, "
        f"{stats['created']} created, {stats['no_data']} no data, "
        f"{stats['error']} errors"
    )

    return preset_nodes

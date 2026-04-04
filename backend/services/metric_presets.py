"""
Metric Preset Nodes — Template-based direct metric data injection.

Replaces UpdateAgent LLM code generation during EntityGraph initialization.
Each preset is a pure Python function that queries the DB and returns node_data.

Key design:
- Built-in preset functions for all known metric types (no LLM needed)
- Generic fallback for unknown metrics using _single_value_latest pattern
- LLM-based auto-generation for truly new metric types (called once, cached)
- All preset functions are deterministic — same inputs produce same outputs
"""

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from backend.services.metric_crud import MetricCRUD
from backend.services.update_agents.metric_handler import (
    ABSTRACT_NODE_PATTERNS,
    NODE_TO_METRIC_MAPPING,
)
from drhyper.core.temporal_decay import TemporalDecayCalculator
from drhyper.utils.logging import get_logger

logger = get_logger(__name__)

# --- Preset function signature ---
PresetFunc = Callable[
    [Session, str, str, str, str, TemporalDecayCalculator],
    dict[str, Any] | None,
]


class MetricPresetRegistry:
    """
    Registry of metric preset functions.

    Each metric type maps to a list of (preset_suffix, preset_func) tuples.
    For unknown metric types, falls back to a generic function.
    For truly new metrics, LLM auto-generates a preset (one-time, cached).
    """

    def __init__(self):
        self._registry: dict[str, list[tuple[str, PresetFunc]]] = {}
        self._fallback_cache: dict[str, PresetFunc] = {}
        self._register_builtin_presets()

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

    def get_presets(self, metric_name: str) -> list[tuple[str, PresetFunc]]:
        """
        Get preset functions for a metric name.

        Returns list of (preset_suffix, preset_func) tuples.
        Known metrics return registered presets.
        Unknown metrics return a generic fallback.
        """
        if metric_name in self._registry:
            return self._registry[metric_name]

        if metric_name not in self._fallback_cache:
            self._fallback_cache[metric_name] = _make_generic_preset(metric_name)

        return [("_fallback", self._fallback_cache[metric_name])]

    def normalize_node_name(
        self,
        node_name: str,
        db: Session,
        patient_id: str | None = None,
    ) -> tuple[str, bool]:
        """
        Normalize a DrHyper entity node name to a canonical DB metric name.

        Reuses NODE_TO_METRIC_MAPPING + ABSTRACT_NODE_PATTERNS + BM25.
        Returns (normalized_name, is_abstract).
        """
        node_name_lower = node_name.lower().strip()

        # Step 1: Direct mapping
        if node_name_lower in NODE_TO_METRIC_MAPPING:
            return NODE_TO_METRIC_MAPPING[node_name_lower], False

        # Step 2: Abstract node patterns
        for pattern in ABSTRACT_NODE_PATTERNS:
            if re.match(pattern, node_name_lower, re.IGNORECASE):
                return node_name, True

        # Step 3: BM25 fuzzy matching
        try:
            extra_metrics = None
            if db and patient_id:
                metadata = MetricCRUD.get_metric_metadata(db, patient_id)
                if metadata.get("available"):
                    extra_metrics = metadata.get("unique_metrics", [])
            if extra_metrics:
                from backend.services.metric_bm25 import MetricBM25Index

                bm25 = MetricBM25Index()
                bm25.build(NODE_TO_METRIC_MAPPING, extra_metrics=extra_metrics)
                results = bm25.search(node_name_lower, top_k=1, threshold=1.0)
                if results:
                    matched_name, score = results[0]
                    logger.debug(
                        f"BM25 matched '{node_name}' -> '{matched_name}' (score={score:.3f})"
                    )
                    return matched_name, False
        except Exception as e:
            logger.debug(f"Error during BM25 matching: {e}")

        return node_name, False

    def cache_preset(self, metric_name: str, preset_func: PresetFunc, suffix: str = "latest") -> None:
        """Cache a newly generated preset function for a metric name."""
        self._registry[metric_name] = [(suffix, preset_func)]
        logger.info(f"Cached generated preset for metric: {metric_name}")

    @staticmethod
    def build_preset_node_data(
        node_id: str,
        name: str,
        description: str,
        value: str,
        status: int,
        metric_name: str = "",
        extracted_at: datetime | None = None,
        parent_id: str = "",
        weight: float = 1.0,
        original_confidential_level: float = 0.8,
        temporal_confidence: float = 0.8,
        freshness: float = 1.0,
        uncertainty: float = 0.2,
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
            "uncertainty": uncertainty,
            "confidential_level": temporal_confidence,
            "status": status,
            "hit": 0,
            "community": 0,
            "extracted_at": now,
            "last_updated_at": now,
            "source": "preset",
            "original_confidential_level": original_confidential_level,
            "temporal_confidence": temporal_confidence,
            "freshness": freshness,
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


def _compute_temporal_attrs(
    record: Any,
    temporal_calculator: TemporalDecayCalculator,
    _stale_days: int = 30,
) -> tuple[float, float, float, int, float]:
    """
    Compute temporal attributes for a metric record.

    Returns (freshness, original_conf, temporal_conf, status, uncertainty).
    """
    measured_at = _extract_measured_at(record)
    freshness = temporal_calculator.calculate_freshness(measured_at)
    original_conf = 0.8 if freshness >= 0.7 else 0.6
    temporal_conf = original_conf * freshness
    status = 2 if temporal_conf >= 0.7 else 1
    uncertainty = 1.0 - temporal_conf
    return freshness, original_conf, temporal_conf, status, uncertainty


def _single_value_latest(
    db: Session,
    patient_id: str,
    metric_name: str,
    parent_id: str,
    _parent_name: str,
    temporal_calculator: TemporalDecayCalculator,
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

    freshness, original_conf, temporal_conf, status, uncertainty = _compute_temporal_attrs(
        record, temporal_calculator
    )
    measured_at = _extract_measured_at(record)

    return MetricPresetRegistry.build_preset_node_data(
        node_id=f"preset_{parent_id}_latest",
        name=f"{metric_name} (latest)",
        description=f"Latest {metric_name} measurement for patient",
        value=value,
        status=status,
        metric_name=metric_name,
        extracted_at=measured_at,
        parent_id=parent_id,
        weight=1.0,
        original_confidential_level=original_conf,
        temporal_confidence=temporal_conf,
        freshness=freshness,
        uncertainty=uncertainty,
    )


def _bp_latest(
    db: Session,
    patient_id: str,
    metric_name: str,
    parent_id: str,
    _parent_name: str,
    temporal_calculator: TemporalDecayCalculator,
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

    freshness, original_conf, temporal_conf, status, uncertainty = _compute_temporal_attrs(
        record, temporal_calculator
    )
    measured_at = _extract_measured_at(record)

    return MetricPresetRegistry.build_preset_node_data(
        node_id=f"preset_{parent_id}_latest",
        name=f"{metric_name} (latest)",
        description=f"Latest {metric_name} reading",
        value=value,
        status=status,
        metric_name=metric_name,
        extracted_at=measured_at,
        parent_id=parent_id,
        weight=1.0,
        original_confidential_level=original_conf,
        temporal_confidence=temporal_conf,
        freshness=freshness,
        uncertainty=uncertainty,
    )


def _systolic_latest(
    db: Session,
    patient_id: str,
    _metric_name: str,
    parent_id: str,
    parent_name: str,
    temporal_calculator: TemporalDecayCalculator,
) -> dict[str, Any] | None:
    """Systolic BP — try specific metric first, fall back to BP composite."""
    result = _single_value_latest(db, patient_id, "Systolic BP", parent_id, parent_name, temporal_calculator)
    if result is not None:
        return result
    return _bp_latest(db, patient_id, "Blood Pressure", parent_id, parent_name, temporal_calculator)


def _diastolic_latest(
    db: Session,
    patient_id: str,
    _metric_name: str,
    parent_id: str,
    parent_name: str,
    temporal_calculator: TemporalDecayCalculator,
) -> dict[str, Any] | None:
    """Diastolic BP — try specific metric first, fall back to BP composite."""
    result = _single_value_latest(db, patient_id, "Diastolic BP", parent_id, parent_name, temporal_calculator)
    if result is not None:
        return result
    return _bp_latest(db, patient_id, "Blood Pressure", parent_id, parent_name, temporal_calculator)


def _quarterly_latest(
    db: Session,
    patient_id: str,
    metric_name: str,
    parent_id: str,
    _parent_name: str,
    temporal_calculator: TemporalDecayCalculator,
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
    freshness = temporal_calculator.calculate_freshness(measured_at)
    original_conf = 0.8 if freshness >= 0.6 else 0.6
    temporal_conf = original_conf * freshness
    status = 2 if temporal_conf >= 0.6 else 1
    uncertainty = 1.0 - temporal_conf

    return MetricPresetRegistry.build_preset_node_data(
        node_id=f"preset_{parent_id}_latest",
        name=f"{metric_name} (latest)",
        description=f"Latest {metric_name} result",
        value=value,
        status=status,
        metric_name=metric_name,
        extracted_at=measured_at,
        parent_id=parent_id,
        weight=1.0,
        original_confidential_level=original_conf,
        temporal_confidence=temporal_conf,
        freshness=freshness,
        uncertainty=uncertainty,
    )


def _make_generic_preset(metric_name: str) -> PresetFunc:
    """Create a generic preset function for an unknown metric name."""

    def generic_preset(
        db: Session,
        patient_id: str,
        _metric_name: str,
        parent_id: str,
        parent_name: str,
        temporal_calculator: TemporalDecayCalculator,
    ) -> dict[str, Any] | None:
        return _single_value_latest(db, patient_id, metric_name, parent_id, parent_name, temporal_calculator)

    generic_preset.__name__ = f"generic_preset_{metric_name.replace(' ', '_')}"
    return generic_preset


# ---------------------------------------------------------------------------
# Auto-generation for new metrics (LLM, one-time, cached)
# ---------------------------------------------------------------------------


def generate_preset_for_new_metric(
    metric_name: str,
    db: Session,
    patient_id: str,
    graph_model: Any,
    _temporal_calculator: TemporalDecayCalculator,
    _registry: "MetricPresetRegistry",
) -> PresetFunc | None:
    """
    Use LLM to analyze DB schema for a new metric and generate a preset function.

    Called ONCE per new metric type. Result is cached in the registry.

    Returns a PresetFunc or None if generation fails.
    """
    try:
        metadata = MetricCRUD.get_metric_metadata(db, patient_id, metric_name)
    except Exception as e:
        logger.warning(f"Cannot get metadata for new metric '{metric_name}': {e}")
        return None

    if not metadata.get("available"):
        logger.debug(f"No records for new metric '{metric_name}', skipping generation")
        return None

    available_fields = metadata.get("available_fields", [])
    has_components = "component_1_name" in available_fields
    has_numeric = "value_numeric" in available_fields
    has_string = "value_string" in available_fields

    # If simple numeric/string metric, no LLM needed — use generic fallback
    if not has_components:
        logger.debug(f"New metric '{metric_name}' is simple (no components), using generic preset")
        return None  # Caller will use _make_generic_preset

    # Composite metric needs special handling — use LLM to generate code
    logger.info(f"Generating LLM preset for composite metric: {metric_name}")

    prompt = (
        f"You are generating a Python function to extract the latest value for a health metric.\n\n"
        f"Metric name: {metric_name}\n"
        f"Available DB fields: {', '.join(available_fields)}\n"
        f"Has numeric value: {has_numeric}\n"
        f"Has string value: {has_string}\n"
        f"Has components: {has_components}\n"
        f"Record count: {metadata.get('record_count', 0)}\n\n"
        f"The HealthMetricRecord has these attributes:\n"
        f"- value_string: str or None\n"
        f"- value_numeric: float or None\n"
        f"- component_1_name, component_1_value: str, float or None\n"
        f"- component_2_name, component_2_value: str, float or None\n"
        f"- measured_at: datetime\n"
        f"- unit: str or None\n\n"
        f"Generate a Python function named `extract_value(record)` that:\n"
        f"1. Takes a HealthMetricRecord object\n"
        f"2. Returns the best string representation of the value, or None if no value\n"
        f"3. For composite metrics, format as 'value1/value2' or similar\n\n"
        f"Return ONLY the Python function code, no markdown blocks, no explanation."
    )

    try:
        from langchain.schema import HumanMessage

        response = graph_model.invoke([HumanMessage(content=prompt)])
        code = response.content.strip()

        # Extract code if wrapped in markdown
        match = re.search(r"```(?:python)?\s*(.*?)\s*```", code, re.DOTALL)
        if match:
            code = match.group(1).strip()

        # Validate by compiling
        compile(code, "<preset_gen>", "exec")

        # Test execution with actual record
        test_record = MetricCRUD.get_latest_record(db, patient_id, metric_name)
        if test_record is None:
            logger.warning(f"Cannot test preset for '{metric_name}': no records")
            return None

        exec_globals = {"record": test_record, "datetime": datetime}
        exec(code, exec_globals)
        extracted = exec_globals.get("extract_value")
        if extracted and callable(extracted):
            test_value = extracted(test_record)
            if test_value is None:
                logger.warning(f"Generated preset for '{metric_name}' returned None on test")
                return None
            logger.info(f"Generated preset for '{metric_name}' extracts: {test_value}")
        else:
            logger.warning(f"Generated code for '{metric_name}' missing extract_value function")
            return None

        # Create a closure that uses the generated code
        def composite_preset(
            db: Session,
            pid: str,
            mn: str,
            parent_id: str,
            _parent_name: str,
            tc: TemporalDecayCalculator,
        ) -> dict[str, Any] | None:
            rec = MetricCRUD.get_latest_record(db, pid, mn)
            if not rec:
                return None

            exec_ns = {"record": rec, "datetime": datetime}
            exec(code, exec_ns)
            fn = exec_ns.get("extract_value")
            if fn is None:
                return None
            val = fn(rec)
            if val is None:
                return None

            freshness, orig_conf, temp_conf, status, unc = _compute_temporal_attrs(rec, tc)
            return MetricPresetRegistry.build_preset_node_data(
                node_id=f"preset_{parent_id}_latest",
                name=f"{mn} (latest)",
                description=f"Latest {mn} measurement",
                value=str(val),
                status=status,
                metric_name=mn,
                extracted_at=_extract_measured_at(rec),
                parent_id=parent_id,
                weight=1.0,
                original_confidential_level=orig_conf,
                temporal_confidence=temp_conf,
                freshness=freshness,
                uncertainty=unc,
            )

        composite_preset.__name__ = f"generated_preset_{metric_name.replace(' ', '_')}"
        return composite_preset

    except Exception as e:
        logger.error(f"Failed to generate preset for '{metric_name}': {e}")
        return None


# ---------------------------------------------------------------------------
# Top-level injection function
# ---------------------------------------------------------------------------


def inject_metric_presets(
    nodes: list[dict[str, Any]],
    patient_id: str,
    db: Session,
    temporal_calculator: TemporalDecayCalculator,
    graph_model: Any = None,
) -> list[dict[str, Any]]:
    """
    Create metric preset nodes for all metric-type entities.

    Called after _initialize_entity_attributes(), before edge creation.

    Args:
        nodes: The original entity nodes from LLM attribute initialization.
        patient_id: Patient ID for DB queries.
        db: Database session.
        temporal_calculator: TemporalDecayCalculator from EntityGraph.
        graph_model: Optional LLM model for auto-generating new metric presets.

    Returns:
        List of preset node_data dicts to be added to both graphs.
    """
    from backend.services.node_type_matcher import NodeTypeMatcher

    registry = MetricPresetRegistry()
    preset_nodes: list[dict[str, Any]] = []
    stats = {"created": 0, "abstract_skipped": 0, "no_data": 0, "error": 0}

    for node in nodes:
        node_id = node.get("id", "")
        node_name = node.get("name", "")

        # Classify node
        node_type, _ = NodeTypeMatcher.classify_node(node)
        if node_type != "metric":
            continue

        # Normalize metric name
        normalized_name, is_abstract = registry.normalize_node_name(node_name, db, patient_id)
        if is_abstract:
            logger.debug(f"Skipping abstract metric node: {node_name}")
            stats["abstract_skipped"] += 1
            continue

        # Get preset functions
        presets = registry.get_presets(normalized_name)

        # Check if this is a generic fallback (unknown metric)
        is_fallback = normalized_name not in registry._registry

        if is_fallback and graph_model is not None:
            # Try auto-generation for composite/unknown metrics
            generated = generate_preset_for_new_metric(
                metric_name=normalized_name,
                db=db,
                patient_id=patient_id,
                graph_model=graph_model,
                temporal_calculator=temporal_calculator,
                registry=registry,
            )
            if generated:
                registry.cache_preset(normalized_name, generated)
                presets = registry.get_presets(normalized_name)

        # Execute preset functions
        for _suffix, preset_func in presets:
            try:
                preset_node_data = preset_func(
                    db=db,
                    patient_id=patient_id,
                    metric_name=normalized_name,
                    parent_id=node_id,
                    parent_name=node_name,
                    temporal_calculator=temporal_calculator,
                )
                if preset_node_data is not None:
                    preset_nodes.append(preset_node_data)
                    stats["created"] += 1
                    logger.debug(
                        f"Created preset {preset_node_data['id']} for {normalized_name}: "
                        f"value={preset_node_data['value'][:30]}, status={preset_node_data['status']}"
                    )
                else:
                    stats["no_data"] += 1
            except Exception as e:
                logger.warning(f"Error creating preset for {normalized_name} (parent={node_id}): {e}")
                stats["error"] += 1

    logger.info(
        f"Metric preset injection: {stats['created']} created, "
        f"{stats['abstract_skipped']} abstract skipped, "
        f"{stats['no_data']} no data, {stats['error']} errors"
    )

    return preset_nodes

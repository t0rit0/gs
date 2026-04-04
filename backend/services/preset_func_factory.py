"""
Preset Function Factory — Creates PresetFunc closures from YAML dimension configs.

Each factory-created PresetFunc is a callable with signature:
    (db: Session, patient_id: str, metric_name: str, parent_id: str, parent_name: str) -> dict | None
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from backend.services.metric_crud import MetricCRUD
from backend.services.metric_presets import MetricPresetRegistry
from drhyper.utils.logging import get_logger

logger = get_logger(__name__)


def create_preset_funcs_from_yaml(
    metric_name: str,
    dimensions: list[dict[str, Any]],
) -> list[tuple[str, Any]]:
    """
    Create PresetFunc closures from YAML dimension configurations.

    Args:
        metric_name: Canonical metric name.
        dimensions: List of validated dimension dicts from YAML.

    Returns:
        List of (suffix, PresetFunc) tuples.
    """
    funcs = []

    for dim in dimensions:
        suffix = dim["suffix"]
        query_type = dim["query_type"]
        value_extract_code = dim["value_extract"].strip()
        weight = dim.get("weight", 1.0)

        try:
            # Pre-compile the value_extract code
            compile(value_extract_code, f"<preset_{metric_name}_{suffix}>", "exec")
        except SyntaxError as e:
            logger.error(f"Syntax error in value_extract for '{metric_name}.{suffix}': {e}")
            continue

        if query_type == "latest":
            func = _make_latest_func(
                metric_name=metric_name,
                suffix=suffix,
                value_extract_code=value_extract_code,
                weight=weight,
            )
        elif query_type == "time_range":
            days_back = dim["days_back"]
            min_records = dim.get("min_records", 1)
            stale_threshold_days = dim.get("stale_threshold_days")

            func = _make_time_range_func(
                metric_name=metric_name,
                suffix=suffix,
                value_extract_code=value_extract_code,
                weight=weight,
                days_back=days_back,
                min_records=min_records,
                stale_threshold_days=stale_threshold_days,
            )
        else:
            logger.warning(f"Unknown query_type '{query_type}' for '{metric_name}.{suffix}'")
            continue

        funcs.append((suffix, func))

    return funcs


def _make_latest_func(
    metric_name: str,
    suffix: str,
    value_extract_code: str,
    weight: float,
) -> Any:
    """Create a PresetFunc for 'latest' query type."""

    def preset_func(
        db: Session,
        patient_id: str,
        _metric_name: str,
        parent_id: str,
        _parent_name: str,
    ) -> dict[str, Any] | None:
        record = MetricCRUD.get_latest_record(db, patient_id, metric_name)
        if not record:
            return None

        try:
            ns = {"record": record, "datetime": datetime}
            exec(value_extract_code, ns)
            value = ns.get("_result_")

            # Also check if the code used a bare `return` — if so, need wrapper
            if value is None:
                # Wrap in a function to support return statements
                wrapper_code = f"def _extract(record, datetime):\n    {value_extract_code}"
                exec(wrapper_code, ns)
                extract_fn = ns.get("_extract")
                if extract_fn:
                    value = extract_fn(record, datetime)
        except Exception as e:
            logger.debug(f"value_extract error for '{metric_name}.{suffix}': {e}")
            return None

        if value is None:
            return None

        measured_at = _extract_measured_at(record)

        return MetricPresetRegistry.build_preset_node_data(
            node_id=f"preset_{parent_id}_{suffix}",
            name=f"{metric_name} ({suffix})",
            description=f"{metric_name} measurement - {suffix}",
            value=str(value),
            metric_name=metric_name,
            extracted_at=measured_at,
            parent_id=parent_id,
            weight=weight,
        )

    preset_func.__name__ = f"yaml_preset_{metric_name}_{suffix}"
    return preset_func


def _make_time_range_func(
    metric_name: str,
    suffix: str,
    value_extract_code: str,
    weight: float,
    days_back: int,
    min_records: int,
    stale_threshold_days: int | None,
) -> Any:
    """Create a PresetFunc for 'time_range' query type."""

    def preset_func(
        db: Session,
        patient_id: str,
        _metric_name: str,
        parent_id: str,
        _parent_name: str,
    ) -> dict[str, Any] | None:
        now = datetime.now(UTC)
        start_date = now - timedelta(days=days_back)

        records = MetricCRUD.get_records(
            db, patient_id, metric_name, start_date=start_date, limit=100
        )

        if len(records) < min_records:
            return None

        # Check stale threshold against the most recent record
        if stale_threshold_days is not None:
            latest_measured = max(_extract_measured_at(r) for r in records)
            if (now - latest_measured).days > stale_threshold_days:
                return None

        try:
            # Wrap in a function to support return statements
            wrapper_code = f"def _extract(records, datetime):\n    {value_extract_code}"
            ns = {"records": records, "datetime": datetime}
            exec(wrapper_code, ns)
            extract_fn = ns.get("_extract")
            if not extract_fn:
                return None
            value = extract_fn(records, datetime)
        except Exception as e:
            logger.debug(f"value_extract error for '{metric_name}.{suffix}': {e}")
            return None

        if value is None:
            return None

        latest_record = records[0]  # get_records returns DESC order
        measured_at = _extract_measured_at(latest_record)

        return MetricPresetRegistry.build_preset_node_data(
            node_id=f"preset_{parent_id}_{suffix}",
            name=f"{metric_name} ({suffix})",
            description=f"{metric_name} - {suffix} (past {days_back} days)",
            value=str(value),
            metric_name=metric_name,
            extracted_at=measured_at,
            parent_id=parent_id,
            weight=weight,
        )

    preset_func.__name__ = f"yaml_preset_{metric_name}_{suffix}"
    return preset_func


def _extract_measured_at(record: Any) -> datetime:
    """Safely extract measured_at from a HealthMetricRecord."""
    if isinstance(record.measured_at, datetime):
        return record.measured_at
    return datetime.fromisoformat(record.measured_at)

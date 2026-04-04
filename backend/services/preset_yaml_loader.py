"""
Preset YAML Loader — Read/write metric preset configurations from YAML file.

Uses atomic write (tmp + rename) and file locking for concurrent access safety.
"""

import fcntl
from pathlib import Path
from typing import Any

import yaml

from drhyper.utils.logging import get_logger

logger = get_logger(__name__)

DEFAULT_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "metric" / "presets.yaml"

REQUIRED_DIMENSION_FIELDS = {"suffix", "query_type", "value_extract"}
REQUIRED_TIME_RANGE_FIELDS = {"days_back", "min_records"}


def load_yaml_presets(yaml_path: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    """
    Load preset configurations from YAML file.

    Returns:
        {metric_name: [dimension_dict, ...]}
    """
    path = yaml_path or DEFAULT_PATH

    if not path.exists():
        logger.debug(f"Preset YAML not found at {path}, skipping")
        return {}

    try:
        with open(path) as f:
            data = yaml.safe_load(f)

        if not data or not isinstance(data, dict):
            logger.warning(f"Invalid preset YAML structure in {path}")
            return {}

        presets_raw = data.get("presets", {})
        if not isinstance(presets_raw, dict):
            logger.warning(f"'presets' key is not a dict in {path}")
            return {}

        # Validate and clean each metric's dimensions
        result: dict[str, list[dict[str, Any]]] = {}
        for metric_name, config in presets_raw.items():
            if not isinstance(config, dict):
                continue
            dimensions = config.get("dimensions", [])
            if not isinstance(dimensions, list):
                continue

            validated = []
            for dim in dimensions:
                if not isinstance(dim, dict):
                    continue
                if not validate_dimension(dim):
                    logger.warning(f"Invalid dimension for metric '{metric_name}': {dim}")
                    continue
                validated.append(dim)

            if validated:
                result[metric_name] = validated

        logger.info(f"Loaded {len(result)} metric presets from {path}")
        return result

    except yaml.YAMLError as e:
        logger.error(f"Failed to parse preset YAML {path}: {e}")
        return {}
    except Exception as e:
        logger.error(f"Error loading preset YAML {path}: {e}")
        return {}


def save_yaml_presets(
    metric_name: str,
    dimensions: list[dict[str, Any]],
    yaml_path: Path | None = None,
) -> bool:
    """
    Save or update preset configuration for a single metric.

    Uses atomic write (tmp file + rename) with file locking.

    Args:
        metric_name: Name of the metric to save.
        dimensions: List of dimension config dicts.
        yaml_path: Path to YAML file (default: metric_presets.yaml).

    Returns:
        True if saved successfully, False otherwise.
    """
    path = yaml_path or DEFAULT_PATH

    # Validate all dimensions before writing
    for dim in dimensions:
        if not validate_dimension(dim):
            logger.error(f"Cannot save invalid dimension for '{metric_name}': {dim}")
            return False

    # Read existing config
    existing = _read_raw_yaml(path)

    # Update the target metric
    if "presets" not in existing:
        existing["presets"] = {}

    from datetime import datetime

    existing["presets"][metric_name] = {
        "generated_at": datetime.now().isoformat(),
        "source": "auto",
        "dimensions": dimensions,
    }

    # Atomic write
    return _atomic_write_yaml(path, existing)


def validate_dimension(dim: dict[str, Any]) -> bool:
    """Validate a single dimension config dict."""
    if not REQUIRED_DIMENSION_FIELDS.issubset(dim.keys()):
        return False

    query_type = dim.get("query_type", "")
    if query_type not in ("latest", "time_range"):
        return False

    if query_type == "time_range" and not REQUIRED_TIME_RANGE_FIELDS.issubset(dim.keys()):
        return False

    # Verify value_extract is non-empty string
    return isinstance(dim.get("value_extract"), str) and bool(dim["value_extract"].strip())


def _read_raw_yaml(path: Path) -> dict[str, Any]:
    """Read raw YAML data, returning empty dict if file doesn't exist."""
    if path.exists():
        try:
            with open(path) as f:
                return yaml.safe_load(f) or {}
        except Exception:
            return {}
    return {"version": 1, "presets": {}}


def _atomic_write_yaml(path: Path, data: dict[str, Any]) -> bool:
    """Write YAML with file locking and atomic rename."""
    path.parent.mkdir(parents=True, exist_ok=True)

    temp_path = path.with_suffix(".yaml.tmp")

    try:
        with open(temp_path, "w") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                yaml.dump(data, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

        temp_path.replace(path)
        logger.info(f"Saved preset config for metrics to {path}")
        return True

    except Exception as e:
        logger.error(f"Failed to write preset YAML: {e}")
        # Clean up temp file
        import contextlib

        with contextlib.suppress(Exception):
            temp_path.unlink(missing_ok=True)
        return False

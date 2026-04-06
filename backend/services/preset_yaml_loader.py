"""
Preset YAML Loader — Read/write per-metric YAML configuration files.

Scans config/metric/ directory for individual metric YAML files.
Uses atomic write (tmp + rename) and file locking for concurrent access safety.
"""

import fcntl
from pathlib import Path
from typing import Any

import yaml

from drhyper.utils.logging import get_logger

logger = get_logger(__name__)

DEFAULT_DIR = Path(__file__).resolve().parent.parent.parent / "config" / "metric"

REQUIRED_DIMENSION_FIELDS = {"suffix", "query_type", "value_extract"}
REQUIRED_TIME_RANGE_FIELDS = {"days_back", "min_records"}


def _metric_name_to_filename(metric_name: str) -> str:
    """Convert metric name to YAML filename: 'Blood Pressure' -> 'blood_pressure.yaml'"""
    return metric_name.lower().replace(" ", "_").replace("/", "_") + ".yaml"


def _filename_to_metric_name(filename: str) -> str:
    """Convert YAML filename to metric name: 'blood_pressure.yaml' -> 'Blood Pressure'"""
    return filename.removesuffix(".yaml").replace("_", " ").title()


def load_yaml_presets(yaml_dir: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    """
    Load preset configurations from YAML directory.

    Scans all .yaml files in the directory and returns dimension configs.

    Returns:
        {metric_name: [dimension_dict, ...]}
    """
    full = load_yaml_presets_full(yaml_dir)
    return {name: config["dimensions"] for name, config in full.items()}


def load_yaml_presets_full(yaml_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """
    Load preset configurations from YAML directory with full metadata.

    Returns:
        {metric_name: {"dimensions": [...], "name": str, "display_name": str,
                       "category": str, "fallback_metric": str|None}}
    """
    directory = yaml_dir or DEFAULT_DIR

    if not directory.exists() or not directory.is_dir():
        logger.debug(f"Preset YAML directory not found at {directory}")
        return {}

    result: dict[str, dict[str, Any]] = {}

    for yaml_file in sorted(directory.glob("*.yaml")):
        try:
            with open(yaml_file) as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            logger.error(f"Failed to parse {yaml_file}: {e}")
            continue
        except Exception as e:
            logger.error(f"Error reading {yaml_file}: {e}")
            continue

        if not data or not isinstance(data, dict):
            continue

        metric_name = data.get("name", "")
        if not metric_name:
            logger.warning(f"No 'name' field in {yaml_file}, skipping")
            continue

        dimensions = data.get("dimensions", [])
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

        if not validated:
            continue

        result[metric_name] = {
            "dimensions": validated,
            "name": metric_name,
            "display_name": data.get("display_name", metric_name),
            "category": data.get("category", ""),
            "fallback_metric": data.get("fallback_metric"),
        }

    logger.info(f"Loaded {len(result)} metric presets from {directory}")
    return result


def get_yaml_metric_names(yaml_dir: Path | None = None) -> set[str]:
    """Return set of metric names defined in YAML config directory."""
    return set(load_yaml_presets_full(yaml_dir).keys())


def save_yaml_presets(
    metric_name: str,
    dimensions: list[dict[str, Any]],
    yaml_dir: Path | None = None,
    **metadata: Any,
) -> bool:
    """
    Save preset configuration for a single metric as a separate YAML file.

    Uses atomic write (tmp file + rename) with file locking.

    Args:
        metric_name: Name of the metric to save.
        dimensions: List of dimension config dicts.
        yaml_dir: Directory for metric YAML files (default: config/metric/).
        **metadata: Additional metadata (display_name, category, fallback_metric, etc.)

    Returns:
        True if saved successfully, False otherwise.
    """
    directory = yaml_dir or DEFAULT_DIR

    for dim in dimensions:
        if not validate_dimension(dim):
            logger.error(f"Cannot save invalid dimension for '{metric_name}': {dim}")
            return False

    from datetime import datetime

    data = {
        "name": metric_name,
        "generated_at": datetime.now().isoformat(),
        "source": "auto",
        **metadata,
        "dimensions": dimensions,
    }

    filename = _metric_name_to_filename(metric_name)
    path = directory / filename

    return _atomic_write_yaml(path, data)


def validate_dimension(dim: dict[str, Any]) -> bool:
    """Validate a single dimension config dict."""
    if not REQUIRED_DIMENSION_FIELDS.issubset(dim.keys()):
        return False

    query_type = dim.get("query_type", "")
    if query_type not in ("latest", "time_range"):
        return False

    if query_type == "time_range" and not REQUIRED_TIME_RANGE_FIELDS.issubset(dim.keys()):
        return False

    return isinstance(dim.get("value_extract"), str) and bool(dim["value_extract"].strip())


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
        logger.info(f"Saved preset config to {path}")
        return True

    except Exception as e:
        logger.error(f"Failed to write preset YAML: {e}")
        import contextlib

        with contextlib.suppress(Exception):
            temp_path.unlink(missing_ok=True)
        return False

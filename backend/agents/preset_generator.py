"""
Preset Generator Agent — smolagents CodeAgent for auto-generating metric presets.

Analyzes a new metric's data characteristics and generates YAML configuration
for multiple time-dimension preset nodes (latest, average, trend, etc.).

Follows the same agent pattern as DataManagerCodeAgent (smolagents ToolCallingAgent).
"""

from typing import Any

from smolagents import OpenAIModel, ToolCallingAgent, tool

from backend.config.config_manager import get_config
from backend.database.base import SessionLocal
from backend.services.metric_crud import MetricCRUD
from backend.services.metric_presets import BUILTIN_METRIC_NAMES
from backend.services.preset_yaml_loader import save_yaml_presets
from drhyper.utils.logging import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Agent tools
# ---------------------------------------------------------------------------


@tool
def inspect_metric_schema(patient_id: str, metric_name: str) -> str:
    """
    Inspect the DB schema and metadata for a specific metric.

    Returns record count, available fields, date range, value types,
    and whether it has composite components.

    Args:
        patient_id: The patient ID to query data for.
        metric_name: The metric name to inspect.
    """
    db = SessionLocal()
    try:
        metadata = MetricCRUD.get_metric_metadata(db, patient_id, metric_name)

        if not metadata.get("available"):
            return f"No records found for metric '{metric_name}' for patient {patient_id}."

        lines = [
            f"Metric: {metric_name}",
            f"Patient: {patient_id}",
            f"Record count: {metadata.get('record_count', 0)}",
            f"Available fields: {', '.join(metadata.get('available_fields', []))}",
            f"Value types: {', '.join(metadata.get('value_types', []))}",
            f"Date range: {metadata.get('date_range', {})}",
            f"Has components: {'component_1_name' in metadata.get('available_fields', [])}",
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"Error inspecting metric: {e}"
    finally:
        db.close()


@tool
def sample_metric_data(patient_id: str, metric_name: str, limit: int = 10) -> str:
    """
    Get sample records for a metric to understand value patterns and format.

    Args:
        patient_id: The patient ID to query data for.
        metric_name: The metric name to sample.
        limit: Maximum number of records to return (default 10).
    """
    db = SessionLocal()
    try:
        records = MetricCRUD.get_records(db, patient_id, metric_name, limit=limit)

        if not records:
            return f"No records found for metric '{metric_name}' for patient {patient_id}."

        lines = [f"Sample records for '{metric_name}' (latest {len(records)}):", ""]
        for i, r in enumerate(records, 1):
            measured = str(r.measured_at)[:19] if r.measured_at else "N/A"
            parts = [f"  [{i}] measured_at={measured}"]
            if r.value_string:
                parts.append(f"value_string='{r.value_string}'")
            if r.value_numeric is not None:
                parts.append(f"value_numeric={r.value_numeric}")
            if r.component_1_name:
                parts.append(
                    f"components=({r.component_1_name}={r.component_1_value}, "
                    f"{r.component_2_name}={r.component_2_value})"
                )
            if r.unit:
                parts.append(f"unit='{r.unit}'")
            if r.source:
                parts.append(f"source='{r.source}'")
            lines.append(" | ".join(parts))

        return "\n".join(lines)
    except Exception as e:
        return f"Error sampling metric: {e}"
    finally:
        db.close()


@tool
def get_existing_presets() -> str:
    """
    Get the list of currently registered metric presets (built-in and YAML-generated).
    Use this to avoid generating duplicates.
    """
    from backend.services.preset_yaml_loader import load_yaml_presets

    builtin = sorted(BUILTIN_METRIC_NAMES)
    yaml_metrics = sorted(load_yaml_presets().keys())

    lines = [
        f"Built-in presets ({len(builtin)}): {', '.join(builtin)}",
        f"YAML presets ({len(yaml_metrics)}): {', '.join(yaml_metrics) if yaml_metrics else '(none)'}",
    ]
    return "\n".join(lines)


@tool
def save_preset_config(metric_name: str, config_yaml: str) -> str:
    """
    Save a generated preset configuration for a metric to the YAML config file.

    The config_yaml must be a valid YAML string containing a list of dimensions.
    Example:
        config_yaml: |
          - suffix: latest
            description: Most recent measurement
            query_type: latest
            value_extract: |
              return record.value_string or str(record.value_numeric) if record.value_numeric else None
            weight: 1.0

    Args:
        metric_name: The canonical metric name (must match DB exactly).
        config_yaml: YAML string with a list of dimension configurations.
    """
    import yaml

    try:
        dimensions = yaml.safe_load(config_yaml)
    except yaml.YAMLError as e:
        return f"Invalid YAML: {e}"

    if not isinstance(dimensions, list):
        return "config_yaml must be a YAML list of dimension objects."

    # Validate each dimension
    for dim in dimensions:
        if not isinstance(dim, dict):
            return f"Each dimension must be a dict, got: {type(dim).__name__}"

        required = {"suffix", "query_type", "value_extract"}
        missing = required - set(dim.keys())
        if missing:
            return f"Dimension missing required fields: {missing}"

        if dim.get("query_type") not in ("latest", "time_range"):
            return f"Invalid query_type: {dim.get('query_type')}. Must be 'latest' or 'time_range'."

        if dim.get("query_type") == "time_range":
            for field in ("days_back", "min_records"):
                if field not in dim:
                    return f"time_range dimension missing required field: {field}"

    # Save to YAML
    success = save_yaml_presets(metric_name, dimensions)
    if success:
        return f"Successfully saved {len(dimensions)} preset dimensions for metric '{metric_name}'."
    return f"Failed to save preset config for metric '{metric_name}'."


# ---------------------------------------------------------------------------
# PresetGeneratorAgent
# ---------------------------------------------------------------------------


class PresetGeneratorAgent:
    """
    Agent that generates metric preset configurations via tool calling.

    Uses smolagents ToolCallingAgent to analyze metric data and produce
    YAML configurations for multiple time-dimension presets.
    """

    def __init__(self, config_path: str | None = None):
        self.config = get_config(config_path)

        model_id = self.config.get("preset_generator.model") or self.config.get("llm.model")
        api_key = self.config.get("preset_generator.api_key") or self.config.get("llm.api_key")
        base_url = self.config.get("preset_generator.base_url") or self.config.get("llm.base_url")
        temperature = self.config.get("preset_generator.temperature", 0.3)

        self.model = OpenAIModel(
            model_id=model_id,
            api_key=api_key,
            api_base=base_url,
            temperature=temperature,
            extra_body={"enable_thinking": False},
        )

        # Load system prompt
        prompt_path = (
            __file__.resolve().parent.parent / "prompts" / "preset_generator_system.txt"
        )
        try:
            with open(prompt_path) as f:
                system_prompt = f.read()
        except FileNotFoundError:
            logger.warning(f"System prompt not found at {prompt_path}, using fallback")
            system_prompt = "Generate metric preset YAML configurations."

        from smolagents import LogLevel

        self.agent = ToolCallingAgent(
            tools=[inspect_metric_schema, sample_metric_data, get_existing_presets, save_preset_config],
            model=self.model,
            verbosity_level=LogLevel.DEBUG,
            instructions=system_prompt,
            max_steps=8,
        )

        logger.info(
            f"PresetGeneratorAgent initialized with model={model_id}, "
            f"base_url={base_url}"
        )

    def generate(self, metric_name: str, patient_id: str) -> dict[str, Any]:
        """
        Generate preset configuration for a metric.

        Args:
            metric_name: The metric to generate presets for.
            patient_id: Patient ID (used to query sample data).

        Returns:
            Result dict with keys: success, message, error.
        """
        if metric_name in BUILTIN_METRIC_NAMES:
            return {"success": False, "error": f"Metric '{metric_name}' already has built-in presets"}

        prompt = (
            f"Generate metric preset configuration for: {metric_name}\n"
            f"Patient ID: {patient_id}\n\n"
            f"Steps:\n"
            f"1. Use inspect_metric_schema to understand the metric\n"
            f"2. Use sample_metric_data to see actual values\n"
            f"3. Use get_existing_presets to check what's already configured\n"
            f"4. Decide appropriate time dimensions\n"
            f"5. Use save_preset_config to persist the configuration"
        )

        try:
            run_result = self.agent.run(prompt, return_full_result=True)
            return {
                "success": True,
                "message": run_result.final_answer if hasattr(run_result, "final_answer") else str(run_result),
            }
        except Exception as e:
            logger.error(f"Preset generation failed for '{metric_name}': {e}")
            return {"success": False, "error": str(e)}

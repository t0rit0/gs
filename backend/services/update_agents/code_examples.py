"""
Pre-written code examples for UpdateAgent code generation.

Each metric type has tailored example code showing correct API usage patterns.
Examples are injected into prompts as few-shot references, so the LLM can
follow the same pattern instead of generating code from scratch.

Each example covers 2-3 common query variants:
- Latest record (default)
- Today's records
- Recent N days records
"""


# ============================================================
# Blood Pressure — composite metric (component_1/component_2)
# ============================================================

BP_EXAMPLE = """\
# === Example 1: Get latest Blood Pressure record ===
record = MetricCRUD.get_latest_record(sandbox, patient_id, "Blood Pressure")
if record:
    if record.value_string and record.value_string.strip():
        new_value = record.value_string
        status = 2
        try:
            days_old = (datetime.now() - datetime.fromisoformat(record.measured_at)).days
            if days_old > 30:
                status = 1
        except:
            status = 1
        result["node_value"] = new_value
        result["node_status"] = status
        result["measured_at"] = record.measured_at.isoformat()
        result["updated"] = True
    elif record.component_1_value is not None and record.component_2_value is not None:
        result["node_value"] = f"{record.component_1_value}/{record.component_2_value}"
        result["node_status"] = 2
        result["updated"] = True
    else:
        result["updated"] = False
        result["reason"] = "Record exists but value is missing"
else:
    result["updated"] = False
    result["reason"] = "No records found for Blood Pressure"

# === Example 2: Get today's Blood Pressure records ===
today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
records = MetricCRUD.get_records(sandbox, patient_id, "Blood Pressure", start_date=today_start)
if records:
    latest = records[0]
    result["node_value"] = latest.value_string or str(latest.value_numeric or "")
    result["node_status"] = 2
    result["measured_at"] = latest.measured_at.isoformat()
    result["updated"] = True
else:
    result["updated"] = False
    result["reason"] = "No Blood Pressure records found for today"

# === Example 3: Get Blood Pressure records from last 3 days ===
from datetime import timedelta
three_days_ago = datetime.now() - timedelta(days=3)
records = MetricCRUD.get_records(sandbox, patient_id, "Blood Pressure", start_date=three_days_ago)
if records:
    values = [r.value_string for r in records if r.value_string]
    result["node_value"] = "; ".join(values[:5])
    result["node_status"] = 2
    result["updated"] = True
else:
    result["updated"] = False
    result["reason"] = "No Blood Pressure records found in last 3 days\""""

SYSTOLIC_EXAMPLE = BP_EXAMPLE

DIASTOLIC_EXAMPLE = BP_EXAMPLE

# ============================================================
# Heart Rate — single-value vital sign
# ============================================================

HEART_RATE_EXAMPLE = """\
# === Example 1: Get latest Heart Rate record ===
record = MetricCRUD.get_latest_record(sandbox, patient_id, "Heart Rate")
if record:
    if record.value_string and record.value_string.strip():
        new_value = record.value_string
        status = 2
        try:
            days_old = (datetime.now() - datetime.fromisoformat(record.measured_at)).days
            if days_old > 30:
                status = 1
        except:
            status = 1
        result["node_value"] = new_value
        result["node_status"] = status
        result["measured_at"] = record.measured_at.isoformat()
        result["updated"] = True
    elif record.value_numeric is not None:
        result["node_value"] = str(record.value_numeric)
        result["node_status"] = 2
        result["updated"] = True
    else:
        result["updated"] = False
        result["reason"] = "Record exists but value is missing"
else:
    result["updated"] = False
    result["reason"] = "No records found for Heart Rate"

# === Example 2: Get today's Heart Rate records ===
today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
records = MetricCRUD.get_records(sandbox, patient_id, "Heart Rate", start_date=today_start)
if records:
    latest = records[0]
    result["node_value"] = latest.value_string or str(latest.value_numeric or "")
    result["node_status"] = 2
    result["measured_at"] = latest.measured_at.isoformat()
    result["updated"] = True
else:
    result["updated"] = False
    result["reason"] = "No Heart Rate records found for today\""""

# ============================================================
# Glucose / Blood Sugar — single-value lab metric
# ============================================================

GLUCOSE_EXAMPLE = """\
# === Example 1: Get latest Glucose record ===
record = MetricCRUD.get_latest_record(sandbox, patient_id, "Glucose")
if record:
    if record.value_string and record.value_string.strip():
        new_value = record.value_string
        status = 2
        try:
            days_old = (datetime.now() - datetime.fromisoformat(record.measured_at)).days
            if days_old > 30:
                status = 1
        except:
            status = 1
        result["node_value"] = new_value
        result["node_status"] = status
        result["measured_at"] = record.measured_at.isoformat()
        result["updated"] = True
    elif record.value_numeric is not None:
        result["node_value"] = str(record.value_numeric)
        result["node_status"] = 2
        result["updated"] = True
    else:
        result["updated"] = False
        result["reason"] = "Record exists but value is missing"
else:
    result["updated"] = False
    result["reason"] = "No records found for Glucose"

# === Example 2: Get today's Glucose records ===
today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
records = MetricCRUD.get_records(sandbox, patient_id, "Glucose", start_date=today_start)
if records:
    latest = records[0]
    result["node_value"] = latest.value_string or str(latest.value_numeric or "")
    result["node_status"] = 2
    result["measured_at"] = latest.measured_at.isoformat()
    result["updated"] = True
else:
    result["updated"] = False
    result["reason"] = "No Glucose records found for today\""""

# ============================================================
# Weight — single-value vital sign
# ============================================================

WEIGHT_EXAMPLE = """\
# === Example 1: Get latest Weight record ===
record = MetricCRUD.get_latest_record(sandbox, patient_id, "Weight")
if record:
    if record.value_string and record.value_string.strip():
        new_value = record.value_string
        status = 2
        try:
            days_old = (datetime.now() - datetime.fromisoformat(record.measured_at)).days
            if days_old > 30:
                status = 1
        except:
            status = 1
        result["node_value"] = new_value
        result["node_status"] = status
        result["measured_at"] = record.measured_at.isoformat()
        result["updated"] = True
    elif record.value_numeric is not None:
        result["node_value"] = str(record.value_numeric)
        result["node_status"] = 2
        result["updated"] = True
    else:
        result["updated"] = False
        result["reason"] = "Record exists but value is missing"
else:
    result["updated"] = False
    result["reason"] = "No records found for Weight"

# === Example 2: Get recent Weight trend (last 7 days) ===
from datetime import timedelta
seven_days_ago = datetime.now() - timedelta(days=7)
records = MetricCRUD.get_records(sandbox, patient_id, "Weight", start_date=seven_days_ago)
if records:
    weights = [str(r.value_numeric) for r in records if r.value_numeric is not None]
    result["node_value"] = "; ".join(weights[:5])
    result["node_status"] = 2
    result["updated"] = True
else:
    result["updated"] = False
    result["reason"] = "No Weight records found in last 7 days\""""

# ============================================================
# BMI — single-value vital sign
# ============================================================

BMI_EXAMPLE = WEIGHT_EXAMPLE.replace("Weight", "BMI")

# ============================================================
# Creatinine — single-value lab metric
# ============================================================

CREATININE_EXAMPLE = GLUCOSE_EXAMPLE.replace("Glucose", "Creatinine")

# ============================================================
# eGFR — single-value lab metric
# ============================================================

EGFR_EXAMPLE = GLUCOSE_EXAMPLE.replace("Glucose", "eGFR")

# ============================================================
# Cholesterol / Lipids — single-value lab metrics
# ============================================================

CHOLESTEROL_EXAMPLE = GLUCOSE_EXAMPLE.replace("Glucose", "Total Cholesterol")

LDL_EXAMPLE = GLUCOSE_EXAMPLE.replace("Glucose", "LDL Cholesterol")

HDL_EXAMPLE = GLUCOSE_EXAMPLE.replace("Glucose", "HDL Cholesterol")

TRIGLYCERIDES_EXAMPLE = GLUCOSE_EXAMPLE.replace("Glucose", "Triglycerides")

# ============================================================
# HbA1c — single-value lab metric (long-term)
# ============================================================

HBA1C_EXAMPLE = """\
# === Example 1: Get latest HbA1c record ===
record = MetricCRUD.get_latest_record(sandbox, patient_id, "HbA1c")
if record:
    if record.value_string and record.value_string.strip():
        new_value = record.value_string
        status = 2
        # HbA1c is measured quarterly, allow 90 days
        try:
            days_old = (datetime.now() - datetime.fromisoformat(record.measured_at)).days
            if days_old > 90:
                status = 1
        except:
            status = 1
        result["node_value"] = new_value
        result["node_status"] = status
        result["measured_at"] = record.measured_at.isoformat()
        result["updated"] = True
    elif record.value_numeric is not None:
        result["node_value"] = str(record.value_numeric)
        result["node_status"] = 2
        result["updated"] = True
    else:
        result["updated"] = False
        result["reason"] = "Record exists but value is missing"
else:
    result["updated"] = False
    result["reason"] = "No records found for HbA1c\""""

# ============================================================
# TSH — single-value lab metric
# ============================================================

TSH_EXAMPLE = GLUCOSE_EXAMPLE.replace("Glucose", "TSH")

# ============================================================
# Default example (fallback for unknown metrics)
# ============================================================

DEFAULT_METRIC_EXAMPLE = """\
# === Example 1: Get latest record ===
record = MetricCRUD.get_latest_record(sandbox, patient_id, "{metric_name}")
if record:
    if record.value_string and record.value_string.strip():
        new_value = record.value_string
        status = 2
        try:
            days_old = (datetime.now() - datetime.fromisoformat(record.measured_at)).days
            if days_old > 30:
                status = 1
        except:
            status = 1
        result["node_value"] = new_value
        result["node_status"] = status
        result["measured_at"] = record.measured_at.isoformat()
        result["updated"] = True
    elif record.value_numeric is not None:
        result["node_value"] = str(record.value_numeric)
        result["node_status"] = 1
        result["updated"] = True
    else:
        result["updated"] = False
        result["reason"] = "Record exists but value is missing"
else:
    result["updated"] = False
    result["reason"] = "No records found for {metric_name}\""""

# ============================================================
# Example registry — normalized metric name → example code
# ============================================================

METRIC_EXAMPLES: dict[str, str] = {
    # Blood Pressure series (composite values)
    "Blood Pressure": BP_EXAMPLE,
    "Systolic BP": SYSTOLIC_EXAMPLE,
    "Diastolic BP": DIASTOLIC_EXAMPLE,

    # Vital signs (single values)
    "Heart Rate": HEART_RATE_EXAMPLE,
    "Weight": WEIGHT_EXAMPLE,
    "BMI": BMI_EXAMPLE,

    # Blood sugar
    "Glucose": GLUCOSE_EXAMPLE,
    "HbA1c": HBA1C_EXAMPLE,

    # Kidney function
    "Creatinine": CREATININE_EXAMPLE,
    "eGFR": EGFR_EXAMPLE,

    # Lipids
    "Total Cholesterol": CHOLESTEROL_EXAMPLE,
    "LDL Cholesterol": LDL_EXAMPLE,
    "HDL Cholesterol": HDL_EXAMPLE,
    "Triglycerides": TRIGLYCERIDES_EXAMPLE,

    # Thyroid
    "TSH": TSH_EXAMPLE,
}


def get_metric_example(normalized_name: str) -> str:
    """Get the most relevant code example for a normalized metric name.

    Args:
        normalized_name: Normalized metric name from NODE_TO_METRIC_MAPPING
            (e.g., "Blood Pressure", "Glucose", "Heart Rate")

    Returns:
        Example code string for use in prompt templates.
        Falls back to DEFAULT_METRIC_EXAMPLE for unknown metrics.
    """
    return METRIC_EXAMPLES.get(normalized_name, DEFAULT_METRIC_EXAMPLE)

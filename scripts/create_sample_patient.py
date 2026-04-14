#!/usr/bin/env python
"""
Create a sample patient for manual testing of the medical assistant system.

Creates a patient with:
- Several days of blood pressure, heart rate, blood glucose, weight metrics
- A few symptom records
- Medical history and allergies

Usage:
    uv run python scripts/create_sample_patient.py [--api-url http://localhost:8000]
"""

import argparse
import requests
from datetime import datetime, timedelta
import random


API_BASE = "http://localhost:8000"


def create_patient(name: str = "张三", age: int = 58, gender: str = "male") -> dict:
    """Create a new patient."""
    url = f"{API_BASE}/api/patients"
    payload = {
        "name": name,
        "age": age,
        "gender": gender,
        "phone": "13812345678",
        "address": "北京市朝阳区某街道10号",
        "medical_history_text": "有10年高血压病史，否认糖尿病史，否认药物过敏史",
        "medical_history": [
            {
                "condition": "原发性高血压",
                "diagnosis_date": "2016-05-01T00:00:00",
                "status": "chronic",
                "notes": "长期服用降压药，血压控制一般"
            }
        ],
        "allergies": [
            {
                "allergen": "青霉素",
                "severity": "moderate",
                "reaction": "皮疹",
                "diagnosed_date": "2010-03-15T00:00:00"
            }
        ],
        "symptoms": [
            {
                "symptom": "头晕",
                "description": "晨起时有头晕感",
                "status": "active",
                "source": "conversation",
                "recorded_at": (datetime.now() - timedelta(days=3)).isoformat()
            },
            {
                "symptom": "睡眠欠佳",
                "description": "入睡困难，多梦",
                "status": "active",
                "source": "conversation",
                "recorded_at": (datetime.now() - timedelta(days=1)).isoformat()
            }
        ]
    }
    resp = requests.post(url, json=payload)
    resp.raise_for_status()
    patient = resp.json()
    print(f"✅ Created patient: {patient['patient_id']} ({name})")
    return patient


def create_metrics(patient_id: str, days: int = 14):
    """Create health metrics for the past N days."""
    url = f"{API_BASE}/api/patients/{patient_id}/metrics"

    base_date = datetime.now()
    results = []

    for day_offset in range(days, 0, -1):
        record_date = base_date - timedelta(days=day_offset)

        # Blood pressure (morning and evening)
        for hour, context in [(8, "morning_reading"), (20, "evening_reading")]:
            measured_at = record_date.replace(hour=hour, minute=0, second=0).isoformat()
            systolic = random.randint(135, 155)
            diastolic = random.randint(85, 98)
            payload = {
                "metric_name": "Blood Pressure",
                "value": f"{systolic}/{diastolic}",
                "unit": "mmHg",
                "source": "manual",
                "context": context,
                "measured_at": measured_at,
                "component_1_value": float(systolic),
                "component_2_value": float(diastolic),
            }
            resp = requests.post(url, json=payload)
            if resp.status_code == 201:
                results.append(f"  BP {measured_at[:10]}: {systolic}/{diastolic} mmHg")

        # Heart rate
        measured_at = record_date.replace(hour=8, minute=30, second=0).isoformat()
        hr = random.randint(68, 85)
        payload = {
            "metric_name": "Heart Rate",
            "value": str(hr),
            "unit": "bpm",
            "source": "manual",
            "context": "morning_reading",
            "measured_at": measured_at,
        }
        resp = requests.post(url, json=payload)
        if resp.status_code == 201:
            results.append(f"  HR {measured_at[:10]}: {hr} bpm")

        # Blood glucose (fasting morning)
        measured_at = record_date.replace(hour=7, minute=30, second=0).isoformat()
        glucose = random.randint(90, 115)
        payload = {
            "metric_name": "Blood Glucose",
            "value": str(glucose),
            "unit": "mg/dL",
            "source": "manual",
            "context": "fasting",
            "measured_at": measured_at,
        }
        resp = requests.post(url, json=payload)
        if resp.status_code == 201:
            results.append(f"  GLU {measured_at[:10]}: {glucose} mg/dL")

        # Weight (morning)
        measured_at = record_date.replace(hour=7, minute=0, second=0).isoformat()
        weight = random.uniform(70.0, 78.0)
        payload = {
            "metric_name": "Weight",
            "value": str(round(weight, 1)),
            "unit": "kg",
            "source": "manual",
            "context": "morning_reading",
            "measured_at": measured_at,
        }
        resp = requests.post(url, json=payload)
        if resp.status_code == 201:
            results.append(f"  WT {measured_at[:10]}: {weight:.1f} kg")

    for r in results:
        print(r)
    print(f"✅ Created {len(results)} metric records over {days} days")
    return results


def main():
    parser = argparse.ArgumentParser(description="Create sample patient with metrics")
    parser.add_argument("--api-url", default="http://localhost:8000", help="Backend API URL")
    args = parser.parse_args()

    global API_BASE
    API_BASE = args.api_url.rstrip("/")

    # Check API health
    try:
        resp = requests.get(f"{API_BASE}/health", timeout=5)
        print(f"API health: {resp.json()}")
    except Exception as e:
        print(f"⚠️  Cannot reach API at {API_BASE}: {e}")
        print("   Make sure the backend is running: uv run python -m backend.main")
        return

    # Create patient
    patient = create_patient()

    # Create metrics for the past 14 days
    print("\n📊 Creating health metrics (past 14 days)...")
    create_metrics(patient["patient_id"], days=14)

    print(f"\n✅ Sample patient ready!")
    print(f"   Patient ID: {patient['patient_id']}")
    print(f"   Name: {patient['name']}")
    print(f"   Age: {patient['age']}")
    print(f"\n   Use this patient_id to start a diagnostic conversation.")


if __name__ == "__main__":
    main()

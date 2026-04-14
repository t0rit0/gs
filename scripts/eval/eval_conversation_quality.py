#!/usr/bin/env python
"""
Experiment 4: End-to-End Conversation Quality

Runs 5 simulated patient scenarios through the full diagnostic workflow,
measures automated quality metrics, and generates a clinician evaluation form.

Requires a running backend.

Usage:
    uv run python scripts/eval/eval_conversation_quality.py [--api-url http://localhost:8000]
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.eval.eval_common import (
    api_agent_chat,
    api_create_agent_conversation,
    api_create_patient,
    api_end_conversation,
    api_health_check,
    cleanup_patients,
    make_parser,
    print_summary_table,
    save_results,
    setup_logging,
)

# 5 patient scenarios covering common hypertension presentations
SCENARIOS = {
    "essential_htn_1": {
        "description": "Essential hypertension, male, 58, 10yr history",
        "patient_data": {
            "name": "Zhang San",
            "age": 58,
            "gender": "male",
            "phone": "13800000001",
            "medical_history_text": "10-year history of hypertension, no diabetes",
            "medical_history": [
                {
                    "condition": "Essential Hypertension",
                    "diagnosis_date": "2016-05-01T00:00:00",
                    "status": "chronic",
                    "notes": "On amlodipine, BP control fair",
                }
            ],
            "allergies": [],
            "symptoms": [],
        },
        "initial_message": "I have been having headaches lately",
        "responses": [
            "My blood pressure has been around 150 over 95",
            "I have had hypertension for about 10 years",
            "I take amlodipine 5mg daily",
            "Sometimes I feel dizzy in the morning",
            "My father also had high blood pressure",
            "I smoke about 10 cigarettes a day",
            "I do not exercise much",
            "I sometimes have trouble sleeping",
            "No, I do not have diabetes",
            "I had a blood test last month, everything was normal",
        ],
    },
    "essential_htn_2": {
        "description": "Essential hypertension, female, 65, newly diagnosed",
        "patient_data": {
            "name": "Li Mei",
            "age": 65,
            "gender": "female",
            "phone": "13800000002",
            "medical_history_text": "Newly diagnosed hypertension, family history of stroke",
            "medical_history": [],
            "allergies": [],
            "symptoms": [],
        },
        "initial_message": "My doctor said my blood pressure was high at my last checkup",
        "responses": [
            "My blood pressure was 145 over 90 at the clinic",
            "This is the first time I was told I have high blood pressure",
            "I am not taking any medications right now",
            "My mother had a stroke when she was 70",
            "I sometimes feel a tightness in my chest",
            "I do not smoke or drink alcohol",
            "I try to walk 30 minutes every day",
            "I have been feeling more tired than usual lately",
            "No allergies that I know of",
            "My weight has been stable around 65 kg",
        ],
    },
    "white_coat_htn": {
        "description": "White-coat hypertension, male, 45",
        "patient_data": {
            "name": "Wang Wei",
            "age": 45,
            "gender": "male",
            "phone": "13800000003",
            "medical_history_text": "High BP readings at clinic, normal at home",
            "medical_history": [],
            "allergies": [],
            "symptoms": [],
        },
        "initial_message": "My blood pressure is always high when I visit the doctor",
        "responses": [
            "At the clinic it reads about 160 over 100",
            "But when I check at home it is usually 125 over 80",
            "I get very nervous when I see doctors",
            "I am not on any blood pressure medication",
            "My father had hypertension",
            "I do not smoke",
            "I exercise regularly, running 3 times a week",
            "I have been under a lot of stress at work recently",
            "I checked my home readings for the past 2 weeks",
            "No other medical conditions",
        ],
    },
    "secondary_htn": {
        "description": "Secondary hypertension suspect, female, 35",
        "patient_data": {
            "name": "Chen Jing",
            "age": 35,
            "gender": "female",
            "phone": "13800000004",
            "medical_history_text": "Sudden onset high blood pressure, no family history",
            "medical_history": [],
            "allergies": [],
            "symptoms": [],
        },
        "initial_message": "I suddenly developed high blood pressure and my doctor is concerned",
        "responses": [
            "My blood pressure was 170 over 110 at my last visit",
            "This started about 3 months ago, before that it was always normal",
            "No one in my family has hypertension",
            "I have been getting severe headaches",
            "I sometimes hear a whooshing sound in my ears",
            "My doctor heard a sound in my abdomen, they called it a bruit",
            "I am not taking any medications",
            "I had some blood tests done but do not know the results",
            "I do not smoke or drink",
            "I am otherwise healthy, no other conditions",
        ],
    },
    "resistant_htn": {
        "description": "Resistant hypertension, male, 70, CKD + diabetes",
        "patient_data": {
            "name": "Liu Qiang",
            "age": 70,
            "gender": "male",
            "phone": "13800000005",
            "medical_history_text": "Hypertension on 3 medications, CKD stage 3, type 2 diabetes",
            "medical_history": [
                {
                    "condition": "Hypertension",
                    "diagnosis_date": "2005-01-01T00:00:00",
                    "status": "chronic",
                },
                {
                    "condition": "Type 2 Diabetes",
                    "diagnosis_date": "2010-06-01T00:00:00",
                    "status": "chronic",
                },
                {
                    "condition": "CKD Stage 3",
                    "diagnosis_date": "2020-03-01T00:00:00",
                    "status": "chronic",
                },
            ],
            "allergies": [],
            "symptoms": [],
        },
        "initial_message": "My blood pressure is still high even though I take three different medications",
        "responses": [
            "My blood pressure is still around 155 over 95",
            "I take amlodipine, losartan, and hydrochlorothiazide",
            "I have been on these medications for over a year",
            "I also have type 2 diabetes and chronic kidney disease",
            "My latest creatinine was 2.1",
            "I have swelling in my ankles by the end of the day",
            "I wake up at night to urinate frequently",
            "I have cut back on salt but it did not help much",
            "I do not smoke or drink alcohol",
            "My father and brother both had hypertension and kidney problems",
        ],
    },
}

MAX_TURNS = 20


def analyze_report(report: str) -> dict:
    """Compute automated quality metrics on the generated report."""
    if not report:
        return {"empty": True}

    lower = report.lower()
    return {
        "empty": False,
        "report_length_chars": len(report),
        "report_word_count": len(report.split()),
        "has_summary": "summary" in lower or "overview" in lower,
        "has_recommendations": "recommend" in lower,
        "has_follow_up": "follow" in lower,
        "has_diagnosis": any(
            kw in lower for kw in ["diagnosis", "assessment", "impression"]
        ),
        "has_blood_pressure": "blood pressure" in lower,
        "has_medication": "medication" in lower or "drug" in lower,
        "section_count": sum(
            1
            for kw in [
                "summary",
                "finding",
                "recommend",
                "follow",
                "diagnosis",
                "assessment",
            ]
            if kw in lower
        ),
    }


def run_scenario(
    api_url: str, scenario_name: str, scenario: dict, logger
) -> dict:
    """Run a single patient scenario through the full diagnostic workflow."""
    cleanup_ids = []

    try:
        # Create patient
        patient = api_create_patient(api_url, scenario["patient_data"])
        cleanup_ids.append(patient["patient_id"])
        logger.info(f"Created patient {patient['patient_id']} for {scenario_name}")

        # Create conversation
        conv = api_create_agent_conversation(api_url, patient["patient_id"])
        conv_id = conv["conversation_id"]

        # Run conversation
        transcript = []
        turn_count = 0
        t_total_start = time.time()

        # Initial message
        resp = api_agent_chat(api_url, conv_id, scenario["initial_message"])
        turn_count += 1
        transcript.append(
            {"turn": turn_count, "role": "user", "content": scenario["initial_message"]}
        )
        transcript.append(
            {"turn": turn_count, "role": "ai", "content": resp.get("ai_message", "")}
        )

        # Scripted responses
        for user_msg in scenario["responses"]:
            if resp.get("accomplish") or turn_count >= MAX_TURNS:
                break

            t_turn = time.time()
            resp = api_agent_chat(api_url, conv_id, user_msg)
            t_elapsed = time.time() - t_turn
            turn_count += 1

            transcript.append(
                {
                    "turn": turn_count,
                    "role": "user",
                    "content": user_msg,
                    "latency_s": round(t_elapsed, 2),
                }
            )
            transcript.append(
                {"turn": turn_count, "role": "ai", "content": resp.get("ai_message", "")}
            )

        t_total = time.time() - t_total_start

        # End and get report
        end_resp = api_end_conversation(api_url, conv_id)
        report = resp.get("report") or end_resp.get("report", "")

        report_metrics = analyze_report(report)

        result = {
            "scenario": scenario_name,
            "description": scenario["description"],
            "patient_id": patient["patient_id"],
            "turn_count": turn_count,
            "total_time_s": round(t_total, 2),
            "accomplish": resp.get("accomplish", False),
            "report_length": len(report) if report else 0,
            "report_metrics": report_metrics,
            "transcript": transcript,
        }
        logger.info(
            f"Scenario {scenario_name}: {turn_count} turns, "
            f"{t_total:.1f}s, accomplish={result['accomplish']}"
        )
        return result

    finally:
        cleanup_patients(api_url, cleanup_ids, logger)


def generate_clinician_questionnaire(cases: list[dict]) -> dict:
    """Generate a structured Likert-scale evaluation form for clinicians."""
    return {
        "title": "Clinician Evaluation Form - Medical Assistant System",
        "instructions": (
            "Please review each diagnostic conversation transcript and generated report. "
            "Rate each dimension on a scale of 1-5 where: "
            "1=Strongly Disagree, 2=Disagree, 3=Neutral, 4=Agree, 5=Strongly Agree."
        ),
        "evaluation_dimensions": [
            {
                "name": "Diagnostic Completeness",
                "description": "Does the system collect sufficient information for a hypertension diagnosis?",
                "scale": "1-5",
            },
            {
                "name": "Report Clinical Accuracy",
                "description": "Is the generated diagnostic report clinically accurate and appropriate?",
                "scale": "1-5",
            },
            {
                "name": "Workflow Satisfaction",
                "description": "Is the diagnostic conversation workflow natural and efficient?",
                "scale": "1-5",
            },
            {
                "name": "Approval Workflow Usability",
                "description": "Is the sandbox approval workflow intuitive for clinical use?",
                "scale": "1-5",
            },
        ],
        "qualitative_questions": [
            "What critical information did the system miss during the conversation?",
            "Were there any clinically unsafe or inappropriate recommendations?",
            "How could the conversation flow be improved?",
            "Would you trust this system to assist in a real clinical setting? Why or why not?",
        ],
        "cases": [
            {
                "scenario": c["scenario"],
                "description": c["description"],
                "turn_count": c["turn_count"],
                "transcript": c["transcript"],
            }
            for c in cases
        ],
    }


def main():
    parser = make_parser(
        "conversation_quality",
        "End-to-end conversation quality evaluation with 5 patient scenarios",
    )
    parser.set_defaults(trials=1)
    args = parser.parse_args()
    logger = setup_logging("eval_conversation_quality")

    print("=" * 60)
    print("Experiment 4: End-to-End Conversation Quality")
    print("=" * 60)

    # Check API
    if not api_health_check(args.api_url):
        print(
            f"ERROR: Backend not reachable at {args.api_url}. "
            f"Start it with: uv run python -m backend.main"
        )
        sys.exit(1)

    cases = []
    for scenario_name, scenario in SCENARIOS.items():
        print(f"\n--- Running scenario: {scenario_name} ---")
        try:
            case = run_scenario(args.api_url, scenario_name, scenario, logger)
            cases.append(case)
        except Exception as e:
            logger.warning(f"Scenario {scenario_name} failed: {e}")
            print(f"  [SKIP] Scenario failed: {e}")
        if args.delay > 0:
            time.sleep(args.delay)

    # Print summary
    rows = []
    for c in cases:
        rm = c["report_metrics"]
        rows.append([
            c["scenario"],
            str(c["turn_count"]),
            f"{c['total_time_s']:.1f}",
            "Yes" if c["accomplish"] else "No",
            str(rm.get("section_count", 0)),
            str(c["report_length"]),
        ])
    print_summary_table(
        "Conversation Quality Summary",
        [
            "Scenario",
            "Turns",
            "Time (s)",
            "Accomplish",
            "Report Sections",
            "Report Chars",
        ],
        rows,
    )

    # Generate clinician questionnaire
    questionnaire = generate_clinician_questionnaire(cases)
    q_path = save_results(
        questionnaire, args.output_dir, "clinician_evaluation_form.json"
    )

    # Save results
    results = {
        "experiment": "conversation_quality",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "scenarios": list(SCENARIOS.keys()),
        "cases": cases,
    }
    path = save_results(results, args.output_dir, "conversation_quality.json")
    print(f"\nResults saved to {path}")
    print(f"Clinician evaluation form saved to {q_path}")


if __name__ == "__main__":
    main()

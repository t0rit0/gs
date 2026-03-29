"""
Unit tests for ReportMedicineService

Tests the XML parsing and pending medication creation.
Uses REAL database - no mocks per project TDD rules.
"""

import pytest
from datetime import date

from backend.database.base import Base, engine, SessionLocal
from backend.database.models import MedicationCard
from backend.services.report_medicine_service import (
    parse_medications_from_report,
    ReportMedicineService,
)


@pytest.fixture
def db():
    """Create a fresh database session for each test."""
    # Create tables
    Base.metadata.create_all(bind=engine)

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        # Drop all tables after test
        Base.metadata.drop_all(bind=engine)


class TestParseMedicationsFromReport:
    """Tests for parse_medications_from_report function."""

    def test_parse_single_medication(self):
        """Test parsing a report with one medication."""
        report = """
# 高血压诊断报告

## 药物建议

建议使用以下药物...

---MEDICATIONS---
<medications>
  <medication>
    <drug_name>氨氯地平</drug_name>
    <generic_name>Amlodipine</generic_name>
    <dose>5</dose>
    <dose_unit>mg</dose_unit>
    <route>口服</route>
    <frequency>一天一次</frequency>
    <duration_days>30</duration_days>
    <instructions>每日晨起服用</instructions>
  </medication>
</medications>
"""
        result = parse_medications_from_report(report)
        assert len(result) == 1
        assert result[0]["drug_name"] == "氨氯地平"
        assert result[0]["generic_name"] == "Amlodipine"
        assert result[0]["dose"] == 5.0
        assert result[0]["dose_unit"] == "mg"
        assert result[0]["route"] == "口服"
        assert result[0]["frequency"] == "一天一次"
        assert result[0]["duration_days"] == 30
        assert result[0]["instructions"] == "每日晨起服用"

    def test_parse_multiple_medications(self):
        """Test parsing a report with multiple medications."""
        report = """
# 诊断报告

## 药物建议

---MEDICATIONS---
<medications>
  <medication>
    <drug_name>氨氯地平</drug_name>
    <generic_name>Amlodipine</generic_name>
    <dose>5</dose>
    <dose_unit>mg</dose_unit>
    <route>口服</route>
    <frequency>一天一次</frequency>
    <duration_days>30</duration_days>
    <instructions>每日晨起服用</instructions>
  </medication>
  <medication>
    <drug_name>氢氯噻嗪</drug_name>
    <generic_name>Hydrochlorothiazide</generic_name>
    <dose>25</dose>
    <dose_unit>mg</dose_unit>
    <route>口服</route>
    <frequency>一天一次</frequency>
    <duration_days>30</duration_days>
    <instructions>与氨氯地平联合使用</instructions>
  </medication>
</medications>
"""
        result = parse_medications_from_report(report)
        assert len(result) == 2
        assert result[0]["drug_name"] == "氨氯地平"
        assert result[1]["drug_name"] == "氢氯噻嗪"

    def test_parse_empty_medications(self):
        """Test parsing a report with no medications."""
        report = """
# 诊断报告

## 药物建议

目前无需用药。

---MEDICATIONS---
<medications>
</medications>
"""
        result = parse_medications_from_report(report)
        assert len(result) == 0

    def test_parse_no_medications_section(self):
        """Test parsing a report without ---MEDICATIONS--- separator."""
        report = """
# 诊断报告

这是一份没有药物建议的报告。
"""
        result = parse_medications_from_report(report)
        assert len(result) == 0

    def test_parse_with_code_fence(self):
        """Test parsing when XML is wrapped in markdown code fence."""
        report = """
# 诊断报告

---MEDICATIONS---
```xml
<medications>
  <medication>
    <drug_name>美托洛尔</drug_name>
    <generic_name>Metoprolol</generic_name>
    <dose>25</dose>
    <dose_unit>mg</dose_unit>
    <route>口服</route>
    <frequency>一天两次</frequency>
    <duration_days>14</duration_days>
    <instructions>餐后服用</instructions>
  </medication>
</medications>
```
"""
        result = parse_medications_from_report(report)
        assert len(result) == 1
        assert result[0]["drug_name"] == "美托洛尔"
        assert result[0]["frequency"] == "一天两次"

    def test_parse_invalid_xml_returns_empty(self):
        """Test that invalid XML returns empty list."""
        report = """
# 诊断报告

---MEDICATIONS---
<medications>
  <medication>
    <drug_name>测试药品</drug_name>
    <dose>invalid</dose>
</medications>
"""
        result = parse_medications_from_report(report)
        assert len(result) == 0

    def test_parse_empty_report(self):
        """Test parsing empty string."""
        result = parse_medications_from_report("")
        assert len(result) == 0

    def test_parse_none_report(self):
        """Test parsing None."""
        result = parse_medications_from_report(None)
        assert len(result) == 0

    def test_parse_medication_with_zero_duration(self):
        """Test parsing medication with duration_days=0 (PRN)."""
        report = """
# 诊断报告

---MEDICATIONS---
<medications>
  <medication>
    <drug_name>布洛芬</drug_name>
    <generic_name>Ibuprofen</generic_name>
    <dose>200</dose>
    <dose_unit>mg</dose_unit>
    <route>口服</route>
    <frequency>按需服用</frequency>
    <duration_days>0</duration_days>
    <instructions>疼痛时服用，不超过每天3次</instructions>
  </medication>
</medications>
"""
        result = parse_medications_from_report(report)
        assert len(result) == 1
        assert result[0]["duration_days"] == 0

    def test_parse_medication_missing_optional_fields(self):
        """Test parsing medication with missing optional fields."""
        report = """
# 诊断报告

---MEDICATIONS---
<medications>
  <medication>
    <drug_name>阿司匹林</drug_name>
    <dose>100</dose>
    <dose_unit>mg</dose_unit>
    <route>口服</route>
    <frequency>一天一次</frequency>
    <duration_days>30</duration_days>
  </medication>
</medications>
"""
        result = parse_medications_from_report(report)
        assert len(result) == 1
        assert result[0]["drug_name"] == "阿司匹林"
        assert result[0]["generic_name"] == ""  # Default
        assert result[0]["instructions"] == ""  # Default


class TestCreatePendingMedications:
    """Tests for create_pending_medications method."""

    @pytest.fixture
    def patient_data(self, db):
        """Create a test patient."""
        from backend.database.models import Patient
        from datetime import datetime

        patient = Patient(
            name="测试患者",
            age=55,
            gender="male",
            phone="13800138000",
        )
        db.add(patient)
        db.commit()
        db.refresh(patient)
        return patient

    @pytest.fixture
    def conversation_data(self, db, patient_data):
        """Create a test conversation."""
        from backend.database.models import Conversation

        conversation = Conversation(
            patient_id=patient_data.patient_id,
            target="高血压诊断",
            status="completed",
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        return conversation

    def test_create_single_pending_card(self, db, patient_data, conversation_data):
        """Test creating a single pending medication card."""
        service = ReportMedicineService(db)

        medications = [{
            "drug_name": "氨氯地平",
            "generic_name": "Amlodipine",
            "dose": 5.0,
            "dose_unit": "mg",
            "route": "口服",
            "frequency": "一天一次",
            "duration_days": 30,
            "instructions": "每日晨起服用",
        }]

        cards = service.create_pending_medications(
            patient_id=patient_data.patient_id,
            conversation_id=conversation_data.conversation_id,
            report_id="test-report-id",
            medications=medications,
        )

        assert len(cards) == 1
        assert cards[0].drug_name == "氨氯地平"
        assert cards[0].status == "pending"
        assert cards[0].source == "ai_recommended"
        assert cards[0].patient_id == patient_data.patient_id

    def test_create_multiple_pending_cards(self, db, patient_data, conversation_data):
        """Test creating multiple pending medication cards."""
        service = ReportMedicineService(db)

        medications = [
            {
                "drug_name": "氨氯地平",
                "generic_name": "Amlodipine",
                "dose": 5.0,
                "dose_unit": "mg",
                "route": "口服",
                "frequency": "一天一次",
                "duration_days": 30,
                "instructions": "每日晨起服用",
            },
            {
                "drug_name": "氢氯噻嗪",
                "generic_name": "Hydrochlorothiazide",
                "dose": 25.0,
                "dose_unit": "mg",
                "route": "口服",
                "frequency": "一天一次",
                "duration_days": 30,
                "instructions": "与氨氯地平联合使用",
            },
        ]

        cards = service.create_pending_medications(
            patient_id=patient_data.patient_id,
            conversation_id=conversation_data.conversation_id,
            report_id="test-report-id",
            medications=medications,
        )

        assert len(cards) == 2
        assert all(c.status == "pending" for c in cards)
        assert all(c.source == "ai_recommended" for c in cards)

    def test_create_with_empty_medications(self, db, patient_data, conversation_data):
        """Test that empty medications list returns empty list."""
        service = ReportMedicineService(db)

        cards = service.create_pending_medications(
            patient_id=patient_data.patient_id,
            conversation_id=conversation_data.conversation_id,
            report_id="test-report-id",
            medications=[],
        )

        assert len(cards) == 0

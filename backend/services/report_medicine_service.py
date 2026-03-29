"""
Report Medicine Service

Parses structured medication XML from diagnostic reports
and creates pending MedicationCards for doctor review.
"""

import re
import logging
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional
from datetime import date

from sqlalchemy.orm import Session

from backend.database.models import MedicationCard

logger = logging.getLogger(__name__)

# Separator between markdown report and structured medication data
MEDICATIONS_SEPARATOR = "---MEDICATIONS---"


def parse_medications_from_report(report_text: str) -> List[Dict[str, Any]]:
    """
    Extract medication XML block from report text (module-level function).

    Looks for ---MEDICATIONS--- separator, extracts the XML block,
    and parses it into a list of medication dicts.

    Args:
        report_text: Full report text (markdown + XML block)

    Returns:
        List of medication dicts. Empty list if no medications or parse error.
    """
    if not report_text:
        return []

    # Find the separator
    sep_index = report_text.find(MEDICATIONS_SEPARATOR)
    if sep_index == -1:
        logger.debug("No ---MEDICATIONS--- separator found in report")
        return []

    # Extract everything after the separator
    xml_text = report_text[sep_index + len(MEDICATIONS_SEPARATOR):].strip()

    if not xml_text:
        logger.debug("Empty content after ---MEDICATIONS--- separator")
        return []

    # Remove markdown code fences if present (LLM may wrap in ```xml ... ```)
    xml_text = re.sub(r'^```xml\s*', '', xml_text)
    xml_text = re.sub(r'^```\s*', '', xml_text)
    xml_text = re.sub(r'```\s*$', '', xml_text)
    xml_text = xml_text.strip()

    if not xml_text:
        return []

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        logger.warning(f"Failed to parse medication XML: {e}")
        logger.debug(f"XML text was: {xml_text[:500]}")
        return []

    medications = []
    for med_elem in root.findall("medication"):
        try:
            med = _parse_medication_element(med_elem)
            if med:
                medications.append(med)
        except Exception as e:
            logger.warning(f"Failed to parse medication element: {e}")
            continue

    logger.info(f"Parsed {len(medications)} medications from report")
    return medications


def _parse_medication_element(elem: ET.Element) -> Optional[Dict[str, Any]]:
    """Parse a single <medication> XML element into a dict."""
    drug_name = _get_text(elem, "drug_name")
    if not drug_name:
        return None

    dose_str = _get_text(elem, "dose", "0")
    try:
        dose = float(dose_str)
    except (ValueError, TypeError):
        dose = 0.0

    duration_str = _get_text(elem, "duration_days", "0")
    try:
        duration_days = int(float(duration_str))
    except (ValueError, TypeError):
        duration_days = 0

    return {
        "drug_name": drug_name,
        "generic_name": _get_text(elem, "generic_name"),
        "dose": dose,
        "dose_unit": _get_text(elem, "dose_unit", "mg"),
        "route": _get_text(elem, "route", "口服"),
        "frequency": _get_text(elem, "frequency", "一天一次"),
        "duration_days": duration_days,
        "instructions": _get_text(elem, "instructions"),
    }


def _get_text(elem: ET.Element, tag: str, default: str = "") -> str:
    """Get text content of a child element, with default."""
    child = elem.find(tag)
    if child is not None and child.text:
        return child.text.strip()
    return default


class ReportMedicineService:
    """Service for extracting medications from diagnostic reports and creating pending cards."""

    def __init__(self, db: Session):
        self.db = db

    def parse_medications_from_report(self, report_text: str) -> List[Dict[str, Any]]:
        """Delegate to module-level function."""
        return parse_medications_from_report(report_text)

    def create_pending_medications(
        self,
        patient_id: str,
        conversation_id: str,
        report_id: str,
        medications: List[Dict[str, Any]],
    ) -> List[MedicationCard]:
        """
        Create pending MedicationCards from parsed medication data.

        Args:
            patient_id: Patient ID
            conversation_id: Conversation ID
            report_id: Report ID
            medications: List of medication dicts from parse_medications_from_report()

        Returns:
            List of created MedicationCard objects with status="pending"
        """
        from backend.services.medication_card_service import MedicationCardService

        if not medications:
            return []

        card_service = MedicationCardService(self.db)
        created_cards = []

        for med in medications:
            try:
                sig = {
                    "dose": med["dose"],
                    "dose_unit": med["dose_unit"],
                    "route": med["route"],
                    "frequency": med["frequency"],
                    "duration_days": med["duration_days"],
                }

                card = card_service.create_card(
                    patient_id=patient_id,
                    drug_name=med["drug_name"],
                    sig=sig,
                    generic_name=med.get("generic_name"),
                    instructions=med.get("instructions"),
                    prescribed_date=date.today(),
                    source="ai_recommended",
                    conversation_id=conversation_id,
                    report_id=report_id,
                )

                # Override status to "pending" (create_card sets "active" by default)
                card.status = "pending"
                self.db.commit()
                self.db.refresh(card)

                created_cards.append(card)
                logger.info(
                    f"Created pending medication card: {card.card_id} "
                    f"({med['drug_name']}) for patient {patient_id}"
                )

            except Exception as e:
                logger.error(f"Failed to create pending medication for {med.get('drug_name', 'unknown')}: {e}")
                continue

        return created_cards

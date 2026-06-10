from __future__ import annotations

import re
from dataclasses import dataclass

from .utils import text_sha256


HEADING_RE = re.compile(
    r"^(?P<head>[A-Za-z][A-Za-z0-9 /,()'._+\-]{1,90}|[A-Z][A-Z0-9 /,()'._+\-]{1,90}):(?:\s+.*)?$"
)

ALIASES = {
    "addendum": "addendum",
    "admission labs": "pertinent_results",
    "allergies": "allergies",
    "brief hospital course": "brief_hospital_course",
    "brief summary of hospital course": "brief_hospital_course",
    "chief complaint": "chief_complaint",
    "discharge": "discharge",
    "discharge condition": "discharge_condition",
    "discharge diagnosis": "discharge_diagnosis",
    "discharge diagnoses": "discharge_diagnosis",
    "discharge instructions": "discharge_instructions",
    "discharge labs": "pertinent_results",
    "discharge medications": "discharge_medications",
    "discharge disposition": "discharge_disposition",
    "family history": "family_history",
    "final diagnoses": "discharge_diagnosis",
    "findings": "radiology_findings",
    "follow-up needed for": "followup_instructions",
    "followup instructions": "followup_instructions",
    "history of present illness": "history_of_present_illness",
    "impression": "radiology_impression",
    "labs at discharge": "pertinent_results",
    "major surgical or invasive procedure": "major_procedure",
    "medications on admission": "medications_on_admission",
    "medications on discharge": "discharge_medications",
    "past medical history": "past_medical_history",
    "past medical history ": "past_medical_history",
    "pertinent results": "pertinent_results",
    "physical exam": "physical_exam",
    "physical examination": "physical_exam",
    "pmh": "past_medical_history",
    "service": "service",
    "social history": "social_history",
    "transitional issues": "transitional_issues",
}


@dataclass(frozen=True)
class NoteSection:
    section_name: str
    heading: str
    section_index: int
    start_char: int
    end_char: int
    text: str

    @property
    def text_hash(self) -> str:
        return text_sha256(self.text)


def normalize_heading(heading: str) -> str:
    cleaned = heading.strip().strip(":").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    key = cleaned.lower()
    if key in ALIASES:
        return ALIASES[key]
    key = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
    return key or "unnamed_section"


def _heading_matches(text: str) -> list[tuple[int, int, str]]:
    matches: list[tuple[int, int, str]] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        match = HEADING_RE.match(stripped)
        if match:
            head = match.group("head").strip()
            if _looks_like_heading(head):
                line_start = offset + line.find(stripped)
                line_end = offset + len(line)
                matches.append((line_start, line_end, head))
        offset += len(line)
    return matches


def _looks_like_heading(head: str) -> bool:
    lowered = head.lower().strip()
    if lowered in ALIASES:
        return True
    if head.isupper() and 2 <= len(head) <= 90:
        return True
    words = lowered.split()
    if not words or len(words) > 9:
        return False
    common = {"history", "discharge", "chief", "medications", "physical", "pertinent", "followup", "impression", "findings"}
    return bool(common.intersection(words))


def extract_sections(text: str) -> list[NoteSection]:
    if not text:
        return []
    matches = _heading_matches(text)
    sections: list[NoteSection] = []
    for index, (heading_start, heading_end, heading) in enumerate(matches):
        next_start = matches[index + 1][0] if index + 1 < len(matches) else len(text)
        section_text = text[heading_end:next_start].strip()
        if not section_text:
            continue
        sections.append(
            NoteSection(
                section_name=normalize_heading(heading),
                heading=heading,
                section_index=len(sections),
                start_char=heading_start,
                end_char=next_start,
                text=section_text,
            )
        )
    if sections:
        return sections
    stripped = text.strip()
    if not stripped:
        return []
    return [
        NoteSection(
            section_name="full_note",
            heading="FULL NOTE",
            section_index=0,
            start_char=0,
            end_char=len(text),
            text=stripped,
        )
    ]


def sections_to_dict(sections: list[NoteSection], max_chars: int | None = None) -> dict[str, str]:
    out: dict[str, str] = {}
    for section in sections:
        text = section.text if max_chars is None else section.text[:max_chars]
        if section.section_name in out:
            out[f"{section.section_name}_{section.section_index}"] = text
        else:
            out[section.section_name] = text
    return out

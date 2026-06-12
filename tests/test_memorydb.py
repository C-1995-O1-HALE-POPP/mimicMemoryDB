from __future__ import annotations

import csv
import gzip
from pathlib import Path

import duckdb
import pytest

import mimic_memory.build as build_module
from mimic_memory.build import BuildConfig, _insert_rows_fast, build_dataset
from mimic_memory.llm import LLMConfig
from mimic_memory.specs import DATASET_MIMIC_III, DATASET_MIMIC_IV
from mimic_memory.trajectory import TrajectoryConfig, load_trajectory
from mimic_memory.validation import validate_dataset


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_gz_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def test_insert_rows_fast_requires_polars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_module, "pl", None)
    db_path = tmp_path / "insert_requires_polars.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute("CREATE TABLE demo (dataset TEXT, row_id TEXT, value TEXT)")
        with pytest.raises(RuntimeError, match="Polars is required"):
            _insert_rows_fast(
                conn,
                "demo",
                ("dataset", "row_id", "value"),
                [("mimic-iv", "1", "alpha")],
            )
    finally:
        conn.close()


def make_mimic_iv(root: Path) -> None:
    write_csv(
        root / "hosp" / "patients.csv",
        ["subject_id", "gender", "anchor_age", "anchor_year", "dod", "dod_hosp", "dod_ssn"],
        [{"subject_id": "S1", "gender": "F", "anchor_age": "48", "anchor_year": "2020"}],
    )
    write_csv(
        root / "hosp" / "admissions.csv",
        [
            "subject_id",
            "hadm_id",
            "admittime",
            "dischtime",
            "deathtime",
            "admission_type",
            "admission_location",
            "discharge_location",
            "insurance",
            "language",
            "marital_status",
            "race",
            "edregtime",
            "edouttime",
            "hospital_expire_flag",
        ],
        [
            {
                "subject_id": "S1",
                "hadm_id": "H1",
                "admittime": "2020-01-01 00:00:00",
                "dischtime": "2020-01-03 00:00:00",
                "admission_type": "URGENT",
                "discharge_location": "HOME",
            },
            {
                "subject_id": "S1",
                "hadm_id": "H2",
                "admittime": "2020-02-01 00:00:00",
                "dischtime": "2020-02-02 00:00:00",
                "admission_type": "EW EMER.",
                "discharge_location": "HOME",
            },
        ],
    )
    write_csv(
        root / "hosp" / "labevents.csv",
        ["labevent_id", "subject_id", "hadm_id", "specimen_id", "itemid", "charttime", "storetime", "value", "valuenum", "valueuom", "flag", "priority", "comments"],
        [
            {
                "labevent_id": "L1",
                "subject_id": "S1",
                "hadm_id": "H1",
                "itemid": "50811",
                "charttime": "2020-01-01 02:00:00",
                "value": "7.1",
                "valuenum": "7.1",
                "valueuom": "g/dL",
                "flag": "abnormal",
            }
        ],
    )
    write_csv(
        root / "hosp" / "poe.csv",
        ["poe_id", "poe_seq", "subject_id", "hadm_id", "ordertime", "order_type", "order_subtype", "transaction_type", "order_status"],
        [
            {
                "poe_id": "POE1",
                "poe_seq": "1",
                "subject_id": "S1",
                "hadm_id": "H1",
                "ordertime": "2020-01-01 01:15:00",
                "order_type": "Lab",
                "order_status": "Active",
            }
        ],
    )
    write_csv(
        root / "hosp" / "poe_detail.csv",
        ["poe_id", "poe_seq", "subject_id", "field_name", "field_value"],
        [{"poe_id": "POE1", "poe_seq": "1", "subject_id": "S1", "field_name": "Specimen", "field_value": "Blood"}],
    )
    write_csv(
        root / "hosp" / "emar.csv",
        ["subject_id", "hadm_id", "emar_id", "emar_seq", "poe_id", "pharmacy_id", "charttime", "medication", "event_txt", "scheduletime", "storetime"],
        [
            {
                "subject_id": "S1",
                "hadm_id": "H1",
                "emar_id": "EMAR1",
                "emar_seq": "1",
                "poe_id": "POE1",
                "pharmacy_id": "PH1",
                "charttime": "2020-01-01 05:00:00",
                "medication": "Drug A",
                "event_txt": "Administered",
            }
        ],
    )
    write_csv(
        root / "hosp" / "emar_detail.csv",
        ["subject_id", "emar_id", "emar_seq", "parent_field_ordinal", "administration_type", "pharmacy_id", "dose_due", "dose_due_unit", "dose_given", "dose_given_unit", "product_code", "product_description"],
        [
            {
                "subject_id": "S1",
                "emar_id": "EMAR1",
                "emar_seq": "1",
                "parent_field_ordinal": "1",
                "administration_type": "Administered",
                "pharmacy_id": "PH1",
                "dose_due": "1",
                "dose_due_unit": "tab",
                "dose_given": "1",
                "dose_given_unit": "tab",
                "product_code": "DA",
                "product_description": "Drug A tablet",
            }
        ],
    )
    write_csv(
        root / "ed" / "edstays.csv",
        ["subject_id", "hadm_id", "stay_id", "intime", "outtime", "gender", "race", "arrival_transport", "disposition"],
        [
            {
                "subject_id": "S1",
                "hadm_id": "H1",
                "stay_id": "E1",
                "intime": "2020-01-01 00:30:00",
                "outtime": "2020-01-01 03:00:00",
                "disposition": "ADMITTED",
            }
        ],
    )
    write_csv(
        root / "ed" / "triage.csv",
        ["subject_id", "stay_id", "temperature", "heartrate", "resprate", "o2sat", "sbp", "dbp", "pain", "acuity", "chiefcomplaint"],
        [{"subject_id": "S1", "stay_id": "E1", "heartrate": "110", "acuity": "2", "chiefcomplaint": "pain"}],
    )
    write_csv(
        root / "note" / "discharge.csv",
        ["note_id", "subject_id", "hadm_id", "note_type", "note_seq", "charttime", "storetime", "text"],
        [
            {
                "note_id": "N1",
                "subject_id": "S1",
                "hadm_id": "H1",
                "note_type": "DS",
                "note_seq": "1",
                "charttime": "2020-01-03 00:00:00",
                "text": "Chief Complaint:\nPain\nBrief Hospital Course:\nImproved.\nDischarge Diagnosis:\nPain syndrome.",
            },
            {
                "note_id": "N2",
                "subject_id": "S1",
                "hadm_id": "H2",
                "note_type": "DS",
                "note_seq": "1",
                "charttime": "2020-02-02 00:00:00",
                "text": "No machine-readable headings in this note.",
            },
        ],
    )
    write_csv(
        root / "note" / "discharge_detail.csv",
        ["note_id", "subject_id", "field_name", "field_value", "field_ordinal"],
        [{"note_id": "N1", "subject_id": "S1", "field_name": "brief_hospital_course", "field_value": "Improved.", "field_ordinal": "1"}],
    )
    write_csv(
        root / "note" / "radiology.csv",
        ["note_id", "subject_id", "hadm_id", "note_type", "note_seq", "charttime", "storetime", "text"],
        [
            {
                "note_id": "R1",
                "subject_id": "S1",
                "hadm_id": "H1",
                "note_type": "RR",
                "note_seq": "1",
                "charttime": "2020-01-01 04:00:00",
                "text": "FINDINGS:\nClear lungs.\nIMPRESSION:\nNo acute disease.",
            }
        ],
    )
    write_csv(
        root / "note" / "radiology_detail.csv",
        ["note_id", "subject_id", "field_name", "field_value", "field_ordinal"],
        [{"note_id": "R1", "subject_id": "S1", "field_name": "impression", "field_value": "No acute disease.", "field_ordinal": "1"}],
    )
    write_csv(
        root / "icu" / "chartevents.csv",
        ["subject_id", "hadm_id", "stay_id", "caregiver_id", "charttime", "storetime", "itemid", "value", "valuenum", "valueuom", "warning"],
        [
            {
                "subject_id": "S1",
                "hadm_id": "H1",
                "stay_id": "I1",
                "caregiver_id": "C1",
                "charttime": "2020-01-01 06:00:00",
                "storetime": "2020-01-01 06:05:00",
                "itemid": "220045",
                "value": "88",
                "valuenum": "88",
                "valueuom": "bpm",
            },
            {
                "subject_id": "S1",
                "hadm_id": "H1",
                "stay_id": "I1",
                "caregiver_id": "C2",
                "charttime": "2020-01-01 06:00:00",
                "storetime": "2020-01-01 06:05:00",
                "itemid": "220045",
                "value": "89",
                "valuenum": "89",
                "valueuom": "bpm",
            },
        ],
    )


def make_mimic_iii(root: Path) -> None:
    write_gz_csv(
        root / "ADMISSIONS.csv.gz",
        [
            "ROW_ID",
            "SUBJECT_ID",
            "HADM_ID",
            "ADMITTIME",
            "DISCHTIME",
            "DEATHTIME",
            "ADMISSION_TYPE",
            "ADMISSION_LOCATION",
            "DISCHARGE_LOCATION",
            "INSURANCE",
            "LANGUAGE",
            "RELIGION",
            "MARITAL_STATUS",
            "ETHNICITY",
            "EDREGTIME",
            "EDOUTTIME",
            "DIAGNOSIS",
            "HOSPITAL_EXPIRE_FLAG",
            "HAS_CHARTEVENTS_DATA",
        ],
        [{"ROW_ID": "1", "SUBJECT_ID": "P1", "HADM_ID": "A1", "ADMITTIME": "2100-01-01 00:00:00", "DISCHTIME": "2100-01-02 00:00:00", "DIAGNOSIS": "FEVER"}],
    )
    write_gz_csv(
        root / "ICUSTAYS.csv.gz",
        ["ROW_ID", "SUBJECT_ID", "HADM_ID", "ICUSTAY_ID", "DBSOURCE", "FIRST_CAREUNIT", "LAST_CAREUNIT", "INTIME", "OUTTIME", "LOS"],
        [{"ROW_ID": "2", "SUBJECT_ID": "P1", "HADM_ID": "A1", "ICUSTAY_ID": "ICU1", "INTIME": "2100-01-01 01:00:00", "OUTTIME": "2100-01-01 20:00:00"}],
    )
    write_gz_csv(
        root / "CHARTEVENTS.csv.gz",
        ["ROW_ID", "SUBJECT_ID", "HADM_ID", "ICUSTAY_ID", "ITEMID", "CHARTTIME", "STORETIME", "CGID", "VALUE", "VALUENUM", "VALUEUOM", "WARNING", "ERROR", "RESULTSTATUS", "STOPPED"],
        [{"ROW_ID": "10", "SUBJECT_ID": "P1", "HADM_ID": "A1", "ICUSTAY_ID": "ICU1", "ITEMID": "220045", "CHARTTIME": "2100-01-01 02:00:00", "VALUE": "90", "VALUENUM": "90"}],
    )
    write_gz_csv(
        root / "NOTEEVENTS.csv.gz",
        ["ROW_ID", "SUBJECT_ID", "HADM_ID", "CHARTDATE", "CHARTTIME", "STORETIME", "CATEGORY", "DESCRIPTION", "CGID", "ISERROR", "TEXT"],
        [{"ROW_ID": "20", "SUBJECT_ID": "P1", "HADM_ID": "A1", "CHARTTIME": "2100-01-02 00:00:00", "CATEGORY": "Discharge summary", "DESCRIPTION": "Report", "TEXT": "Chief Complaint:\nFever\nDischarge Diagnosis:\nInfection"}],
    )


def test_build_mimic_iv_and_trajectory(tmp_path: Path) -> None:
    root = tmp_path / "mimic-iv"
    make_mimic_iv(root)
    db_path = tmp_path / "mimic_iv_memory.duckdb"
    stats = build_dataset(BuildConfig(DATASET_MIMIC_IV, root, db_path, batch_size=2, store_raw_json=True, materialize_event_memory=True))
    assert stats.visits == 2
    assert stats.unmapped_events == 0

    conn = duckdb.connect(str(db_path))
    try:
        triage = conn.execute("SELECT hadm_id, event_time FROM source_events WHERE source_table = 'ed.triage'").fetchone()
        assert triage == ("H1", "2020-01-01 00:30:00")
        patient = conn.execute("SELECT hadm_id, visit_ref, event_time FROM source_events WHERE source_table = 'hosp.patients'").fetchone()
        assert patient == ("", "V0", None)
        poe_detail = conn.execute("SELECT hadm_id, event_time FROM source_events WHERE source_table = 'hosp.poe_detail'").fetchone()
        assert poe_detail == ("H1", "2020-01-01 01:15:00")
        emar_detail = conn.execute("SELECT hadm_id, event_time FROM source_events WHERE source_table = 'hosp.emar_detail'").fetchone()
        assert emar_detail == ("H1", "2020-01-01 05:00:00")
        event_payload = conn.execute("SELECT content_json FROM memory_entries WHERE memory_type = 'event' AND object_id = 'hosp.labevents:labevent_id=L1'").fetchone()[0]
        assert '"visit_ref": "V1"' in event_payload
        assert '"content":' in event_payload
        chart_object_ids = [
            row[0]
            for row in conn.execute(
                "SELECT object_id FROM source_events WHERE source_table = 'icu.chartevents' ORDER BY object_id"
            ).fetchall()
        ]
        assert len(chart_object_ids) == 2
        assert all("source_row_number=" in object_id for object_id in chart_object_ids)
        assert len(set(chart_object_ids)) == 2
        sections = dict(conn.execute("SELECT section_name, COUNT(*) FROM note_sections GROUP BY section_name").fetchall())
        assert sections["chief_complaint"] == 1
        assert sections["brief_hospital_course"] == 1
    finally:
        conn.close()

    result = load_trajectory(
        TrajectoryConfig(
            dataset=DATASET_MIMIC_IV,
            db_path=db_path,
            hadm_id="H1",
            object_id="hosp.labevents:labevent_id=L1",
            timestamp="2020-01-01 02:00:00",
            end_time="2020-01-03 00:00:00",
            llm=LLMConfig(enabled=False),
        )
    )
    assert result["subject_id"] == "S1"
    assert len(result["event_memory"]) >= 3
    assert result["longmedbench_format"]["event_memory"][0].keys() >= {"event_id", "event_type", "timestamp", "visit_ref", "content"}
    assert result["longmedbench_format"]["context_memory"]["messages"][0]["role"] == "system"
    assert any("Chief Complaint:" in item["text"] for item in result["longmedbench_format"]["note_memory"])
    assert any(item["memory_type"] == "context" for item in result["context_memory"])
    validation = validate_dataset(DATASET_MIMIC_IV, db_path)
    assert validation["table_counts"]["source_events"] >= 8
    assert validation["duplicate_anchor_groups"] == 0


def test_build_mimic_iii_preserves_icustay(tmp_path: Path) -> None:
    root = tmp_path / "mimic-iii"
    make_mimic_iii(root)
    db_path = tmp_path / "mimic_iii_memory.duckdb"
    stats = build_dataset(BuildConfig(DATASET_MIMIC_III, root, db_path, batch_size=2, store_raw_json=True))
    assert stats.visits == 1

    conn = duckdb.connect(str(db_path))
    try:
        raw_json = conn.execute("SELECT raw_json FROM source_events WHERE object_id = 'mimic_iii.chartevents:row_id=10'").fetchone()[0]
        assert '"icustay_id": "ICU1"' in raw_json
    finally:
        conn.close()

    result = load_trajectory(
        TrajectoryConfig(
            dataset=DATASET_MIMIC_III,
            db_path=db_path,
            hadm_id="A1",
            object_id="mimic_iii.chartevents:row_id=10",
            timestamp="2100-01-01 02:00:00",
            end_time="2100-01-02 00:00:00",
            llm=LLMConfig(enabled=False),
        )
    )
    assert result["subject_id"] == "P1"
    assert any("Discharge Diagnosis" in item["content_text"] or "discharge_diagnosis" in item["content_text"] for item in result["note_memory"])


def test_lazy_llm_cache_for_regex_insufficient_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "mimic-iv"
    make_mimic_iv(root)
    db_path = tmp_path / "mimic_iv_memory.duckdb"
    build_dataset(BuildConfig(DATASET_MIMIC_IV, root, db_path, batch_size=2))

    calls = {"n": 0}

    def fake_call(config: LLMConfig, prompt: str) -> dict:
        calls["n"] += 1
        return {
            "raw_response": {"id": "fake"},
            "content": '{"messages":[{"role":"user","content":"Converted note feedback","payload":{"summary":"converted"}}]}',
            "parsed": {"messages": [{"role": "user", "content": "Converted note feedback", "payload": {"summary": "converted"}}]},
        }

    monkeypatch.setattr("mimic_memory.trajectory.call_openai_compatible", fake_call)
    monkeypatch.setenv("TEST_API_KEY", "secret")
    cfg = TrajectoryConfig(
        dataset=DATASET_MIMIC_IV,
        db_path=db_path,
        hadm_id="H2",
        object_id="note.discharge:note_id=N2",
        timestamp="2020-02-02 00:00:00",
        llm=LLMConfig(base_url="http://example.test/v1", model="fake-model", api_key_env="TEST_API_KEY", enabled=True),
    )
    first = load_trajectory(cfg)
    second = load_trajectory(cfg)
    assert calls["n"] == 1
    assert first["cache"]["llm_calls"] == 1
    assert second["cache"]["cache_hits"] >= 1
    assert any(item["content_text"] == "Converted note feedback" for item in second["context_memory"])

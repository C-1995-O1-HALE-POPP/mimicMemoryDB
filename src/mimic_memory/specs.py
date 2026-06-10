from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .utils import default_root


DATASET_MIMIC_IV = "mimic-iv"
DATASET_MIMIC_III = "mimic-iii"
DATASETS = (DATASET_MIMIC_IV, DATASET_MIMIC_III)


@dataclass(frozen=True)
class SourceSpec:
    source_table: str
    relative_path: str
    event_type: str
    action_type: str
    object_fields: tuple[str, ...]
    time_fields: tuple[str, ...]
    parameter_fields: tuple[str, ...] = ()
    observation_fields: tuple[str, ...] = ()
    subject_field: str = "subject_id"
    hadm_field: str = "hadm_id"
    note_text_field: str | None = None
    ed_stay_hadm: bool = False
    visit_time_fallback: str | None = None
    requires_hadm: bool = True
    allow_null_time: bool = False
    parent_lookup: str | None = None
    parent_key_fields: tuple[str, ...] = ()


def default_mimic_iv_root() -> Path:
    return default_root([Path("/data/zihanxu/mimic-iv"), Path("/home/zihanxu/zihanxu/mimic-iv")])


def default_mimic_iii_root() -> Path:
    return default_root([Path("/data/zihanxu/mimic-iii"), Path("/home/zihanxu/zihanxu/mimic-iii")])


MIMIC_IV_SPECS: tuple[SourceSpec, ...] = (
    SourceSpec("hosp.admissions", "hosp/admissions.csv", "admission", "admission", ("hadm_id",), ("admittime",), ("admission_type", "admission_location", "insurance", "language", "marital_status", "race"), ("diagnosis",)),
    SourceSpec("hosp.transfers", "hosp/transfers.csv", "transfer", "transfer", ("transfer_id",), ("intime", "outtime"), ("eventtype", "careunit"), ()),
    SourceSpec("hosp.labevents", "hosp/labevents.csv", "lab", "lab_test", ("labevent_id",), ("charttime", "storetime"), ("itemid", "specimen_id", "priority"), ("value", "valuenum", "valueuom", "flag", "comments")),
    SourceSpec("hosp.microbiologyevents", "hosp/microbiologyevents.csv", "microbiology", "microbiology_test", ("microevent_id",), ("charttime", "chartdate", "storetime", "storedate"), ("spec_itemid", "spec_type_desc", "test_itemid", "test_name"), ("org_name", "ab_name", "interpretation", "comments", "quantity")),
    SourceSpec("hosp.pharmacy", "hosp/pharmacy.csv", "pharmacy", "medication_order", ("pharmacy_id",), ("starttime", "entertime", "verifiedtime", "stoptime"), ("medication", "route", "frequency", "proc_type", "status"), ("dispensation",)),
    SourceSpec("hosp.prescriptions", "hosp/prescriptions.csv", "prescription", "medication_order", ("pharmacy_id", "poe_id", "poe_seq"), ("starttime", "stoptime"), ("drug_type", "drug", "dose_val_rx", "dose_unit_rx", "route"), ("prod_strength",)),
    SourceSpec("hosp.poe", "hosp/poe.csv", "provider_order", "provider_order", ("poe_id", "poe_seq"), ("ordertime",), ("order_type", "order_subtype", "transaction_type", "order_status"), ()),
    SourceSpec("hosp.services", "hosp/services.csv", "service", "service_transfer", ("hadm_id", "transfertime"), ("transfertime",), ("prev_service", "curr_service"), ()),
    SourceSpec("hosp.procedures_icd", "hosp/procedures_icd.csv", "procedure_code", "procedure", ("hadm_id", "seq_num", "icd_code", "icd_version"), ("chartdate",), ("icd_code", "icd_version", "seq_num"), (), visit_time_fallback="dischtime"),
    SourceSpec("hosp.diagnoses_icd", "hosp/diagnoses_icd.csv", "diagnosis_code", "diagnosis", ("hadm_id", "seq_num", "icd_code", "icd_version"), (), ("icd_code", "icd_version", "seq_num"), (), visit_time_fallback="dischtime"),
    SourceSpec("hosp.hcpcsevents", "hosp/hcpcsevents.csv", "hcpcs_code", "billing_procedure", ("hadm_id", "chartdate", "seq_num", "hcpcs_cd"), ("chartdate",), ("hcpcs_cd", "seq_num", "short_description"), (), visit_time_fallback="dischtime"),
    SourceSpec("hosp.drgcodes", "hosp/drgcodes.csv", "drg_code", "billing_group", ("hadm_id", "drg_type", "drg_code"), (), ("drg_type", "drg_code", "description", "drg_severity", "drg_mortality"), (), visit_time_fallback="dischtime"),
    SourceSpec("hosp.emar", "hosp/emar.csv", "emar", "medication_administration", ("emar_id", "emar_seq"), ("charttime", "scheduletime", "storetime"), ("medication", "event_txt", "poe_id", "pharmacy_id"), ()),
    SourceSpec("hosp.emar_detail", "hosp/emar_detail.csv", "emar_detail", "medication_administration_detail", ("emar_id", "emar_seq", "parent_field_ordinal", "pharmacy_id", "product_code"), ("charttime", "scheduletime", "storetime"), ("administration_type", "route", "dose_due", "dose_due_unit", "dose_given", "dose_given_unit", "product_amount_given", "product_unit", "product_code", "product_description", "site", "side"), ("complete_dose_not_given", "infusion_complete", "will_remainder_of_dose_be_given"), parent_lookup="hosp.emar", parent_key_fields=("emar_id", "emar_seq")),
    SourceSpec("hosp.omr", "hosp/omr.csv", "omr", "outpatient_measurement", ("subject_id", "chartdate", "seq_num", "result_name"), ("chartdate",), ("result_name",), ("result_value",), hadm_field="", visit_time_fallback=None, requires_hadm=False),
    SourceSpec("hosp.patients", "hosp/patients.csv", "patient_demographics", "patient_demographics", ("subject_id",), (), ("gender", "anchor_age", "anchor_year", "dod", "dod_hosp", "dod_ssn"), (), hadm_field="", requires_hadm=False, allow_null_time=True),
    SourceSpec("icu.icustays", "icu/icustays.csv", "icu_stay", "icu_stay", ("stay_id",), ("intime", "outtime"), ("first_careunit", "last_careunit", "los"), ()),
    SourceSpec("icu.chartevents", "icu/chartevents.csv", "icu_chart", "icu_observation", ("stay_id", "charttime", "itemid", "storetime"), ("charttime", "storetime"), ("itemid", "caregiver_id"), ("value", "valuenum", "valueuom", "warning")),
    SourceSpec("icu.inputevents", "icu/inputevents.csv", "icu_input", "icu_input", ("stay_id", "starttime", "itemid", "orderid", "linkorderid"), ("starttime", "endtime", "storetime"), ("itemid", "ordercategoryname", "amount", "amountuom", "rate", "rateuom"), ("statusdescription",)),
    SourceSpec("icu.outputevents", "icu/outputevents.csv", "icu_output", "icu_output", ("stay_id", "charttime", "itemid", "storetime"), ("charttime", "storetime"), ("itemid",), ("value", "valueuom")),
    SourceSpec("icu.procedureevents", "icu/procedureevents.csv", "icu_procedure", "procedure", ("stay_id", "starttime", "itemid", "orderid", "linkorderid"), ("starttime", "endtime", "storetime"), ("itemid", "value", "valueuom", "location", "locationcategory"), ("statusdescription",)),
    SourceSpec("icu.datetimeevents", "icu/datetimeevents.csv", "icu_datetime", "icu_datetime_event", ("stay_id", "charttime", "itemid", "storetime"), ("charttime", "storetime"), ("itemid",), ("value", "valueuom", "warning")),
    SourceSpec("icu.ingredientevents", "icu/ingredientevents.csv", "icu_ingredient", "icu_ingredient", ("stay_id", "starttime", "itemid", "orderid", "linkorderid"), ("starttime", "endtime", "storetime"), ("itemid", "amount", "amountuom", "rate", "rateuom"), ("statusdescription",)),
    SourceSpec("ed.edstays", "ed/edstays.csv", "ed_stay", "ed_stay", ("stay_id",), ("intime", "outtime"), ("arrival_transport", "disposition", "gender", "race"), ()),
    SourceSpec("ed.triage", "ed/triage.csv", "ed_triage", "triage", ("stay_id",), (), ("temperature", "heartrate", "resprate", "o2sat", "sbp", "dbp", "pain", "acuity"), ("chiefcomplaint",), ed_stay_hadm=True, visit_time_fallback="ed_intime"),
    SourceSpec("ed.vitalsign", "ed/vitalsign.csv", "ed_vital", "vital_sign", ("stay_id", "charttime"), ("charttime",), ("temperature", "heartrate", "resprate", "o2sat", "sbp", "dbp", "rhythm", "pain"), (), ed_stay_hadm=True),
    SourceSpec("ed.diagnosis", "ed/diagnosis.csv", "ed_diagnosis", "diagnosis", ("stay_id", "seq_num", "icd_code", "icd_version"), (), ("icd_code", "icd_version", "icd_title", "seq_num"), (), ed_stay_hadm=True, visit_time_fallback="ed_outtime"),
    SourceSpec("ed.medrecon", "ed/medrecon.csv", "ed_medrecon", "medication_reconciliation", ("stay_id", "charttime", "name", "gsn"), ("charttime",), ("name", "gsn", "ndc", "etcdescription"), (), ed_stay_hadm=True),
    SourceSpec("ed.pyxis", "ed/pyxis.csv", "ed_pyxis", "medication_dispense", ("stay_id", "charttime", "med_rn", "name"), ("charttime",), ("name", "gsn", "gsn_rn"), (), ed_stay_hadm=True),
    SourceSpec("hosp.poe_detail", "hosp/poe_detail.csv", "provider_order_detail", "provider_order_detail", ("poe_id", "poe_seq", "field_name"), ("ordertime",), ("field_name", "field_value"), (), parent_lookup="hosp.poe", parent_key_fields=("poe_id", "poe_seq")),
    SourceSpec("note.discharge", "note/discharge.csv", "discharge_note", "note", ("note_id",), ("charttime", "storetime"), ("note_type", "note_seq"), ("text",), note_text_field="text"),
    SourceSpec("note.discharge_detail", "note/discharge_detail.csv", "discharge_note_detail", "note_detail", ("note_id", "field_name", "field_ordinal"), ("charttime", "storetime"), ("field_name", "field_ordinal"), ("field_value",), parent_lookup="note.discharge", parent_key_fields=("note_id",)),
    SourceSpec("note.radiology", "note/radiology.csv", "radiology_note", "imaging", ("note_id",), ("charttime", "storetime"), ("note_type", "note_seq"), ("text",), note_text_field="text"),
    SourceSpec("note.radiology_detail", "note/radiology_detail.csv", "radiology_note_detail", "imaging_detail", ("note_id", "field_name", "field_ordinal"), ("charttime", "storetime"), ("field_name", "field_ordinal"), ("field_value",), parent_lookup="note.radiology", parent_key_fields=("note_id",)),
)


MIMIC_III_SPECS: tuple[SourceSpec, ...] = (
    SourceSpec("mimic_iii.admissions", "ADMISSIONS.csv.gz", "admission", "admission", ("hadm_id",), ("admittime",), ("admission_type", "admission_location", "insurance", "language", "religion", "marital_status", "ethnicity"), ("diagnosis",)),
    SourceSpec("mimic_iii.transfers", "TRANSFERS.csv.gz", "transfer", "transfer", ("row_id",), ("intime", "outtime"), ("eventtype", "prev_careunit", "curr_careunit"), ()),
    SourceSpec("mimic_iii.labevents", "LABEVENTS.csv.gz", "lab", "lab_test", ("row_id",), ("charttime",), ("itemid",), ("value", "valuenum", "valueuom", "flag")),
    SourceSpec("mimic_iii.microbiologyevents", "MICROBIOLOGYEVENTS.csv.gz", "microbiology", "microbiology_test", ("row_id",), ("charttime", "chartdate"), ("spec_itemid", "spec_type_desc"), ("org_name", "ab_name", "interpretation")),
    SourceSpec("mimic_iii.prescriptions", "PRESCRIPTIONS.csv.gz", "prescription", "medication_order", ("row_id",), ("startdate", "enddate"), ("drug_type", "drug", "drug_name_poe", "drug_name_generic", "dose_val_rx", "dose_unit_rx", "route"), ("prod_strength",)),
    SourceSpec("mimic_iii.procedures_icd", "PROCEDURES_ICD.csv.gz", "procedure_code", "procedure", ("row_id",), (), ("seq_num", "icd9_code"), (), visit_time_fallback="dischtime"),
    SourceSpec("mimic_iii.diagnoses_icd", "DIAGNOSES_ICD.csv.gz", "diagnosis_code", "diagnosis", ("row_id",), (), ("seq_num", "icd9_code"), (), visit_time_fallback="dischtime"),
    SourceSpec("mimic_iii.noteevents", "NOTEEVENTS.csv.gz", "note", "note", ("row_id",), ("charttime", "chartdate", "storetime"), ("category", "description", "cgid", "iserror"), ("text",), note_text_field="text"),
    SourceSpec("mimic_iii.icustays", "ICUSTAYS.csv.gz", "icu_stay", "icu_stay", ("icustay_id",), ("intime", "outtime"), ("dbsource", "first_careunit", "last_careunit", "los"), ()),
    SourceSpec("mimic_iii.chartevents", "CHARTEVENTS.csv.gz", "icu_chart", "icu_observation", ("row_id",), ("charttime", "storetime"), ("icustay_id", "itemid", "cgid"), ("value", "valuenum", "valueuom", "warning", "error", "resultstatus", "stopped")),
    SourceSpec("mimic_iii.inputevents_cv", "INPUTEVENTS_CV.csv.gz", "icu_input", "icu_input", ("row_id",), ("charttime", "storetime"), ("icustay_id", "itemid", "amount", "amountuom", "rate", "rateuom", "orderid", "linkorderid"), ("stopped", "newbottle")),
    SourceSpec("mimic_iii.inputevents_mv", "INPUTEVENTS_MV.csv.gz", "icu_input", "icu_input", ("row_id",), ("starttime", "endtime", "storetime"), ("icustay_id", "itemid", "amount", "amountuom", "rate", "rateuom", "orderid", "linkorderid"), ("statusdescription",)),
    SourceSpec("mimic_iii.outputevents", "OUTPUTEVENTS.csv.gz", "icu_output", "icu_output", ("row_id",), ("charttime", "storetime"), ("icustay_id", "itemid"), ("value", "valueuom", "iserror")),
    SourceSpec("mimic_iii.procedureevents_mv", "PROCEDUREEVENTS_MV.csv.gz", "icu_procedure", "procedure", ("row_id",), ("starttime", "endtime", "storetime"), ("icustay_id", "itemid", "value", "valueuom", "location", "locationcategory"), ("statusdescription",)),
    SourceSpec("mimic_iii.datetimeevents", "DATETIMEEVENTS.csv.gz", "icu_datetime", "icu_datetime_event", ("row_id",), ("charttime", "storetime"), ("icustay_id", "itemid"), ("value", "valueuom", "warning", "error")),
    SourceSpec("mimic_iii.services", "SERVICES.csv.gz", "service", "service_transfer", ("row_id",), ("transfertime",), ("prev_service", "curr_service"), ()),
    SourceSpec("mimic_iii.callout", "CALLOUT.csv.gz", "callout", "callout", ("row_id",), ("createtime", "updatetime", "acknowledgetime", "outcometime", "firstreservationtime", "currentreservationtime"), ("callout_service", "curr_careunit", "callout_status"), ("callout_outcome",)),
    SourceSpec("mimic_iii.drgcodes", "DRGCODES.csv.gz", "drg_code", "billing_group", ("row_id",), (), ("drg_type", "drg_code", "description", "drg_severity", "drg_mortality"), (), visit_time_fallback="dischtime"),
    SourceSpec("mimic_iii.cptevents", "CPTEVENTS.csv.gz", "cpt_code", "billing_procedure", ("row_id",), ("chartdate",), ("cpt_cd", "cpt_number", "sectionheader", "subsectionheader", "description"), (), visit_time_fallback="dischtime"),
)


def specs_for(dataset: str) -> tuple[SourceSpec, ...]:
    if dataset == DATASET_MIMIC_IV:
        return MIMIC_IV_SPECS
    if dataset == DATASET_MIMIC_III:
        return MIMIC_III_SPECS
    raise ValueError(f"unknown dataset: {dataset}")

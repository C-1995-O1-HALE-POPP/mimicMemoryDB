# MIMIC MemoryDB

Build LongMedBench-style memory databases from local MIMIC-III and MIMIC-IV
CSV files. The build step stores raw provenance, event memory, note memory, and
regex-derived note structure. LLM-based context conversion is performed lazily
at trajectory query time and cached inside each DuckDB file.

Generated databases contain credentialed clinical text and are ignored by git.

## Memory Format

The trajectory output keeps detailed database rows and also includes
`longmedbench_format`, which is aligned with the previous benchmark artifacts:

- `longmedbench_format.event_memory`: a list of events shaped as
  `event_id`, `event_type`, `timestamp`, `visit_ref`, and `content`.
- `longmedbench_format.note_memory`: full note text plus regex-extracted
  sections for discharge/radiology notes.
- `longmedbench_format.context_memory`: an OpenAI-style `messages` object with
  `patient_id`, `visit_id`, `token_usage`, `source`, and `build_cfg`.

Context memory does not call an LLM during full preprocessing. Query-time
conversion first uses deterministic regex/templates; full-note LLM conversion is
only attempted on cache miss when an OpenAI-compatible endpoint is configured.

`object_id` values are source-qualified so they can be reused as trajectory
anchors without cross-table collisions, for example
`hosp.labevents:labevent_id=...` or
`icu.chartevents:charttime=...|itemid=...|source_row_number=...`. Composite
keys include `source_row_number` because some MIMIC-IV tables contain repeated
rows under the clinically meaningful key fields. The original key fields and
the row discriminator are preserved in `object_key_json` and
`content.object_key`.

## MIMIC-IV Event Coverage

MIMIC-IV event memory is table-driven rather than restricted to a fixed enum.
Current event sources include:

- `hosp`: `admissions`, `transfers`, `labevents`, `microbiologyevents`,
  `pharmacy`, `prescriptions`, `poe`, `poe_detail`, `emar`, `emar_detail`,
  `services`, `procedures_icd`, `diagnoses_icd`, `drgcodes`, `hcpcsevents`,
  `omr`, `patients`
- `icu`: `icustays`, `chartevents`, `datetimeevents`, `inputevents`,
  `ingredientevents`, `outputevents`, `procedureevents`
- `ed`: `edstays`, `triage`, `vitalsign`, `diagnosis`, `medrecon`, `pyxis`
- `note`: `discharge`, `discharge_detail`, `radiology`, `radiology_detail`

Dictionary tables are used for enrichment and are not emitted as standalone
clinical events.

Detail tables such as `poe_detail`, `emar_detail`, and note detail tables are
mapped back to their parent rows for `hadm_id` and timestamp recovery. Full
builds perform this parent lookup through temporary DuckDB lookup tables rather
than loading multi-GB parent CSVs into Python memory.

## Commands

```bash
mimic-memory build --dataset all
mimic-memory validate --dataset mimic-iv
mimic-memory trajectory --dataset mimic-iv --hadm-id 123 --object-id 456 --timestamp "2134-01-01 12:00:00" --no-llm
```

Small local smoke tests against the credentialed data:

```bash
PYTHONPATH=src python3 -m mimic_memory build --dataset mimic-iv --limit-per-table 3 --db-path /tmp/mimic_iv_memory_sample.duckdb
PYTHONPATH=src python3 -m mimic_memory validate --dataset mimic-iv --db-path /tmp/mimic_iv_memory_sample.duckdb
PYTHONPATH=src python3 -m mimic_memory build --dataset mimic-iii --limit-per-table 3 --db-path /tmp/mimic_iii_memory_sample.duckdb
PYTHONPATH=src python3 -m mimic_memory validate --dataset mimic-iii --db-path /tmp/mimic_iii_memory_sample.duckdb
```

Default paths:

- MIMIC-IV: `/data/zihanxu/mimic-iv`, falling back to `/home/zihanxu/zihanxu/mimic-iv`
- MIMIC-III: `/data/zihanxu/mimic-iii`, falling back to `/home/zihanxu/zihanxu/mimic-iii`
- Databases: `data/memory_dbs/`

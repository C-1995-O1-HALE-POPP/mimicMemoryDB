# LongMedBench-style MIMIC MemoryDB Report

Date: 2026-06-09

## 1. Objective

This implementation builds two local DuckDB memory databases, one for MIMIC-IV
and one for MIMIC-III, following the LongMedBench memory organization while
aligning the output shape with the previous benchmark system:

- `bench_data/patients_sequence/*` maps to `EventMemory`.
- `tasks/agentic_decision/context/*` maps to `ContextMemory`.
- `NoteMemory` keeps the full admission/discharge/radiology note text, plus
  regex-extracted sections when available.

The query API uses an anchor of `hadm_id + object_id + timestamp`, resolves the
corresponding subject, and returns a complete patient-level memory trajectory
from the first known patient event to the requested end timestamp unless an
explicit start/end window is supplied.

The implementation intentionally does not perform LongMedBench patient
screening, visit screening, or event-type filtering. Table coverage is defined
by source table specs and is broad rather than limited to a small event enum.

## 2. Implemented Files

- `src/mimic_memory/specs.py`: dataset roots and table-level source specs.
- `src/mimic_memory/build.py`: CSV-to-DuckDB builder, parent joins, memory
  materialization, note parsing integration.
- `src/mimic_memory/schema.py`: DuckDB schema and indexes.
- `src/mimic_memory/trajectory.py`: anchor resolution, trajectory retrieval,
  LongMedBench-compatible rendering, lazy context conversion and cache lookup.
- `src/mimic_memory/note_parser.py`: regex section extraction for clinical
  notes.
- `src/mimic_memory/llm.py`: OpenAI-compatible lazy LLM client.
- `src/mimic_memory/validation.py`: database health checks.
- `src/mimic_memory/cli.py`: command-line interface.
- `tests/test_memorydb.py`: synthetic MIMIC-IV/MIMIC-III tests and lazy LLM
  cache test.

## 3. Architecture Diagram

```mermaid
flowchart TB
    subgraph RawData["Raw credentialed data"]
        M4["MIMIC-IV CSV\nhosp / icu / ed / note"]
        M3["MIMIC-III CSV.GZ\nadmissions / events / notes"]
        REF["Legacy benchmark reference\nEventMemory + ContextMemory formats"]
    end

    subgraph Build["Build phase: no LLM calls"]
        SPECS["SourceSpec registry\nall supported event tables"]
        VISITS["Visit loader\nsubject_id, hadm_id, V-index"]
        MAP["Parent/time mapping\nED stay -> hadm_id\npoe/emar/note detail -> parent"]
        ID["Anchor identity\nsource-qualified object_id\n+ source_row_number for composite keys"]
        EVENT["EventMemory materialization"]
        NOTE["NoteMemory materialization\nfull text + regex sections"]
        REGEXCTX["Deterministic ContextMemory\nregex/template only"]
    end

    subgraph DB["DuckDB memory database"]
        T1["visits"]
        T2["source_events"]
        T3["memory_entries"]
        T4["note_sections"]
        T5["context_conversion_cache"]
        T6["unmapped_events"]
    end

    subgraph Query["Query phase"]
        ANCHOR["Input anchor\nhadm_id + object_id + timestamp"]
        TRAJ["Patient memory trajectory\nstart_time -> end_time"]
        CACHE{"Context cache hit?"}
        LLM["Optional LLM conversion\nonly at query time"]
        OUT["LongMedBench-aligned output\nEventMemory / NoteMemory / ContextMemory"]
    end

    M4 --> SPECS
    M3 --> SPECS
    REF -.format alignment.-> OUT
    SPECS --> VISITS
    SPECS --> MAP
    MAP --> ID
    ID --> EVENT
    ID --> NOTE
    NOTE --> REGEXCTX
    VISITS --> T1
    EVENT --> T2
    EVENT --> T3
    NOTE --> T3
    NOTE --> T4
    REGEXCTX --> T3
    MAP --> T6
    ANCHOR --> TRAJ
    T1 --> TRAJ
    T2 --> TRAJ
    T3 --> TRAJ
    T4 --> TRAJ
    TRAJ --> CACHE
    CACHE -- yes --> T5
    CACHE -- no, if configured --> LLM
    LLM --> T5
    T5 --> TRAJ
    TRAJ --> OUT
```

## 4. Database Schema

The generated DuckDB contains six main tables:

- `visits`: one row per admission, with `subject_id`, `hadm_id`, admission and
  discharge times, and a LongMedBench-style visit reference such as `V1`.
- `source_events`: canonical event rows from all covered source tables. This is
  the anchor table for `hadm_id + object_id + timestamp` lookup.
- `memory_entries`: unified memory rows with `memory_type in ('event', 'note',
  'context')`.
- `note_sections`: regex-extracted note sections, preserving section offsets and
  section text hash.
- `context_conversion_cache`: query-time LLM conversion cache keyed by dataset,
  event hash, converter version, prompt version, model, and schema version.
- `unmapped_events`: source rows retained for audit when key fields such as
  `hadm_id` or event time cannot be mapped.

The main indexes support anchor resolution and subject-time trajectory scans:

- `source_events(dataset, hadm_id, object_id, event_time)`
- `source_events(dataset, subject_id, event_time)`
- `memory_entries(dataset, subject_id, memory_time)`

## 5. Event Coverage

MIMIC-IV currently covers:

- `hosp`: `admissions`, `transfers`, `labevents`, `microbiologyevents`,
  `pharmacy`, `prescriptions`, `poe`, `poe_detail`, `emar`, `emar_detail`,
  `services`, `procedures_icd`, `diagnoses_icd`, `drgcodes`, `hcpcsevents`,
  `omr`, `patients`
- `icu`: `icustays`, `chartevents`, `datetimeevents`, `inputevents`,
  `ingredientevents`, `outputevents`, `procedureevents`
- `ed`: `edstays`, `triage`, `vitalsign`, `diagnosis`, `medrecon`, `pyxis`
- `note`: `discharge`, `discharge_detail`, `radiology`, `radiology_detail`

MIMIC-III currently covers:

- `ADMISSIONS`, `TRANSFERS`, `LABEVENTS`, `MICROBIOLOGYEVENTS`,
  `PRESCRIPTIONS`, `PROCEDURES_ICD`, `DIAGNOSES_ICD`, `NOTEEVENTS`,
  `ICUSTAYS`, `CHARTEVENTS`, `INPUTEVENTS_CV`, `INPUTEVENTS_MV`,
  `OUTPUTEVENTS`, `PROCEDUREEVENTS_MV`, `DATETIMEEVENTS`, `SERVICES`,
  `CALLOUT`, `DRGCODES`, `CPTEVENTS`

Dictionary tables are used only for label enrichment. They are not emitted as
standalone clinical events.

## 6. Memory Construction Logic

### EventMemory

Each source row is converted into a canonical event payload:

```json
{
  "event_id": "...",
  "event_type": "...",
  "timestamp": "...",
  "visit_ref": "V1",
  "content": {
    "action_type": "...",
    "parameters": {},
    "observation": "...",
    "object_id": "...",
    "object_key": {},
    "source_table": "...",
    "time_source": "..."
  }
}
```

Admissions also emit a discharge event when `dischtime` is available.

### NoteMemory

Full note text is stored in `memory_entries` and returned in
`longmedbench_format.note_memory`. Regex section extraction is applied to
headings such as chief complaint, brief hospital course, discharge diagnosis,
radiology findings, and radiology impression. If no heading is detected, the
note is still retained as a `full_note` section.

### ContextMemory

Context memory generation is intentionally lazy:

- Build phase never calls an LLM.
- Query phase first uses deterministic action/context templates.
- Regex-derived note sections generate deterministic context when sufficient.
- Full-note LLM conversion is attempted only for note-like events and only when
  an OpenAI-compatible endpoint is configured.
- Successful LLM conversions are cached in `context_conversion_cache` and reused
  on later queries.

The aligned context output follows the previous benchmark format:

```json
{
  "patient_id": "...",
  "visit_id": "V1",
  "messages": [{"role": "system", "content": "..."}],
  "token_usage": {},
  "source": {},
  "build_cfg": {"lazy_context_cache": true}
}
```

## 7. Anchor Identity

`object_id` is source-qualified to avoid cross-table collisions:

- Native ID example: `hosp.labevents:labevent_id=...`
- Composite key example:
  `icu.chartevents:charttime=...|itemid=...|source_row_number=...|stay_id=...|storetime=...`

For tables that do not have a single native row identifier, the builder appends
`source_row_number` to the composite key. This was added because real MIMIC-IV
tables can contain repeated rows under the clinically meaningful composite key
fields, especially in `icu.chartevents`, `hosp.prescriptions`, and `ed.pyxis`.
After this change, `hadm_id + object_id + timestamp` is unique in the tested
sample builds.

## 8. Query Interface

Build commands:

```bash
PYTHONPATH=src python3 -m mimic_memory build --dataset mimic-iv --db-path data/memory_dbs/mimic_iv_memory.duckdb
PYTHONPATH=src python3 -m mimic_memory build --dataset mimic-iii --db-path data/memory_dbs/mimic_iii_memory.duckdb
```

Validation:

```bash
PYTHONPATH=src python3 -m mimic_memory validate --dataset mimic-iv --db-path data/memory_dbs/mimic_iv_memory.duckdb
PYTHONPATH=src python3 -m mimic_memory validate --dataset mimic-iii --db-path data/memory_dbs/mimic_iii_memory.duckdb
```

Trajectory query without LLM:

```bash
PYTHONPATH=src python3 -m mimic_memory trajectory \
  --dataset mimic-iv \
  --db-path data/memory_dbs/mimic_iv_memory.duckdb \
  --hadm-id "<hadm_id>" \
  --object-id "<source-qualified object_id>" \
  --timestamp "<event timestamp>" \
  --no-llm
```

Lazy LLM conversion can be enabled by supplying an OpenAI-compatible endpoint
and API key environment variable. The socks proxy supplied by the user can be
used in the shell environment when network access is needed:

```bash
export ALL_PROXY=socks5://10.106.133.6:20170
export HTTPS_PROXY=socks5://10.106.133.6:20170
export HTTP_PROXY=socks5://10.106.133.6:20170
```

## 9. Test Results

Unit tests:

```text
PYTHONPATH=src pytest -q
3 passed
```

MIMIC-IV 3 rows per table:

```text
visits=3
source_events=84
memory_entries=96
note_sections=85
unmapped_events=21
duplicate_anchor_groups=0
```

MIMIC-III 3 rows per table:

```text
visits=3
source_events=57
memory_entries=62
note_sections=31
unmapped_events=15
duplicate_anchor_groups=0
```

MIMIC-IV 1000 rows per table:

```text
visits=1000
source_events=29155
memory_entries=31893
note_sections=25539
unmapped_events=5845
duplicate_anchor_groups=0
null_time_source_events=1000
unmapped_by_reason={"missing_hadm": 5845}
```

MIMIC-III 1000 rows per table:

```text
visits=1000
source_events=19455
memory_entries=21334
note_sections=18446
unmapped_events=3472
duplicate_anchor_groups=0
null_time_source_events=2927
unmapped_by_reason={"missing_event_time": 2927, "missing_hadm": 545}
```

Trajectory smoke queries confirmed that the output contains:

- top-level `note_memory`, `event_memory`, `context_memory`, `trajectory`
- `longmedbench_format.event_memory` with keys
  `event_id`, `event_type`, `timestamp`, `visit_ref`, `content`
- `longmedbench_format.context_memory` with keys
  `patient_id`, `visit_id`, `messages`, `token_usage`, `source`, `build_cfg`

## 10. Current Status and Remaining Work

The code path for building and querying both MIMIC-IV and MIMIC-III memory
databases is implemented and tested on synthetic fixtures plus local credentialed
small samples. The MIMIC-IV duplicate-anchor issue observed in larger smoke
tests was fixed by adding `source_row_number` to composite object identities.

Full production builds were not completed as part of this report. MIMIC-IV is
large enough that a full build should be run as a long job, then validated with
the same `validate` command. Existing generated DuckDB files contain clinical
text and should remain ignored by version control.


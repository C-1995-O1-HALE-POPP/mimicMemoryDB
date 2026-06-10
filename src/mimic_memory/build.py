from __future__ import annotations

import os
import sys
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from .note_parser import NoteSection, extract_sections, sections_to_dict
from .schema import clear_schema, create_indexes, initialize_schema
from .specs import (
    DATASET_MIMIC_III,
    DATASET_MIMIC_IV,
    DATASETS,
    SourceSpec,
    default_mimic_iii_root,
    default_mimic_iv_root,
    specs_for,
)
from .utils import compact_payload, ensure_dir, first_present, json_dumps, maybe_json, open_csv_row_batches, pl, stable_hash, text_sha256

try:
    from tqdm.auto import tqdm
except Exception:  # pragma: no cover - optional progress dependency.
    tqdm = None


NATIVE_ID_FIELDS = {
    "row_id",
    "note_id",
    "labevent_id",
    "microevent_id",
    "emar_id",
    "pharmacy_id",
    "poe_id",
    "stay_id",
    "icustay_id",
    "transfer_id",
}


def _has_native_row_id(spec: SourceSpec) -> bool:
    return len(spec.object_fields) == 1 and spec.object_fields[0].lower() in NATIVE_ID_FIELDS


@dataclass(frozen=True)
class BuildConfig:
    dataset: str
    root: Path
    db_path: Path
    replace: bool = True
    limit_per_table: int | None = None
    batch_size: int = 50_000
    reader_batch_size: int = 100_000
    reader_backend: str = "auto"
    progress: bool = False
    store_note_section_text: bool = False
    store_raw_json: bool = False
    materialize_event_memory: bool = False
    index_mode: str = "visits"
    resume: bool = False
    only_source_table: str | None = None


@dataclass
class BuildStats:
    dataset: str
    db_path: str
    visits: int = 0
    source_events: int = 0
    memory_entries: int = 0
    note_sections: int = 0
    unmapped_events: int = 0
    missing_files: list[str] | None = None
    table_counts: dict[str, int] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "db_path": self.db_path,
            "visits": self.visits,
            "source_events": self.source_events,
            "memory_entries": self.memory_entries,
            "note_sections": self.note_sections,
            "unmapped_events": self.unmapped_events,
            "missing_files": self.missing_files or [],
            "table_counts": self.table_counts or {},
        }


PARENT_PROPAGATED_FIELDS = (
    "subject_id",
    "hadm_id",
    "charttime",
    "storetime",
    "scheduletime",
    "ordertime",
    "poe_id",
    "pharmacy_id",
)


def _insert_rows_fast(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    columns: tuple[str, ...],
    rows: list[tuple[Any, ...]],
    fallback_sql: str,
) -> None:
    if pl is not None:
        frame_name = f"__batch_{table}_{id(rows):x}".replace(".", "_")
        try:
            frame = pl.DataFrame(rows, schema=list(columns), orient="row", infer_schema_length=None)
            conn.register(frame_name, frame)
            conn.execute(f"INSERT INTO {table} ({', '.join(columns)}) SELECT * FROM {frame_name}")
            return
        except Exception as exc:
            # Keep the builder usable without DuckDB's optional Polars/Arrow path.
            if os.environ.get("MIMIC_MEMORY_DEBUG_INSERTS"):
                print(f"[build] fast insert fallback: table={table}, rows={len(rows)}, error={type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            pass
        finally:
            with suppress(Exception):
                conn.unregister(frame_name)
    conn.executemany(fallback_sql, rows)


class BatchWriter:
    def __init__(self, conn: duckdb.DuckDBPyConnection, table: str, columns: tuple[str, ...], batch_size: int):
        self.conn = conn
        self.table = table
        self.columns = columns
        self.batch_size = batch_size
        self.rows: list[tuple[Any, ...]] = []
        placeholders = ", ".join(["?"] * len(columns))
        names = ", ".join(columns)
        self.sql = f"INSERT INTO {table} ({names}) VALUES ({placeholders})"
        self.count = 0

    def add(self, row: tuple[Any, ...]) -> None:
        self.rows.append(row)
        if len(self.rows) >= self.batch_size:
            self.flush()

    def flush(self) -> None:
        if not self.rows:
            return
        _insert_rows_fast(self.conn, self.table, self.columns, self.rows, self.sql)
        self.count += len(self.rows)
        self.rows = []

    @property
    def pending(self) -> int:
        return len(self.rows)


def _flush_writers(config: BuildConfig, label: str, writers: tuple[BatchWriter, ...]) -> None:
    pending = sum(writer.pending for writer in writers)
    if not pending:
        return
    started = time.monotonic()
    if config.progress:
        print(f"[build] flush:{label}: started, rows={pending}", file=sys.stderr, flush=True)
    for writer in writers:
        writer.flush()
    elapsed = max(time.monotonic() - started, 1e-9)
    if config.progress:
        print(f"[build] flush:{label}: done, rows={pending}, elapsed={elapsed:.1f}s, rate={pending / elapsed:.0f}/s", file=sys.stderr, flush=True)


class TableProgress:
    def __init__(self, config: BuildConfig, label: str, total: int | None = None):
        self.config = config
        self.label = label
        self.total = total
        self.started = time.monotonic()
        self.rows = 0
        self.bar = None

    def __enter__(self) -> "TableProgress":
        if self.config.progress and tqdm is not None and sys.stderr.isatty():
            self.bar = tqdm(
                total=self.total,
                desc=self.label,
                unit="row",
                dynamic_ncols=True,
                mininterval=5.0,
                file=sys.stderr,
            )
        elif self.config.progress:
            print(f"[build] {self.label}: started", file=sys.stderr, flush=True)
        return self

    def update(self, rows: int) -> None:
        self.rows += rows
        if self.bar is not None:
            self.bar.update(rows)

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        elapsed = max(time.monotonic() - self.started, 1e-9)
        if self.bar is not None:
            self.bar.set_postfix(rows=self.rows, rate=f"{self.rows / elapsed:.0f}/s")
            self.bar.close()
        elif self.config.progress:
            status = "failed" if exc_type else "done"
            print(f"[build] {self.label}: {status}, rows={self.rows}, elapsed={elapsed:.1f}s, rate={self.rows / elapsed:.0f}/s", file=sys.stderr, flush=True)


class ParentLookupContext:
    def __init__(
        self,
        *,
        conn: duckdb.DuckDBPyConnection,
        memory: dict[str, dict[str, dict[str, str]]],
        sql_tables: dict[str, str],
    ):
        self.conn = conn
        self.memory = memory
        self.sql_tables = sql_tables

    def uses_sql(self, spec: SourceSpec) -> bool:
        return bool(spec.parent_lookup and spec.parent_lookup in self.sql_tables)

    def apply_memory(self, row: dict[str, str], spec: SourceSpec) -> None:
        if not spec.parent_lookup:
            return
        parent = self.memory.get(spec.parent_lookup, {}).get(_lookup_key(row, spec.parent_key_fields))
        if parent:
            _merge_parent_fields(row, parent)

    def apply_batch(self, spec: SourceSpec, rows: list[dict[str, str]]) -> list[dict[str, str]]:
        if not rows:
            return rows
        if not self.uses_sql(spec):
            for row in rows:
                self.apply_memory(row, spec)
            return rows

        parent_table = self.sql_tables[spec.parent_lookup or ""]
        key_count = len(spec.parent_key_fields)
        child_table = f"__child_keys_{abs(hash((spec.source_table, len(rows))))}"
        key_columns = ", ".join(f"k{i} TEXT" for i in range(key_count))
        self.conn.execute(f"CREATE TEMP TABLE {child_table} (row_idx INTEGER, {key_columns})")
        try:
            insert_columns = ("row_idx", *(f"k{i}" for i in range(key_count)))
            placeholders = ", ".join(["?"] * len(insert_columns))
            rows_to_insert = [
                (idx, *tuple(row.get(field.lower(), "") for field in spec.parent_key_fields))
                for idx, row in enumerate(rows)
            ]
            _insert_rows_fast(
                self.conn,
                child_table,
                insert_columns,
                rows_to_insert,
                f"INSERT INTO {child_table} ({', '.join(insert_columns)}) VALUES ({placeholders})",
            )
            join_clause = " AND ".join(f"c.k{i} = p.k{i}" for i in range(key_count))
            parent_fields = ", ".join(f"p.{field}" for field in PARENT_PROPAGATED_FIELDS)
            lookup_rows = self.conn.execute(
                f"""
                SELECT c.row_idx, {parent_fields}
                FROM {child_table} c
                LEFT JOIN {parent_table} p
                  ON {join_clause}
                """
            ).fetchall()
            for lookup in lookup_rows:
                row_idx = lookup[0]
                parent = {field: value or "" for field, value in zip(PARENT_PROPAGATED_FIELDS, lookup[1:])}
                if any(parent.values()):
                    _merge_parent_fields(rows[row_idx], parent)
        finally:
            self.conn.execute(f"DROP TABLE IF EXISTS {child_table}")
        return rows



def default_db_path(dataset: str, output_root: Path | None = None) -> Path:
    output_root = output_root or Path("data/memory_dbs")
    filename = "mimic_iv_memory.duckdb" if dataset == DATASET_MIMIC_IV else "mimic_iii_memory.duckdb"
    return output_root / filename


def default_root_for(dataset: str) -> Path:
    if dataset == DATASET_MIMIC_IV:
        return default_mimic_iv_root()
    if dataset == DATASET_MIMIC_III:
        return default_mimic_iii_root()
    raise ValueError(f"unknown dataset: {dataset}")


def build_all(
    output_root: Path | None = None,
    limit_per_table: int | None = None,
    replace: bool = True,
    batch_size: int = 50_000,
    reader_batch_size: int = 100_000,
    reader_backend: str = "auto",
    progress: bool = False,
    store_note_section_text: bool = False,
    store_raw_json: bool = False,
    materialize_event_memory: bool = False,
    index_mode: str = "visits",
    resume: bool = False,
    only_source_table: str | None = None,
) -> dict[str, dict[str, Any]]:
    return {
        dataset: build_dataset(
            BuildConfig(
                dataset=dataset,
                root=default_root_for(dataset),
                db_path=default_db_path(dataset, output_root),
                replace=replace,
                limit_per_table=limit_per_table,
                batch_size=batch_size,
                reader_batch_size=reader_batch_size,
                reader_backend=reader_backend,
                progress=progress,
                store_note_section_text=store_note_section_text,
                store_raw_json=store_raw_json,
                materialize_event_memory=materialize_event_memory,
                index_mode=index_mode,
                resume=resume,
                only_source_table=only_source_table,
            )
        ).as_dict()
        for dataset in DATASETS
    }


def build_dataset(config: BuildConfig) -> BuildStats:
    ensure_dir(config.db_path.parent)
    replace = config.replace and not config.resume
    if replace and config.db_path.exists():
        config.db_path.unlink()
    wal_path = Path(f"{config.db_path}.wal")
    if replace and wal_path.exists():
        wal_path.unlink()
    conn = duckdb.connect(str(config.db_path))
    try:
        if replace:
            clear_schema(conn)
        initialize_schema(conn)
        stats = BuildStats(
            dataset=config.dataset,
            db_path=str(config.db_path),
            missing_files=[],
            table_counts={},
        )
        admissions = _load_visits(conn, config, stats, write=not config.resume)
        ed_stays = _load_ed_stays(config) if config.dataset == DATASET_MIMIC_IV else {}
        parent_lookups = _prepare_parent_lookups(conn, config)
        labels = _load_label_maps(config)
        _load_events(conn, config, stats, admissions, ed_stays, parent_lookups, labels)
        create_indexes(conn, mode=config.index_mode)
        initialize_schema(conn)
        _refresh_stats(conn, config.dataset, stats)
        return stats
    finally:
        conn.close()


def _admissions_path(config: BuildConfig) -> Path:
    if config.dataset == DATASET_MIMIC_IV:
        return config.root / "hosp" / "admissions.csv"
    return config.root / "ADMISSIONS.csv.gz"


def _row_batches(
    config: BuildConfig,
    path: Path,
    label: str,
    row_offset: int = 0,
) -> Any:
    total = config.limit_per_table
    with TableProgress(config, label, total=total) as progress:
        for batch in open_csv_row_batches(
            path,
            limit=config.limit_per_table,
            batch_size=config.reader_batch_size,
            backend=config.reader_backend,
            row_offset=row_offset,
        ):
            progress.update(len(batch))
            yield batch


def _rows(config: BuildConfig, path: Path, label: str) -> Any:
    for batch in _row_batches(config, path, label):
        yield from batch


def _load_visits(
    conn: duckdb.DuckDBPyConnection,
    config: BuildConfig,
    stats: BuildStats,
    write: bool = True,
) -> dict[str, dict[str, str]]:
    path = _admissions_path(config)
    admissions: dict[str, dict[str, str]] = {}
    if not path.exists():
        stats.missing_files = [*(stats.missing_files or []), str(path)]
        return admissions

    rows: list[dict[str, str]] = []
    for _, row in _rows(config, path, "visits:admissions"):
        hadm_id = row.get("hadm_id", "")
        if not hadm_id:
            continue
        rows.append(row)
        admissions[hadm_id] = row

    rows.sort(key=lambda r: (r.get("subject_id", ""), r.get("admittime", ""), r.get("hadm_id", "")))
    visit_writer = BatchWriter(
        conn,
        "visits",
        ("dataset", "subject_id", "hadm_id", "admittime", "dischtime", "visit_index", "raw_json", "source_hash"),
        config.batch_size,
    )
    per_subject: dict[str, int] = {}
    for row in rows:
        subject_id = row.get("subject_id", "")
        visit_index = per_subject.get(subject_id, 0)
        per_subject[subject_id] = visit_index + 1
        row["_visit_ref"] = f"V{visit_index + 1}"
        source_hash = stable_hash({"table": "admissions", "row": row})
        if write:
            visit_writer.add(
                (
                    config.dataset,
                    subject_id,
                    row.get("hadm_id", ""),
                    row.get("admittime", ""),
                    row.get("dischtime", ""),
                    visit_index,
                    json_dumps(row) if config.store_raw_json else None,
                    source_hash,
                )
            )
    if write:
        visit_writer.flush()
        stats.visits = visit_writer.count
    else:
        stats.visits = conn.execute("SELECT COUNT(*) FROM visits WHERE dataset = ?", [config.dataset]).fetchone()[0]
    return admissions


def _load_ed_stays(config: BuildConfig) -> dict[str, dict[str, str]]:
    path = config.root / "ed" / "edstays.csv"
    stays: dict[str, dict[str, str]] = {}
    if not path.exists():
        return stays
    for _, row in _rows(config, path, "lookup:ed.edstays"):
        stay_id = row.get("stay_id")
        if stay_id:
            stays[stay_id] = row
    return stays


def _prepare_parent_lookups(conn: duckdb.DuckDBPyConnection, config: BuildConfig) -> ParentLookupContext:
    needed = {spec.parent_lookup for spec in _active_specs(config) if spec.parent_lookup}
    memory: dict[str, dict[str, dict[str, str]]] = {}
    sql_tables: dict[str, str] = {}
    if config.dataset != DATASET_MIMIC_IV:
        return ParentLookupContext(conn=conn, memory=memory, sql_tables=sql_tables)
    lookup_specs = {
        "hosp.poe": (config.root / "hosp" / "poe.csv", ("poe_id", "poe_seq")),
        "hosp.emar": (config.root / "hosp" / "emar.csv", ("emar_id", "emar_seq")),
        "note.discharge": (config.root / "note" / "discharge.csv", ("note_id",)),
        "note.radiology": (config.root / "note" / "radiology.csv", ("note_id",)),
    }
    for name in sorted(needed):
        if name not in lookup_specs:
            continue
        path, key_fields = lookup_specs[name]
        if not path.exists():
            continue
        if config.limit_per_table is not None:
            table: dict[str, dict[str, str]] = {}
            for _, row in _rows(config, path, f"lookup:{name}"):
                key = _lookup_key(row, key_fields)
                if key:
                    table[key] = row
            memory[name] = table
        else:
            sql_tables[name] = _create_parent_lookup_table(conn, name, path, key_fields)
    return ParentLookupContext(conn=conn, memory=memory, sql_tables=sql_tables)


def _create_parent_lookup_table(
    conn: duckdb.DuckDBPyConnection,
    name: str,
    path: Path,
    key_fields: tuple[str, ...],
) -> str:
    header = _csv_header(path)
    header_set = {field.lower() for field in header}
    table_name = "__parent_lookup_" + "".join(ch if ch.isalnum() else "_" for ch in name)
    select_parts = []
    for idx, field in enumerate(key_fields):
        select_parts.append(f"{_csv_col(field)} AS k{idx}")
    for field in PARENT_PROPAGATED_FIELDS:
        expr = _csv_col(field) if field in header_set else "''"
        select_parts.append(f"{expr} AS {field}")
    where_clause = " AND ".join(f"{_csv_col(field)} IS NOT NULL AND {_csv_col(field)} <> ''" for field in key_fields)
    conn.execute(f"DROP TABLE IF EXISTS {table_name}")
    conn.execute(
        f"""
        CREATE TEMP TABLE {table_name} AS
        SELECT {', '.join(select_parts)}
        FROM read_csv_auto({_sql_literal(str(path))}, header=true, all_varchar=true)
        WHERE {where_clause}
        """
    )
    key_expr = ", ".join(f"k{i}" for i in range(len(key_fields)))
    try:
        conn.execute(f"CREATE INDEX {table_name}_idx ON {table_name} ({key_expr})")
    except duckdb.Error:
        pass
    return table_name


def _csv_header(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        return [field.strip().lower() for field in fh.readline().rstrip("\n\r").split(",")]


def _csv_col(field: str) -> str:
    return '"' + field.lower().replace('"', '""') + '"'


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _load_label_maps(config: BuildConfig) -> dict[str, dict[str, str]]:
    root = config.root
    maps: dict[str, dict[str, str]] = {}
    if config.dataset == DATASET_MIMIC_IV:
        maps["lab_item"] = _read_label_map(config, root / "hosp" / "d_labitems.csv", "itemid", "label")
        maps["icu_item"] = _read_label_map(config, root / "icu" / "d_items.csv", "itemid", "label")
        maps["diagnosis"] = _read_versioned_label_map(config, root / "hosp" / "d_icd_diagnoses.csv", "icd_code", "icd_version", "long_title")
        maps["procedure"] = _read_versioned_label_map(config, root / "hosp" / "d_icd_procedures.csv", "icd_code", "icd_version", "long_title")
    else:
        maps["lab_item"] = _read_label_map(config, root / "D_LABITEMS.csv.gz", "itemid", "label")
        maps["icu_item"] = _read_label_map(config, root / "D_ITEMS.csv.gz", "itemid", "label")
        maps["diagnosis"] = _read_label_map(config, root / "D_ICD_DIAGNOSES.csv.gz", "icd9_code", "long_title")
        maps["procedure"] = _read_label_map(config, root / "D_ICD_PROCEDURES.csv.gz", "icd9_code", "long_title")
    return maps


def _read_label_map(config: BuildConfig, path: Path, key_field: str, value_field: str) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for _, row in _rows(config, path, f"label:{path.name}"):
        key = row.get(key_field.lower(), "")
        value = row.get(value_field.lower(), "")
        if key and value:
            out[key] = value
    return out


def _read_versioned_label_map(config: BuildConfig, path: Path, key_field: str, version_field: str, value_field: str) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for _, row in _rows(config, path, f"label:{path.name}"):
        key = row.get(key_field.lower(), "")
        version = row.get(version_field.lower(), "")
        value = row.get(value_field.lower(), "")
        if key and value:
            out[f"{key}|{version}"] = value
    return out


def _load_events(
    conn: duckdb.DuckDBPyConnection,
    config: BuildConfig,
    stats: BuildStats,
    admissions: dict[str, dict[str, str]],
    ed_stays: dict[str, dict[str, str]],
    parent_lookups: ParentLookupContext,
    labels: dict[str, dict[str, str]],
) -> None:
    resume_offsets = _resume_offsets(conn, config) if config.resume else {}
    event_writer = BatchWriter(
        conn,
        "source_events",
        (
            "dataset",
            "event_id",
            "subject_id",
            "hadm_id",
            "visit_ref",
            "source_table",
            "event_type",
            "action_type",
            "object_id",
            "object_key_json",
            "event_time",
            "time_source",
            "parameters_json",
            "observation_text",
            "raw_json",
            "source_hash",
        ),
        config.batch_size,
    )
    memory_writer = BatchWriter(
        conn,
        "memory_entries",
        (
            "dataset",
            "memory_id",
            "memory_type",
            "role",
            "subject_id",
            "hadm_id",
            "event_id",
            "object_id",
            "memory_time",
            "source_table",
            "content_text",
            "content_json",
            "conversion_status",
            "sort_order",
        ),
        config.batch_size,
    )
    section_writer = BatchWriter(
        conn,
        "note_sections",
        (
            "dataset",
            "note_event_id",
            "source_table",
            "subject_id",
            "hadm_id",
            "object_id",
            "note_time",
            "section_name",
            "heading",
            "section_index",
            "start_char",
            "end_char",
            "text",
            "text_hash",
        ),
        config.batch_size,
    )
    unmapped_writer = BatchWriter(
        conn,
        "unmapped_events",
        ("dataset", "source_table", "object_id", "object_key_json", "reason", "raw_json", "source_hash"),
        config.batch_size,
    )

    for spec in _active_specs(config):
        path = config.root / spec.relative_path
        if not path.exists():
            stats.missing_files = [*(stats.missing_files or []), str(path)]
            continue
        resume_offset = resume_offsets.get(spec.source_table)
        if resume_offset == "complete":
            if config.progress:
                print(f"[build] events:{spec.source_table}: resume skip complete table", file=sys.stderr, flush=True)
            continue
        row_offset = int(resume_offset or 0)
        if row_offset and config.progress:
            print(f"[build] events:{spec.source_table}: resume from source row offset {row_offset}", file=sys.stderr, flush=True)
        table_count = 0
        if parent_lookups.uses_sql(spec):
            for batch in _row_batches(config, path, f"events:{spec.source_table}", row_offset=row_offset):
                table_count += _process_source_batch(
                    config,
                    stats,
                    spec,
                    batch,
                    admissions,
                    ed_stays,
                    parent_lookups,
                    labels,
                    event_writer,
                    memory_writer,
                    section_writer,
                    unmapped_writer,
                )
        else:
            for batch in _row_batches(config, path, f"events:{spec.source_table}", row_offset=row_offset):
                for row_idx, source_row in batch:
                    table_count += _process_source_row(
                        config,
                        stats,
                        spec,
                        row_idx,
                        source_row,
                        admissions,
                        ed_stays,
                        parent_lookups,
                        labels,
                        event_writer,
                        memory_writer,
                        section_writer,
                        unmapped_writer,
                    )

        stats.table_counts = stats.table_counts or {}
        stats.table_counts[spec.source_table] = table_count + row_offset
        _flush_writers(config, spec.source_table, (event_writer, memory_writer, section_writer, unmapped_writer))

    _flush_writers(config, "final", (event_writer, memory_writer, section_writer, unmapped_writer))
    stats.unmapped_events = unmapped_writer.count


def _resume_offsets(conn: duckdb.DuckDBPyConnection, config: BuildConfig) -> dict[str, int | str]:
    specs = _active_specs(config)
    source_counts = dict(
        conn.execute(
            """
            SELECT source_table, COUNT(*)
            FROM source_events
            WHERE dataset = ?
            GROUP BY source_table
            """,
            [config.dataset],
        ).fetchall()
    )
    unmapped_counts = dict(
        conn.execute(
            """
            SELECT source_table, COUNT(*)
            FROM unmapped_events
            WHERE dataset = ?
            GROUP BY source_table
            """,
            [config.dataset],
        ).fetchall()
    )
    offsets: dict[str, int | str] = {}
    last_started = -1
    for idx, spec in enumerate(specs):
        if source_counts.get(spec.source_table, 0) or unmapped_counts.get(spec.source_table, 0):
            last_started = idx
    if last_started < 0:
        return offsets
    for idx, spec in enumerate(specs):
        if idx < last_started:
            offsets[spec.source_table] = "complete"
        elif idx == last_started:
            offsets[spec.source_table] = _processed_source_rows_for_resume(
                spec,
                source_counts.get(spec.source_table, 0),
                unmapped_counts.get(spec.source_table, 0),
            )
    return offsets


def _processed_source_rows_for_resume(spec: SourceSpec, source_count: int, unmapped_count: int) -> int:
    if spec.event_type == "admission":
        return (source_count // 2) + unmapped_count
    return source_count + unmapped_count


def _refresh_stats(conn: duckdb.DuckDBPyConnection, dataset: str, stats: BuildStats) -> None:
    stats.visits = conn.execute("SELECT COUNT(*) FROM visits WHERE dataset = ?", [dataset]).fetchone()[0]
    stats.source_events = conn.execute("SELECT COUNT(*) FROM source_events WHERE dataset = ?", [dataset]).fetchone()[0]
    stats.memory_entries = conn.execute("SELECT COUNT(*) FROM memory_entries WHERE dataset = ?", [dataset]).fetchone()[0]
    stats.note_sections = conn.execute("SELECT COUNT(*) FROM note_sections WHERE dataset = ?", [dataset]).fetchone()[0]
    stats.unmapped_events = conn.execute("SELECT COUNT(*) FROM unmapped_events WHERE dataset = ?", [dataset]).fetchone()[0]
    stats.table_counts = dict(
        conn.execute(
            """
            SELECT source_table, COUNT(*)
            FROM source_events
            WHERE dataset = ?
            GROUP BY source_table
            ORDER BY source_table
            """,
            [dataset],
        ).fetchall()
    )


def _active_specs(config: BuildConfig) -> tuple[SourceSpec, ...]:
    specs = specs_for(config.dataset)
    if not config.only_source_table:
        return specs
    return tuple(spec for spec in specs if spec.source_table == config.only_source_table)


def _process_source_batch(
    config: BuildConfig,
    stats: BuildStats,
    spec: SourceSpec,
    batch: list[tuple[int, dict[str, str]]],
    admissions: dict[str, dict[str, str]],
    ed_stays: dict[str, dict[str, str]],
    parent_lookups: ParentLookupContext,
    labels: dict[str, dict[str, str]],
    event_writer: BatchWriter,
    memory_writer: BatchWriter,
    section_writer: BatchWriter,
    unmapped_writer: BatchWriter,
) -> int:
    rows = [row for _, row in batch]
    for row in rows:
        _apply_ed_mapping(row, spec, ed_stays)
    parent_lookups.apply_batch(spec, rows)
    count = 0
    for (row_idx, _), row in zip(batch, rows):
        count += _process_source_row(
            config,
            stats,
            spec,
            row_idx,
            row,
            admissions,
            ed_stays,
            parent_lookups,
            labels,
            event_writer,
            memory_writer,
            section_writer,
            unmapped_writer,
            parent_already_applied=True,
        )
    return count


def _process_source_row(
    config: BuildConfig,
    stats: BuildStats,
    spec: SourceSpec,
    row_idx: int,
    row: dict[str, str],
    admissions: dict[str, dict[str, str]],
    ed_stays: dict[str, dict[str, str]],
    parent_lookups: ParentLookupContext,
    labels: dict[str, dict[str, str]],
    event_writer: BatchWriter,
    memory_writer: BatchWriter,
    section_writer: BatchWriter,
    unmapped_writer: BatchWriter,
    *,
    parent_already_applied: bool = False,
) -> int:
    _apply_ed_mapping(row, spec, ed_stays)
    if not parent_already_applied:
        parent_lookups.apply_memory(row, spec)
    object_id, object_key = _object_identity(spec, row, row_idx)
    storage_row = _storage_row(spec, row)
    source_hash = stable_hash({"dataset": config.dataset, "source_table": spec.source_table, "object_key": object_key, "row": storage_row})
    raw_json = json_dumps(storage_row) if config.store_raw_json else None
    hadm_id = row.get(spec.hadm_field.lower(), "") if spec.hadm_field else ""
    subject_id = row.get(spec.subject_field.lower(), "")
    if hadm_id and hadm_id in admissions:
        subject_id = subject_id or admissions[hadm_id].get("subject_id", "")
        row.setdefault("subject_id", subject_id)
    if not subject_id:
        unmapped_writer.add((config.dataset, spec.source_table, object_id, json_dumps(object_key), "missing_subject", raw_json, source_hash))
        return 1
    if spec.requires_hadm and not hadm_id:
        unmapped_writer.add((config.dataset, spec.source_table, object_id, json_dumps(object_key), "missing_hadm", raw_json, source_hash))
        return 1
    for event_row in _events_from_source_row(config.dataset, spec, row, object_id, object_key, source_hash, raw_json, admissions, labels):
        if not event_row["event_time"] and not spec.allow_null_time:
            unmapped_writer.add(
                (
                    config.dataset,
                    spec.source_table,
                    object_id,
                    json_dumps(object_key),
                    "missing_event_time",
                    raw_json,
                    source_hash,
                )
            )
        event_writer.add(event_row["source_event_tuple"])
        stats.source_events += 1
        if config.materialize_event_memory:
            for memory_tuple in _event_memory_entries(event_row):
                memory_writer.add(memory_tuple)
                stats.memory_entries += 1
        if spec.note_text_field:
            sections = extract_sections(row.get(spec.note_text_field, ""))
            for section in sections:
                section_writer.add(_note_section_tuple(config.dataset, spec, event_row, section, config.store_note_section_text))
                stats.note_sections += 1
            note_memory = _note_memory_entry(event_row, sections)
            if note_memory:
                memory_writer.add(note_memory)
                stats.memory_entries += 1
            for ctx in _deterministic_note_context(event_row, sections):
                memory_writer.add(ctx)
                stats.memory_entries += 1
    return 1


def _apply_ed_mapping(row: dict[str, str], spec: SourceSpec, ed_stays: dict[str, dict[str, str]]) -> None:
    if not spec.ed_stay_hadm:
        return
    stay = ed_stays.get(row.get("stay_id", ""))
    if not stay:
        return
    for field in ("hadm_id", "subject_id"):
        if not row.get(field) and stay.get(field):
            row[field] = stay[field]
    if spec.visit_time_fallback == "ed_intime" and stay.get("intime"):
        row.setdefault("_derived_time", stay["intime"])
        row.setdefault("_derived_time_source", "derived_from_ed_intime")
    elif spec.visit_time_fallback == "ed_outtime" and (stay.get("outtime") or stay.get("intime")):
        row.setdefault("_derived_time", stay.get("outtime") or stay.get("intime", ""))
        row.setdefault("_derived_time_source", "derived_from_ed_outtime")


def _merge_parent_fields(row: dict[str, str], parent: dict[str, str]) -> None:
    for field in PARENT_PROPAGATED_FIELDS:
        if not row.get(field) and parent.get(field):
            row[field] = parent[field]


def _storage_row(spec: SourceSpec, row: dict[str, str]) -> dict[str, str]:
    if not spec.note_text_field:
        return row
    key = spec.note_text_field.lower()
    if key not in row:
        return row
    out = dict(row)
    text = out.pop(key, "")
    if text:
        out[f"{key}_sha256"] = text_sha256(text)
        out[f"{key}_storage"] = "omitted_from_source_events; see note memory"
    return out


def _lookup_key(row: dict[str, str], fields: tuple[str, ...]) -> str:
    parts = []
    for field in fields:
        value = row.get(field.lower(), "")
        if not value:
            return ""
        parts.append(value)
    return "\x1f".join(parts)


def _object_identity(spec: SourceSpec, row: dict[str, str], row_idx: int) -> tuple[str, dict[str, str]]:
    object_key: dict[str, str] = {}
    for field in spec.object_fields:
        key = field.lower()
        value = row.get(key, "")
        if value:
            object_key[key] = value
    if object_key and not _has_native_row_id(spec):
        object_key["source_row_number"] = str(row_idx + 1)
    if not object_key:
        object_key = {"source_row_number": str(row_idx + 1)}
    parts = [f"{key}={object_key[key]}" for key in sorted(object_key)]
    return f"{spec.source_table}:{'|'.join(parts)}", object_key


def _events_from_source_row(
    dataset: str,
    spec: SourceSpec,
    row: dict[str, str],
    object_id: str,
    object_key: dict[str, str],
    source_hash: str,
    raw_json: str,
    admissions: dict[str, dict[str, str]],
    labels: dict[str, dict[str, str]],
) -> list[dict[str, Any]]:
    base = _source_event(dataset, spec, row, object_id, object_key, source_hash, raw_json, admissions, labels, spec.event_type, spec.action_type)
    events = [base]
    if spec.event_type == "admission" and row.get("dischtime"):
        discharge_spec = SourceSpec(
            source_table=spec.source_table,
            relative_path=spec.relative_path,
            event_type="discharge",
            action_type="discharge",
            object_fields=spec.object_fields,
            time_fields=("dischtime",),
            parameter_fields=("discharge_location",),
            observation_fields=("deathtime", "hospital_expire_flag", "hospital_expire_flag"),
        )
        events.append(_source_event(dataset, discharge_spec, row, object_id, object_key, source_hash, raw_json, admissions, labels, "discharge", "discharge"))
    return events


def _source_event(
    dataset: str,
    spec: SourceSpec,
    row: dict[str, str],
    object_id: str,
    object_key: dict[str, str],
    source_hash: str,
    raw_json: str,
    admissions: dict[str, dict[str, str]],
    labels: dict[str, dict[str, str]],
    event_type: str,
    action_type: str,
) -> dict[str, Any]:
    hadm_id = row.get(spec.hadm_field.lower(), "") if spec.hadm_field else ""
    subject_id = row.get(spec.subject_field.lower(), "")
    event_time, time_source = _event_time(spec, row, admissions.get(hadm_id, {}))
    parameters = compact_payload(row, spec.parameter_fields)
    _add_labels(parameters, row, labels)
    observation_text = _observation_text(row, spec.observation_fields)
    visit_ref = _visit_ref(row, admissions.get(hadm_id, {}))
    event_id = stable_hash(
        {
            "dataset": dataset,
            "source_table": spec.source_table,
            "event_type": event_type,
            "object_id": object_id,
            "event_time": event_time,
            "source_hash": source_hash,
        }
    )
    source_event_tuple = (
        dataset,
        event_id,
        subject_id,
        hadm_id,
        visit_ref,
        spec.source_table,
        event_type,
        action_type,
        object_id,
        json_dumps(object_key),
        event_time,
        time_source,
        maybe_json(parameters),
        observation_text,
        raw_json,
        source_hash,
    )
    return {
        "dataset": dataset,
        "event_id": event_id,
        "subject_id": subject_id,
        "hadm_id": hadm_id,
        "visit_ref": visit_ref,
        "source_table": spec.source_table,
        "event_type": event_type,
        "action_type": action_type,
        "object_id": object_id,
        "object_key": object_key,
        "event_time": event_time,
        "time_source": time_source,
        "parameters": parameters,
        "observation_text": observation_text,
        "raw": row,
        "raw_json": raw_json,
        "source_hash": source_hash,
        "source_event_tuple": source_event_tuple,
    }


def _event_time(spec: SourceSpec, row: dict[str, str], admission: dict[str, str]) -> tuple[str | None, str | None]:
    value, field = first_present(row, spec.time_fields)
    if value:
        return value, field
    if row.get("_derived_time"):
        return row["_derived_time"], row.get("_derived_time_source", "derived")
    if spec.visit_time_fallback == "dischtime":
        fallback = admission.get("dischtime") or admission.get("admittime")
        if fallback:
            return fallback, "derived_from_dischtime"
    return None, None


def _visit_ref(row: dict[str, str], admission: dict[str, str]) -> str:
    if admission.get("_visit_ref"):
        return admission["_visit_ref"]
    if row.get("_visit_ref"):
        return row["_visit_ref"]
    return "V0"


def _add_labels(parameters: dict[str, str], row: dict[str, str], labels: dict[str, dict[str, str]]) -> None:
    itemid = row.get("itemid")
    if itemid:
        label = labels.get("lab_item", {}).get(itemid) or labels.get("icu_item", {}).get(itemid)
        if label:
            parameters["item_label"] = label
    icd_code = row.get("icd_code") or row.get("icd9_code")
    if icd_code:
        icd_version = row.get("icd_version", "")
        label = labels.get("diagnosis", {}).get(f"{icd_code}|{icd_version}") or labels.get("diagnosis", {}).get(icd_code)
        label = label or labels.get("procedure", {}).get(f"{icd_code}|{icd_version}") or labels.get("procedure", {}).get(icd_code)
        if label:
            parameters["code_title"] = label


def _observation_text(row: dict[str, str], fields: tuple[str, ...]) -> str | None:
    values = []
    seen: set[str] = set()
    for field in fields:
        key = field.lower()
        if key in seen:
            continue
        seen.add(key)
        value = row.get(key)
        if value not in (None, ""):
            values.append(f"{key}: {value}")
    return "; ".join(values) if values else None


def _event_memory_entries(event: dict[str, Any]) -> list[tuple[Any, ...]]:
    content_json = {
        "event_id": event["event_id"],
        "event_type": event["event_type"],
        "timestamp": event["event_time"],
        "visit_ref": event["visit_ref"],
        "content": {
            "action_type": event["action_type"],
            "parameters": event["parameters"],
            "observation": event["observation_text"],
            "object_id": event["object_id"],
            "object_key": event["object_key"],
            "source_table": event["source_table"],
            "time_source": event["time_source"],
        },
    }
    content_text = f"Type: {event['event_type']}; Visit_id: {event['visit_ref']}; HADM_ID: {event['hadm_id']}; Object: {event['object_id']}; Timestamp: {event['event_time']}"
    memory_id = stable_hash({"memory_type": "event", "event_id": event["event_id"]})
    return [
        (
            event["dataset"],
            memory_id,
            "event",
            None,
            event["subject_id"],
            event["hadm_id"],
            event["event_id"],
            event["object_id"],
            event["event_time"],
            event["source_table"],
            content_text,
            json_dumps(content_json),
            "materialized_event_memory",
            20,
        )
    ]


def _note_section_tuple(dataset: str, spec: SourceSpec, event: dict[str, Any], section: NoteSection, store_text: bool) -> tuple[Any, ...]:
    return (
        dataset,
        event["event_id"],
        spec.source_table,
        event["subject_id"],
        event["hadm_id"],
        event["object_id"],
        event["event_time"],
        section.section_name,
        section.heading,
        section.section_index,
        section.start_char,
        section.end_char,
        section.text if store_text else "",
        section.text_hash,
    )


def _note_memory_entry(event: dict[str, Any], sections: list[NoteSection]) -> tuple[Any, ...] | None:
    full_text = event["raw"].get("text", "")
    if not sections and not full_text:
        return None
    content_json = {
        "event_id": event["event_id"],
        "note_object_id": event["object_id"],
        "timestamp": event["event_time"],
        "visit_ref": event["visit_ref"],
        "source_table": event["source_table"],
        "text_sha256": text_sha256(full_text) if full_text else None,
        "section_names": sorted(sections_to_dict(sections, max_chars=0)),
    }
    preferred = [
        "chief_complaint",
        "history_of_present_illness",
        "brief_hospital_course",
        "discharge_diagnosis",
        "radiology_findings",
        "radiology_impression",
    ]
    if full_text:
        content_text = full_text
    else:
        section_json = sections_to_dict(sections)
        snippets = [f"{name}: {section_json[name]}" for name in preferred if name in section_json]
        content_text = "\n".join(snippets) if snippets else json_dumps(section_json)
    memory_id = stable_hash({"memory_type": "note", "event_id": event["event_id"]})
    return (
        event["dataset"],
        memory_id,
        "note",
        None,
        event["subject_id"],
        event["hadm_id"],
        event["event_id"],
        event["object_id"],
        event["event_time"],
        event["source_table"],
        content_text,
        json_dumps(content_json),
        "regex_note_sections",
        10,
    )


def _deterministic_note_context(event: dict[str, Any], sections: list[NoteSection]) -> list[tuple[Any, ...]]:
    if not sections:
        return []
    section_json = _selected_sections(
        sections,
        {
            "radiology_findings",
            "radiology_impression",
            "brief_hospital_course",
            "discharge_diagnosis",
            "chief_complaint",
        },
    )
    messages: list[tuple[str, str, dict[str, Any]]] = []
    if "radiology_impression" in section_json or "radiology_findings" in section_json:
        payload = {
            "timestamp": event["event_time"],
            "visit_ref": event["visit_ref"],
            "object_id": event["object_id"],
            "findings": section_json.get("radiology_findings"),
            "impression": section_json.get("radiology_impression"),
        }
        messages.append(("user", "Radiology feedback: " + json_dumps(payload), payload))
    elif any(key in section_json for key in ("brief_hospital_course", "discharge_diagnosis", "chief_complaint")):
        payload = {
            "timestamp": event["event_time"],
            "visit_ref": event["visit_ref"],
            "object_id": event["object_id"],
            "chief_complaint": section_json.get("chief_complaint"),
            "brief_hospital_course": section_json.get("brief_hospital_course"),
            "discharge_diagnosis": section_json.get("discharge_diagnosis"),
        }
        messages.append(("user", "Visit summary feedback: " + json_dumps(payload), payload))
    out: list[tuple[Any, ...]] = []
    for idx, (role, content_text, payload) in enumerate(messages):
        memory_id = stable_hash({"memory_type": "context", "event_id": event["event_id"], "role": role, "idx": idx})
        out.append(
            (
                event["dataset"],
                memory_id,
                "context",
                role,
                event["subject_id"],
                event["hadm_id"],
                event["event_id"],
                event["object_id"],
                event["event_time"],
                event["source_table"],
                content_text,
                json_dumps(payload),
                "regex_deterministic_context",
                30 + idx,
            )
        )
    return out


def _selected_sections(sections: list[NoteSection], names: set[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for section in sections:
        if section.section_name in names and section.section_name not in out:
            out[section.section_name] = section.text
    return out

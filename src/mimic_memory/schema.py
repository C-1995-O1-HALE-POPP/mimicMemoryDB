from __future__ import annotations

import duckdb


TABLE_DDL = [
    """
    CREATE TABLE IF NOT EXISTS visits (
        dataset TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        hadm_id TEXT NOT NULL,
        admittime TEXT,
        dischtime TEXT,
        visit_index INTEGER,
        raw_json TEXT,
        source_hash TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS source_events (
        dataset TEXT NOT NULL,
        event_id TEXT NOT NULL,
        subject_id TEXT,
        hadm_id TEXT,
        visit_ref TEXT,
        source_table TEXT NOT NULL,
        event_type TEXT NOT NULL,
        action_type TEXT NOT NULL,
        object_id TEXT,
        object_key_json TEXT,
        event_time TEXT,
        time_source TEXT,
        parameters_json TEXT,
        observation_text TEXT,
        raw_json TEXT,
        source_hash TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS note_sections (
        dataset TEXT NOT NULL,
        note_event_id TEXT NOT NULL,
        source_table TEXT NOT NULL,
        subject_id TEXT,
        hadm_id TEXT,
        object_id TEXT,
        note_time TEXT,
        section_name TEXT NOT NULL,
        heading TEXT NOT NULL,
        section_index INTEGER NOT NULL,
        start_char INTEGER NOT NULL,
        end_char INTEGER NOT NULL,
        text TEXT NOT NULL,
        text_hash TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS memory_entries (
        dataset TEXT NOT NULL,
        memory_id TEXT NOT NULL,
        memory_type TEXT NOT NULL,
        role TEXT,
        subject_id TEXT,
        hadm_id TEXT,
        event_id TEXT,
        object_id TEXT,
        memory_time TEXT,
        source_table TEXT,
        content_text TEXT,
        content_json TEXT,
        conversion_status TEXT NOT NULL,
        sort_order INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS context_conversion_cache (
        dataset TEXT NOT NULL,
        event_id TEXT NOT NULL,
        source_hash TEXT NOT NULL,
        converter_version TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        llm_model TEXT NOT NULL,
        schema_version TEXT NOT NULL,
        role TEXT NOT NULL,
        content_text TEXT NOT NULL,
        content_json TEXT,
        status TEXT NOT NULL,
        response_json TEXT,
        error TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS unmapped_events (
        dataset TEXT NOT NULL,
        source_table TEXT NOT NULL,
        object_id TEXT,
        object_key_json TEXT,
        reason TEXT NOT NULL,
        raw_json TEXT,
        source_hash TEXT NOT NULL
    )
    """,
]


VISIT_INDEX_DDL = [
    "CREATE INDEX IF NOT EXISTS idx_visits_subject_time ON visits(dataset, subject_id, admittime, dischtime)",
    "CREATE INDEX IF NOT EXISTS idx_visits_hadm ON visits(dataset, hadm_id)",
]


LARGE_INDEX_DDL = [
    "CREATE INDEX IF NOT EXISTS idx_events_anchor ON source_events(dataset, hadm_id, object_id, event_time)",
    "CREATE INDEX IF NOT EXISTS idx_events_subject_time ON source_events(dataset, subject_id, event_time)",
    "CREATE INDEX IF NOT EXISTS idx_memory_subject_time ON memory_entries(dataset, subject_id, memory_time)",
    "CREATE INDEX IF NOT EXISTS idx_cache_event ON context_conversion_cache(dataset, event_id, source_hash, converter_version, prompt_version, llm_model, schema_version)",
]


VIEW_DDL = """
CREATE OR REPLACE VIEW subject_memory_timeline AS
SELECT
    dataset,
    memory_id,
    memory_type,
    role,
    subject_id,
    hadm_id,
    event_id,
    object_id,
    memory_time,
    source_table,
    content_text,
    content_json,
    conversion_status,
    sort_order
FROM memory_entries
UNION ALL
SELECT
    c.dataset,
    'cache:' || c.event_id || ':' || c.role || ':' || c.source_hash AS memory_id,
    'context' AS memory_type,
    c.role,
    e.subject_id,
    e.hadm_id,
    c.event_id,
    e.object_id,
    e.event_time AS memory_time,
    e.source_table,
    c.content_text,
    c.content_json,
    c.status AS conversion_status,
    CASE WHEN c.role = 'assistant' THEN 30 ELSE 31 END AS sort_order
FROM context_conversion_cache c
JOIN source_events e
  ON e.dataset = c.dataset
 AND e.event_id = c.event_id
 AND e.source_hash = c.source_hash
WHERE c.status = 'ok'
"""


def initialize_schema(conn: duckdb.DuckDBPyConnection) -> None:
    for ddl in TABLE_DDL:
        conn.execute(ddl)
    _migrate_existing_schema(conn)
    conn.execute(VIEW_DDL)


def create_indexes(conn: duckdb.DuckDBPyConnection, mode: str = "visits") -> None:
    if mode not in {"none", "visits", "all"}:
        raise ValueError(f"unknown index mode: {mode}")
    if mode == "none":
        return
    ddls = [*VISIT_INDEX_DDL]
    if mode == "all":
        ddls.extend(LARGE_INDEX_DDL)
    for ddl in ddls:
        conn.execute(ddl)


def clear_schema(conn: duckdb.DuckDBPyConnection) -> None:
    conn.execute("DROP VIEW IF EXISTS subject_memory_timeline")
    for table in (
        "context_conversion_cache",
        "memory_entries",
        "note_sections",
        "source_events",
        "unmapped_events",
        "visits",
    ):
        conn.execute(f"DROP TABLE IF EXISTS {table}")


def _migrate_existing_schema(conn: duckdb.DuckDBPyConnection) -> None:
    try:
        conn.execute("ALTER TABLE source_events ADD COLUMN IF NOT EXISTS visit_ref TEXT")
    except duckdb.Error:
        columns = {row[1] for row in conn.execute("PRAGMA table_info('source_events')").fetchall()}
        if "visit_ref" not in columns:
            conn.execute("ALTER TABLE source_events ADD COLUMN visit_ref TEXT")

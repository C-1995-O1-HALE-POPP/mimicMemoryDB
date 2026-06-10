from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from .build import default_db_path
from .schema import initialize_schema


def validate_dataset(dataset: str, db_path: Path | None = None, check_duplicate_anchors: bool = True) -> dict[str, Any]:
    path = db_path or default_db_path(dataset)
    conn = duckdb.connect(str(path))
    try:
        initialize_schema(conn)
        table_counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("visits", "source_events", "note_sections", "memory_entries", "context_conversion_cache", "unmapped_events")
        }
        null_time_count = conn.execute(
            "SELECT COUNT(*) FROM source_events WHERE dataset = ? AND event_time IS NULL",
            [dataset],
        ).fetchone()[0]
        duplicate_anchor_count = None
        if check_duplicate_anchors:
            duplicate_anchor_count = conn.execute(
                """
                SELECT COUNT(*)
                FROM (
                    SELECT hadm_id, object_id, event_time, COUNT(*) AS n
                    FROM source_events
                    WHERE dataset = ?
                    GROUP BY hadm_id, object_id, event_time
                    HAVING COUNT(*) > 1
                )
                """,
                [dataset],
            ).fetchone()[0]
        unmapped_by_reason = dict(
            conn.execute(
                """
                SELECT reason, COUNT(*)
                FROM unmapped_events
                WHERE dataset = ?
                GROUP BY reason
                ORDER BY reason
                """,
                [dataset],
            ).fetchall()
        )
        cache_health = dict(
            conn.execute(
                """
                SELECT status, COUNT(*)
                FROM context_conversion_cache
                WHERE dataset = ?
                GROUP BY status
                ORDER BY status
                """,
                [dataset],
            ).fetchall()
        )
        return {
            "dataset": dataset,
            "db_path": str(path),
            "table_counts": table_counts,
            "null_time_source_events": null_time_count,
            "duplicate_anchor_groups": duplicate_anchor_count,
            "duplicate_anchor_check": "full" if check_duplicate_anchors else "skipped",
            "unmapped_by_reason": unmapped_by_reason,
            "cache_health": cache_health,
        }
    finally:
        conn.close()

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from .build import default_db_path
from .llm import LLMConfig, call_openai_compatible
from .note_parser import extract_sections, sections_to_dict
from .schema import initialize_schema
from .utils import json_dumps, stable_hash


CONVERTER_VERSION = "regex+lazy-llm-v1"
PROMPT_VERSION = "context-json-v1"
SCHEMA_VERSION = "context-messages-v1"


@dataclass(frozen=True)
class TrajectoryConfig:
    dataset: str
    db_path: Path | None
    hadm_id: str
    object_id: str
    timestamp: str
    start_time: str | None = None
    end_time: str | None = None
    output_format: str = "json"
    llm: LLMConfig = LLMConfig(enabled=False)


def load_trajectory(config: TrajectoryConfig) -> dict[str, Any]:
    db_path = config.db_path or default_db_path(config.dataset)
    conn = duckdb.connect(str(db_path))
    try:
        initialize_schema(conn)
        anchor = _resolve_anchor(conn, config)
        subject_id = anchor["subject_id"]
        start_time = config.start_time or _first_subject_time(conn, config.dataset, subject_id)
        end_time = config.end_time or config.timestamp
        note_memory = _memory_rows(conn, config.dataset, subject_id, start_time, end_time, "note")
        _attach_note_memory_sections(note_memory)
        source_events = _source_events(conn, config.dataset, subject_id, start_time, end_time)
        event_memory = _memory_rows(conn, config.dataset, subject_id, start_time, end_time, "event")
        if not event_memory:
            event_memory = [_event_memory_from_source_event(event) for event in source_events]
        materialized_context = _memory_rows(conn, config.dataset, subject_id, start_time, end_time, "context")
        generated_context, cache_meta = _context_memory(conn, source_events, config.llm)
        context_memory = sorted(
            [*materialized_context, *generated_context],
            key=lambda item: (
                item.get("memory_time") is None,
                item.get("memory_time") or "",
                item.get("hadm_id") or "",
                item.get("sort_order") or 0,
                item.get("memory_id") or "",
            ),
        )
        merged = sorted(
            [*note_memory, *event_memory, *context_memory],
            key=lambda item: (
                item.get("memory_time") is None,
                item.get("memory_time") or "",
                item.get("hadm_id") or "",
                item.get("sort_order") or 0,
                item.get("memory_id") or "",
            ),
        )
        aligned = _longmedbench_format(subject_id, anchor, note_memory, event_memory, context_memory, cache_meta)
        return {
            "dataset": config.dataset,
            "anchor": anchor,
            "subject_id": subject_id,
            "time_window": {"start_time": start_time, "end_time": end_time},
            "note_memory": note_memory,
            "event_memory": event_memory,
            "context_memory": context_memory,
            "longmedbench_format": aligned,
            "trajectory": merged,
            "cache": cache_meta,
        }
    finally:
        conn.close()


def warm_cache(config: TrajectoryConfig) -> dict[str, Any]:
    db_path = config.db_path or default_db_path(config.dataset)
    conn = duckdb.connect(str(db_path))
    try:
        initialize_schema(conn)
        anchor = _resolve_anchor(conn, config)
        subject_id = anchor["subject_id"]
        start_time = config.start_time or _first_subject_time(conn, config.dataset, subject_id)
        end_time = config.end_time or config.timestamp
        source_events = _source_events(conn, config.dataset, subject_id, start_time, end_time)
        _, cache_meta = _context_memory(conn, source_events, config.llm)
        return {"dataset": config.dataset, "anchor": anchor, "cache": cache_meta}
    finally:
        conn.close()


def render_trajectory(result: dict[str, Any], output_format: str) -> str:
    if output_format == "jsonl":
        return "\n".join(json.dumps(item, ensure_ascii=False, sort_keys=True) for item in result["trajectory"]) + "\n"
    return json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _longmedbench_format(
    subject_id: str,
    anchor: dict[str, Any],
    note_memory: list[dict[str, Any]],
    event_memory: list[dict[str, Any]],
    context_memory: list[dict[str, Any]],
    cache_meta: dict[str, int],
) -> dict[str, Any]:
    events = []
    for row in event_memory:
        payload = row.get("content_json") if isinstance(row.get("content_json"), dict) else {}
        if {"event_id", "event_type", "timestamp", "visit_ref", "content"}.issubset(payload):
            events.append(payload)
        else:
            events.append(
                {
                    "event_id": row.get("event_id"),
                    "event_type": row.get("source_table"),
                    "timestamp": row.get("memory_time"),
                    "visit_ref": None,
                    "content": payload or {"text": row.get("content_text")},
                }
            )

    notes = []
    for row in note_memory:
        payload = row.get("content_json") if isinstance(row.get("content_json"), dict) else {}
        notes.append(
            {
                "event_id": row.get("event_id"),
                "note_id": row.get("object_id"),
                "timestamp": row.get("memory_time"),
                "visit_ref": payload.get("visit_ref"),
                "source_table": row.get("source_table"),
                "text": payload.get("text") or row.get("content_text") or "",
                "sections": payload.get("sections") or {},
            }
        )

    messages = [{"role": "system", "content": f"LongMedBench-style context memory for patient {subject_id}."}]
    messages.extend(
        {
            "role": row.get("role") or "user",
            "content": row.get("content_text") or json_dumps(row.get("content_json") or {}),
        }
        for row in context_memory
        if row.get("role") in {"system", "user", "assistant"} or row.get("content_text")
    )

    return {
        "event_memory": events,
        "note_memory": notes,
        "context_memory": {
            "patient_id": subject_id,
            "visit_id": anchor.get("visit_ref"),
            "messages": messages,
            "token_usage": {
                "chat": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "embeddings": {"input_tokens": 0, "total_tokens": 0},
            },
            "source": {"anchor": anchor},
            "build_cfg": {"lazy_context_cache": True, **cache_meta},
        },
    }


def _resolve_anchor(conn: duckdb.DuckDBPyConnection, config: TrajectoryConfig) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT dataset, event_id, subject_id, hadm_id, visit_ref, source_table, event_type, action_type,
               object_id, object_key_json, event_time, time_source, source_hash
        FROM source_events
        WHERE dataset = ? AND hadm_id = ? AND object_id = ? AND event_time = ?
        ORDER BY source_table, event_type, event_id
        """,
        [config.dataset, config.hadm_id, config.object_id, config.timestamp],
    ).fetchall()
    cols = [desc[0] for desc in conn.description]
    candidates = [dict(zip(cols, row)) for row in rows]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise ValueError(f"no anchor event matched hadm_id={config.hadm_id} object_id={config.object_id} timestamp={config.timestamp}")
    raise ValueError("ambiguous anchor event: " + json_dumps(candidates[:20]))


def _first_subject_time(conn: duckdb.DuckDBPyConnection, dataset: str, subject_id: str) -> str | None:
    row = conn.execute(
        """
        SELECT event_time
        FROM source_events
        WHERE dataset = ? AND subject_id = ? AND event_time IS NOT NULL
        ORDER BY event_time
        LIMIT 1
        """,
        [dataset, subject_id],
    ).fetchone()
    return row[0] if row else None


def _memory_rows(
    conn: duckdb.DuckDBPyConnection,
    dataset: str,
    subject_id: str,
    start_time: str | None,
    end_time: str | None,
    memory_type: str,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT dataset, memory_id, memory_type, role, subject_id, hadm_id, event_id, object_id,
               memory_time, source_table, content_text, content_json, conversion_status, sort_order
        FROM memory_entries
        WHERE dataset = ?
          AND subject_id = ?
          AND memory_type = ?
          AND (? IS NULL OR memory_time IS NULL OR memory_time >= ?)
          AND (? IS NULL OR memory_time IS NULL OR memory_time <= ?)
        ORDER BY memory_time NULLS LAST, hadm_id, sort_order, memory_id
        """,
        [dataset, subject_id, memory_type, start_time, start_time, end_time, end_time],
    ).fetchall()
    cols = [desc[0] for desc in conn.description]
    return [_decode_content(dict(zip(cols, row))) for row in rows]


def _source_events(
    conn: duckdb.DuckDBPyConnection,
    dataset: str,
    subject_id: str,
    start_time: str | None,
    end_time: str | None,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT dataset, event_id, subject_id, hadm_id, visit_ref, source_table, event_type, action_type,
               object_id, object_key_json, event_time, time_source, parameters_json,
               observation_text, raw_json, source_hash
        FROM source_events
        WHERE dataset = ?
          AND subject_id = ?
          AND (? IS NULL OR event_time IS NULL OR event_time >= ?)
          AND (? IS NULL OR event_time IS NULL OR event_time <= ?)
        ORDER BY event_time NULLS LAST, hadm_id, source_table, event_id
        """,
        [dataset, subject_id, start_time, start_time, end_time, end_time],
    ).fetchall()
    cols = [desc[0] for desc in conn.description]
    events = [_decode_event(dict(zip(cols, row))) for row in rows]
    _attach_note_text_and_sections(conn, events)
    return events


def _event_memory_from_source_event(event: dict[str, Any]) -> dict[str, Any]:
    content_json = {
        "event_id": event["event_id"],
        "event_type": event["event_type"],
        "timestamp": event["event_time"],
        "visit_ref": event.get("visit_ref"),
        "content": {
            "action_type": event["action_type"],
            "parameters": event.get("parameters") or {},
            "observation": event.get("observation_text"),
            "object_id": event["object_id"],
            "object_key": event.get("object_key") or {},
            "source_table": event["source_table"],
            "time_source": event.get("time_source"),
        },
    }
    content_text = f"Type: {event['event_type']}; Visit_id: {event.get('visit_ref')}; HADM_ID: {event['hadm_id']}; Object: {event['object_id']}; Timestamp: {event['event_time']}"
    return {
        "dataset": event["dataset"],
        "memory_id": stable_hash({"memory_type": "event", "event_id": event["event_id"]}),
        "memory_type": "event",
        "role": None,
        "subject_id": event["subject_id"],
        "hadm_id": event["hadm_id"],
        "event_id": event["event_id"],
        "object_id": event["object_id"],
        "memory_time": event["event_time"],
        "source_table": event["source_table"],
        "content_text": content_text,
        "content_json": content_json,
        "conversion_status": "derived_event_memory",
        "sort_order": 20,
    }


def _attach_note_memory_sections(note_memory: list[dict[str, Any]]) -> None:
    for row in note_memory:
        text = row.get("content_text") or ""
        sections = sections_to_dict(extract_sections(text))
        payload = row.get("content_json") if isinstance(row.get("content_json"), dict) else {}
        payload["sections"] = sections
        row["content_json"] = payload


def _attach_note_text_and_sections(conn: duckdb.DuckDBPyConnection, events: list[dict[str, Any]]) -> None:
    event_ids = [event["event_id"] for event in events if "note" in str(event.get("source_table") or "") or "note" in str(event.get("event_type") or "")]
    if not event_ids:
        return
    placeholders = ", ".join(["?"] * len(event_ids))
    rows = conn.execute(
        f"""
        SELECT event_id, content_text
        FROM memory_entries
        WHERE memory_type = 'note'
          AND event_id IN ({placeholders})
        """,
        event_ids,
    ).fetchall()
    by_event = {event_id: text or "" for event_id, text in rows}
    for event in events:
        text = by_event.get(event["event_id"])
        if text is None:
            continue
        event["note_text"] = text
        raw = event.get("raw") if isinstance(event.get("raw"), dict) else {}
        raw["text"] = text
        event["raw"] = raw
        event["sections"] = sections_to_dict(extract_sections(text))


def _context_memory(
    conn: duckdb.DuckDBPyConnection,
    events: list[dict[str, Any]],
    llm: LLMConfig,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    out: list[dict[str, Any]] = []
    meta = {"cache_hits": 0, "cache_misses": 0, "llm_calls": 0, "unresolved_context_conversions": 0}
    for event in events:
        deterministic, sufficient = _deterministic_context(event)
        out.extend(deterministic)
        if sufficient:
            continue
        cached = _cache_lookup(conn, event, llm)
        if cached:
            meta["cache_hits"] += len(cached)
            out.extend(cached)
            continue
        meta["cache_misses"] += 1
        if not llm.usable() or not _llm_candidate(event):
            meta["unresolved_context_conversions"] += 1
            continue
        try:
            converted = _llm_convert(conn, event, llm)
        except Exception as exc:  # noqa: BLE001 - failures should not block trajectory output.
            _cache_error(conn, event, llm, str(exc))
            meta["unresolved_context_conversions"] += 1
            continue
        meta["llm_calls"] += 1
        out.extend(converted)
    out.sort(key=lambda item: (item.get("memory_time") is None, item.get("memory_time") or "", item.get("sort_order", 0), item.get("memory_id", "")))
    return out, meta


def _deterministic_context(event: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    payload = {
        "action_type": event["action_type"],
        "event_type": event["event_type"],
        "timestamp": event["event_time"],
        "visit_ref": event.get("visit_ref"),
        "object_id": event["object_id"],
        "parameters": event.get("parameters") or {},
    }
    assistant = _context_row(event, "assistant", "action", payload, "deterministic_action_context", 30)
    messages = [assistant]
    observation = event.get("observation_text")
    sections = event.get("sections") or {}
    if sections and (set(sections) - {"full_note"}):
        feedback_payload = {"timestamp": event["event_time"], "object_id": event["object_id"], "sections": sections}
        messages.append(_context_row(event, "user", "note feedback", feedback_payload, "regex_note_context", 31))
        return messages, True
    if observation and not _llm_candidate(event):
        feedback_payload = {"timestamp": event["event_time"], "object_id": event["object_id"], "observation": observation}
        messages.append(_context_row(event, "user", "observation", feedback_payload, "deterministic_observation_context", 31))
        return messages, True
    return messages, not _llm_candidate(event)


def _context_row(event: dict[str, Any], role: str, label: str, payload: dict[str, Any], status: str, sort_order: int) -> dict[str, Any]:
    content_text = f"{label}: {json_dumps(payload)}"
    memory_id = stable_hash({"memory_type": "context", "event_id": event["event_id"], "role": role, "status": status, "payload": payload})
    return {
        "dataset": event["dataset"],
        "memory_id": memory_id,
        "memory_type": "context",
        "role": role,
        "subject_id": event["subject_id"],
        "hadm_id": event["hadm_id"],
        "event_id": event["event_id"],
        "object_id": event["object_id"],
        "memory_time": event["event_time"],
        "source_table": event["source_table"],
        "content_text": content_text,
        "content_json": payload,
        "conversion_status": status,
        "sort_order": sort_order,
    }


def _llm_candidate(event: dict[str, Any]) -> bool:
    source_table = str(event.get("source_table") or "")
    return source_table in {"note.discharge", "note.radiology", "mimic_iii.noteevents"}


def _cache_lookup(conn: duckdb.DuckDBPyConnection, event: dict[str, Any], llm: LLMConfig) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT role, content_text, content_json, status
        FROM context_conversion_cache
        WHERE dataset = ?
          AND event_id = ?
          AND source_hash = ?
          AND converter_version = ?
          AND prompt_version = ?
          AND llm_model = ?
          AND schema_version = ?
          AND status = 'ok'
        ORDER BY role
        """,
        [event["dataset"], event["event_id"], event["source_hash"], CONVERTER_VERSION, PROMPT_VERSION, llm.cache_model, SCHEMA_VERSION],
    ).fetchall()
    out = []
    for idx, (role, content_text, content_json, status) in enumerate(rows):
        payload = json.loads(content_json) if content_json else {}
        memory_id = stable_hash({"memory_type": "context", "event_id": event["event_id"], "role": role, "cache": content_text})
        out.append(
            {
                "dataset": event["dataset"],
                "memory_id": memory_id,
                "memory_type": "context",
                "role": role,
                "subject_id": event["subject_id"],
                "hadm_id": event["hadm_id"],
                "event_id": event["event_id"],
                "object_id": event["object_id"],
                "memory_time": event["event_time"],
                "source_table": event["source_table"],
                "content_text": content_text,
                "content_json": payload,
                "conversion_status": "cache_" + status,
                "sort_order": 40 + idx,
            }
        )
    return out


def _llm_convert(conn: duckdb.DuckDBPyConnection, event: dict[str, Any], llm: LLMConfig) -> list[dict[str, Any]]:
    prompt = (
        "Return JSON of shape {\"messages\":[{\"role\":\"assistant|user\",\"content\":\"...\",\"payload\":{...}}]}.\n"
        "Do not invent clinical facts. Use only this event payload:\n"
        + json_dumps(
            {
                "event_id": event["event_id"],
                "source_table": event["source_table"],
                "event_type": event["event_type"],
                "action_type": event["action_type"],
                "timestamp": event["event_time"],
                "visit_ref": event.get("visit_ref"),
                "object_id": event["object_id"],
                "parameters": event.get("parameters"),
                "observation": event.get("observation_text"),
                "raw": event.get("raw"),
            }
        )
    )
    response = call_openai_compatible(llm, prompt)
    messages = response["parsed"].get("messages", [])
    if not isinstance(messages, list):
        raise ValueError("LLM parsed response must include a messages list")
    now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    out: list[dict[str, Any]] = []
    for idx, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "user")
        if role not in {"assistant", "user"}:
            role = "user"
        content = str(message.get("content") or "")
        payload = message.get("payload") if isinstance(message.get("payload"), dict) else {"content": content}
        conn.execute(
            """
            INSERT INTO context_conversion_cache
            (dataset, event_id, source_hash, converter_version, prompt_version, llm_model, schema_version,
             role, content_text, content_json, status, response_json, error, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ok', ?, NULL, ?)
            """,
            [
                event["dataset"],
                event["event_id"],
                event["source_hash"],
                CONVERTER_VERSION,
                PROMPT_VERSION,
                llm.cache_model,
                SCHEMA_VERSION,
                role,
                content,
                json_dumps(payload),
                json_dumps(response["raw_response"]),
                now,
            ],
        )
        out.append(_context_row(event, role, "llm context", payload, "llm_context", 40 + idx))
        out[-1]["content_text"] = content
    return out


def _cache_error(conn: duckdb.DuckDBPyConnection, event: dict[str, Any], llm: LLMConfig, error: str) -> None:
    conn.execute(
        """
        INSERT INTO context_conversion_cache
        (dataset, event_id, source_hash, converter_version, prompt_version, llm_model, schema_version,
         role, content_text, content_json, status, response_json, error, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'user', '', NULL, 'error', NULL, ?, ?)
        """,
        [
            event["dataset"],
            event["event_id"],
            event["source_hash"],
            CONVERTER_VERSION,
            PROMPT_VERSION,
            llm.cache_model,
            SCHEMA_VERSION,
            error,
            dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        ],
    )


def _decode_content(row: dict[str, Any]) -> dict[str, Any]:
    if row.get("content_json"):
        try:
            row["content_json"] = json.loads(row["content_json"])
        except json.JSONDecodeError:
            pass
    return row


def _decode_event(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("parameters_json", "object_key_json", "raw_json"):
        if row.get(key):
            try:
                decoded = json.loads(row[key])
            except json.JSONDecodeError:
                decoded = row[key]
            if key == "parameters_json":
                row["parameters"] = decoded
            elif key == "raw_json":
                row["raw"] = decoded
            else:
                row["object_key"] = decoded
    return row

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import sys
import warnings
from pathlib import Path
from typing import Any, Iterable, Iterator

try:  # Optional acceleration path. The pure csv reader remains the fallback.
    import polars as pl
except Exception:  # pragma: no cover - depends on local optional dependency.
    deps_path = Path(__file__).resolve().parents[2] / ".deps" / "polars"
    if deps_path.exists():
        sys.path.insert(0, str(deps_path))
        try:
            import polars as pl
        except Exception:
            pl = None
    else:
        pl = None


Json = dict[str, Any]


def stable_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def maybe_json(value: Any) -> str | None:
    if value in (None, "", {}, []):
        return None
    return json_dumps(value)


def normalize_row(row: dict[str, Any]) -> dict[str, str]:
    return {str(k).lower(): "" if v is None else str(v) for k, v in row.items()}


def open_csv_rows(path: Path) -> Iterator[dict[str, str]]:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                yield normalize_row(row)
    else:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                yield normalize_row(row)


def open_csv_row_batches(
    path: Path,
    *,
    limit: int | None = None,
    batch_size: int = 100_000,
    backend: str = "auto",
    row_offset: int = 0,
) -> Iterator[list[tuple[int, dict[str, str]]]]:
    if backend not in {"auto", "polars", "csv"}:
        raise ValueError(f"unknown reader backend: {backend}")
    if backend in {"auto", "polars"} and pl is not None:
        try:
            yield from _open_csv_row_batches_polars(path, limit=limit, batch_size=batch_size, row_offset=row_offset)
            return
        except Exception:
            if backend == "polars":
                raise
    yield from _open_csv_row_batches_python(path, limit=limit, batch_size=batch_size, row_offset=row_offset)


def _open_csv_row_batches_python(
    path: Path,
    *,
    limit: int | None,
    batch_size: int,
    row_offset: int,
) -> Iterator[list[tuple[int, dict[str, str]]]]:
    batch: list[tuple[int, dict[str, str]]] = []
    emitted = 0
    for row_idx, row in enumerate(open_csv_rows(path)):
        if row_idx < row_offset:
            continue
        if limit is not None and emitted >= limit:
            break
        batch.append((row_idx, row))
        emitted += 1
        if len(batch) >= batch_size:
            yield batch
            batch = []
    if batch:
        yield batch


def _open_csv_row_batches_polars(
    path: Path,
    *,
    limit: int | None,
    batch_size: int,
    row_offset: int,
) -> Iterator[list[tuple[int, dict[str, str]]]]:
    assert pl is not None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        reader = pl.read_csv_batched(
            path,
            infer_schema_length=0,
            missing_utf8_is_empty_string=True,
            ignore_errors=True,
            truncate_ragged_lines=True,
            batch_size=batch_size,
            n_rows=limit,
            skip_rows_after_header=row_offset,
        )
    next_row_idx = row_offset
    while True:
        frames = reader.next_batches(1)
        if not frames:
            break
        frame = frames[0]
        columns = [str(column).lower() for column in frame.columns]
        rows: list[tuple[int, dict[str, str]]] = []
        for values in frame.iter_rows(named=False):
            row = {column: "" if value is None else str(value) for column, value in zip(columns, values)}
            rows.append((next_row_idx, row))
            next_row_idx += 1
        if rows:
            yield rows


def read_lookup(path: Path, key: str, limit: int | None = None) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    if not path.exists():
        return out
    for idx, row in enumerate(open_csv_rows(path)):
        if limit is not None and idx >= limit:
            break
        value = row.get(key.lower(), "")
        if value:
            out[value] = row
    return out


def read_grouped(path: Path, key: str, limit: int | None = None) -> dict[str, list[dict[str, str]]]:
    out: dict[str, list[dict[str, str]]] = {}
    if not path.exists():
        return out
    for idx, row in enumerate(open_csv_rows(path)):
        if limit is not None and idx >= limit:
            break
        value = row.get(key.lower(), "")
        if value:
            out.setdefault(value, []).append(row)
    return out


def first_present(row: dict[str, str], fields: Iterable[str]) -> tuple[str | None, str | None]:
    for field in fields:
        key = field.lower()
        value = row.get(key)
        if value not in (None, ""):
            return value, key
    return None, None


def compact_payload(row: dict[str, str], fields: Iterable[str]) -> dict[str, str]:
    payload: dict[str, str] = {}
    for field in fields:
        key = field.lower()
        value = row.get(key)
        if value not in (None, ""):
            payload[key] = value
    return payload


def lower_set(values: Iterable[str]) -> set[str]:
    return {value.lower() for value in values}


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_root(candidates: list[Path]) -> Path:
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def batch_iter(rows: Iterable[tuple], batch_size: int) -> Iterator[list[tuple]]:
    batch: list[tuple] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= batch_size:
            yield batch
            batch = []
    if batch:
        yield batch

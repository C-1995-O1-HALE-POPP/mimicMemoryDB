from __future__ import annotations

import argparse
import json
from pathlib import Path

from .build import BuildConfig, build_all, build_dataset, default_db_path, default_root_for
from .llm import LLMConfig
from .specs import DATASET_MIMIC_III, DATASET_MIMIC_IV, DATASETS
from .trajectory import TrajectoryConfig, load_trajectory, render_trajectory, warm_cache
from .validation import validate_dataset


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mimic-memory")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="Build memory DuckDB files from raw MIMIC tables.")
    build.add_argument("--dataset", choices=[*DATASETS, "all"], default="all")
    build.add_argument("--mimic-iv-root", type=Path, default=None)
    build.add_argument("--mimic-iii-root", type=Path, default=None)
    build.add_argument("--output-root", type=Path, default=Path("data/memory_dbs"))
    build.add_argument("--db-path", type=Path, default=None, help="Only valid when building a single dataset.")
    build.add_argument("--limit-per-table", type=int, default=None, help="Testing/debug limit; omit for full build.")
    build.add_argument("--append", action="store_true", help="Append to an existing database instead of replacing it.")
    build.add_argument("--resume", action="store_true", help="Resume an interrupted build by skipping completed tables and continuing the last started table.")
    build.add_argument("--batch-size", type=int, default=50000, help="DuckDB insert flush batch size.")
    build.add_argument("--reader-batch-size", type=int, default=100000, help="CSV reader batch size.")
    build.add_argument("--reader-backend", choices=["auto", "polars", "csv"], default="auto")
    build.add_argument("--only-source-table", default=None, help="Process only one SourceSpec table, useful for chunked resume of very large tables.")
    build.add_argument("--progress", action="store_true", help="Show table-level progress bars/logs.")
    build.add_argument("--store-note-section-text", action="store_true", help="Store section text in note_sections; by default only offsets/hashes are stored to avoid duplicating full notes.")
    build.add_argument("--store-raw-json", action="store_true", help="Store compact raw source payloads in source_events/unmapped_events. Default off for full-build size.")
    build.add_argument("--materialize-event-memory", action="store_true", help="Also store EventMemory rows in memory_entries. Default off; trajectory derives EventMemory from source_events.")
    build.add_argument("--index-mode", choices=["none", "visits", "all"], default="visits", help="Index build strategy. 'all' can be memory-heavy on full MIMIC event tables.")

    trajectory = sub.add_parser("trajectory", help="Output patient-level memory trajectory for an anchor event.")
    _add_trajectory_args(trajectory)

    warm = sub.add_parser("warm-cache", help="Targeted lazy context conversion for one trajectory window.")
    _add_trajectory_args(warm)

    validate = sub.add_parser("validate", help="Validate a built memory database.")
    validate.add_argument("--dataset", choices=DATASETS, required=True)
    validate.add_argument("--db-path", type=Path, default=None)
    validate.add_argument("--output-root", type=Path, default=Path("data/memory_dbs"))
    validate.add_argument("--skip-duplicate-anchor-check", action="store_true", help="Skip the expensive full duplicate-anchor group-by for very large full builds.")

    args = parser.parse_args(argv)
    if args.command == "build":
        result = _run_build(args)
    elif args.command == "trajectory":
        result = load_trajectory(_trajectory_config(args))
        print(render_trajectory(result, args.format), end="")
        return 0
    elif args.command == "warm-cache":
        result = warm_cache(_trajectory_config(args))
    elif args.command == "validate":
        db_path = args.db_path or default_db_path(args.dataset, args.output_root)
        result = validate_dataset(args.dataset, db_path, check_duplicate_anchors=not args.skip_duplicate_anchor_check)
    else:  # pragma: no cover
        parser.error("unknown command")
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def _add_trajectory_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dataset", choices=DATASETS, required=True)
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--output-root", type=Path, default=Path("data/memory_dbs"))
    parser.add_argument("--hadm-id", "--hadam-id", dest="hadm_id", required=True)
    parser.add_argument("--object-id", required=True)
    parser.add_argument("--timestamp", required=True)
    parser.add_argument("--start-time", default=None)
    parser.add_argument("--end-time", default=None)
    parser.add_argument("--format", choices=["json", "jsonl"], default="json")
    parser.add_argument("--llm-base-url", default=None)
    parser.add_argument("--llm-model", default=None)
    parser.add_argument("--llm-api-key-env", default="OPENAI_API_KEY")
    parser.add_argument("--llm-timeout", type=float, default=60.0)
    parser.add_argument("--no-llm", action="store_true")


def _run_build(args: argparse.Namespace) -> dict:
    if args.dataset == "all":
        if args.db_path is not None:
            raise SystemExit("--db-path is only valid for a single dataset build")
        return build_all(
            output_root=args.output_root,
            limit_per_table=args.limit_per_table,
            replace=not args.append and not args.resume,
            batch_size=args.batch_size,
            reader_batch_size=args.reader_batch_size,
            reader_backend=args.reader_backend,
            progress=args.progress,
            store_note_section_text=args.store_note_section_text,
            store_raw_json=args.store_raw_json,
            materialize_event_memory=args.materialize_event_memory,
            index_mode=args.index_mode,
            resume=args.resume,
            only_source_table=args.only_source_table,
        )
    root = _root_arg(args, args.dataset)
    db_path = args.db_path or default_db_path(args.dataset, args.output_root)
    stats = build_dataset(
        BuildConfig(
            dataset=args.dataset,
            root=root,
            db_path=db_path,
            replace=not args.append and not args.resume,
            limit_per_table=args.limit_per_table,
            batch_size=args.batch_size,
            reader_batch_size=args.reader_batch_size,
            reader_backend=args.reader_backend,
            progress=args.progress,
            store_note_section_text=args.store_note_section_text,
            store_raw_json=args.store_raw_json,
            materialize_event_memory=args.materialize_event_memory,
            index_mode=args.index_mode,
            resume=args.resume,
            only_source_table=args.only_source_table,
        )
    )
    return stats.as_dict()


def _root_arg(args: argparse.Namespace, dataset: str) -> Path:
    if dataset == DATASET_MIMIC_IV:
        return args.mimic_iv_root or default_root_for(dataset)
    if dataset == DATASET_MIMIC_III:
        return args.mimic_iii_root or default_root_for(dataset)
    raise ValueError(dataset)


def _trajectory_config(args: argparse.Namespace) -> TrajectoryConfig:
    db_path = args.db_path or default_db_path(args.dataset, args.output_root)
    llm = LLMConfig(
        base_url=args.llm_base_url,
        model=args.llm_model,
        api_key_env=args.llm_api_key_env,
        timeout=args.llm_timeout,
        enabled=not args.no_llm,
    )
    return TrajectoryConfig(
        dataset=args.dataset,
        db_path=db_path,
        hadm_id=args.hadm_id,
        object_id=args.object_id,
        timestamp=args.timestamp,
        start_time=args.start_time,
        end_time=args.end_time,
        output_format=args.format,
        llm=llm,
    )

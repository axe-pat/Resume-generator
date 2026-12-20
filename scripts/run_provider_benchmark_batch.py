#!/usr/bin/env python3
"""Run an exact resume benchmark corpus without touching discovery/jobs.xlsx.

This is intentionally narrower than jobs.py: it consumes an explicit queue JSON,
invokes the existing run_app.py pipeline for each existing application folder,
and archives provider-specific artifacts plus logs under one benchmark directory.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TELEMETRY_ENV = "RESUME_LLM_TELEMETRY_PATH"
RUNTIME_MODE_ENV = "RESUME_GENERATOR_MODE"
SUMMARY_SELECTOR_ENV = "RESUME_V2_SUMMARY_SELECTOR"
SKILLS_SELECTOR_ENV = "RESUME_V2_SKILLS_SELECTOR"


def _slug(value: object) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", str(value or "")).strip("_")[:100]


def _load_queue(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not payload:
        raise ValueError(f"{path} must contain a non-empty JSON list")

    seen_ids: set[str] = set()
    rows: list[dict] = []
    for position, raw in enumerate(payload, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"Queue entry {position} is not an object")
        row_id = str(raw.get("id") or "").strip()
        company = str(raw.get("company") or "").strip()
        app_dir = Path(str(raw.get("folder_path") or raw.get("bundle_dir") or "")).expanduser()
        if not row_id or not company or not app_dir:
            raise ValueError(f"Queue entry {position} requires id, company, and folder_path")
        if row_id in seen_ids:
            raise ValueError(f"Duplicate queue id: {row_id}")
        if not app_dir.is_dir():
            raise ValueError(f"Application folder does not exist: {app_dir}")
        if not (app_dir / "jd.txt").is_file():
            raise ValueError(f"JD does not exist: {app_dir / 'jd.txt'}")
        seen_ids.add(row_id)
        rows.append({**raw, "_position": position, "_app_dir": app_dir})
    return rows


def _latest(path: Path, pattern: str) -> Path | None:
    matches = list(path.glob(pattern))
    return max(matches, key=lambda item: item.stat().st_mtime) if matches else None


def _run_one(
    row: dict,
    *,
    provider: str,
    model: str,
    runtime_mode: str,
    cursor_routing: str,
    cursor_basic_model: str,
    cursor_hard_model: str,
    summary_selector: str,
    skills_selector: str,
    timeout: int,
    artifact_root: Path,
) -> dict:
    position = int(row["_position"])
    company = str(row["company"])
    role = str(row.get("role_title") or "role")
    app_dir: Path = row["_app_dir"]
    job_root = artifact_root / f"{position:02d}_{_slug(company)}_{_slug(role)}"
    job_root.mkdir(parents=True, exist_ok=True)

    command = [
        sys.executable,
        str(ROOT / "run_app.py"),
        company,
        "--app-dir",
        str(app_dir),
        "--no-color",
        "--resume-only",
        "--provider",
        provider,
        "--model",
        model,
        "--no-smart-cost",
    ]
    if provider == "cursor":
        command.extend(
            [
                "--cursor-routing",
                cursor_routing,
                "--cursor-basic-model",
                cursor_basic_model,
                "--cursor-hard-model",
                cursor_hard_model,
            ]
        )
    env = os.environ.copy()
    env[TELEMETRY_ENV] = str(job_root / "llm_calls.jsonl")
    env[RUNTIME_MODE_ENV] = runtime_mode
    env[SUMMARY_SELECTOR_ENV] = summary_selector
    env[SKILLS_SELECTOR_ENV] = skills_selector
    started = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return_code = completed.returncode
        output = completed.stdout + completed.stderr
        error = "" if return_code == 0 else f"run_app exited {return_code}"
    except subprocess.TimeoutExpired as exc:
        return_code = 124
        output = (exc.stdout or "") + (exc.stderr or "")
        error = f"timed out after {timeout}s"
    elapsed = round(time.monotonic() - started, 1)
    (job_root / "run_app.log").write_text(output, encoding="utf-8")

    archived: list[str] = []
    if return_code == 0:
        for pattern in ("resume_*.txt", "resume_*.docx", "resume_*.pdf", "generation_audit_*.json"):
            source = _latest(app_dir, pattern)
            if source is None:
                continue
            target = job_root / source.name
            shutil.copy2(source, target)
            archived.append(str(target))

    return {
        "position": position,
        "source_rank": row.get("source_rank"),
        "id": str(row["id"]),
        "company": company,
        "role_title": role,
        "fit_score": row.get("fit_score"),
        "provider": provider,
        "model": model,
        "runtime_mode": runtime_mode,
        "cursor_routing": cursor_routing if provider == "cursor" else None,
        "cursor_basic_model": cursor_basic_model if provider == "cursor" else None,
        "cursor_hard_model": cursor_hard_model if provider == "cursor" else None,
        "summary_selector": summary_selector,
        "skills_selector": skills_selector,
        "success": return_code == 0,
        "return_code": return_code,
        "elapsed_seconds": elapsed,
        "app_dir": str(app_dir),
        "archived_artifacts": archived,
        "error": error,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queue-path", required=True, type=Path)
    parser.add_argument("--artifact-root", required=True, type=Path)
    parser.add_argument("--provider", default="anthropic", choices=("anthropic", "cursor"))
    parser.add_argument("--model", default="claude-sonnet-4-6")
    parser.add_argument(
        "--runtime-mode",
        required=True,
        choices=("legacy", "shadow", "v2"),
        help="Resume runtime to benchmark. Required so legacy and v2 cannot be confused.",
    )
    parser.add_argument("--cursor-routing", default="hybrid", choices=("hybrid", "auto", "grok"))
    parser.add_argument("--cursor-basic-model", default="auto")
    parser.add_argument("--cursor-hard-model", default="cursor-grok-4.6-high")
    parser.add_argument(
        "--summary-selector",
        default="shadow",
        choices=("off", "shadow", "apply"),
    )
    parser.add_argument(
        "--skills-selector",
        default="shadow",
        choices=("off", "shadow", "apply"),
    )
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=2400)
    args = parser.parse_args()

    if args.parallel < 1 or args.parallel > 8:
        parser.error("--parallel must be between 1 and 8")

    queue_path = args.queue_path.expanduser().resolve()
    artifact_root = args.artifact_root.expanduser().resolve()
    artifact_root.mkdir(parents=True, exist_ok=True)
    rows = _load_queue(queue_path)

    print(
        f"Generating {len(rows)} resumes with {args.provider}:{args.model} "
        f"runtime={args.runtime_mode} "
        f"(parallel={args.parallel}); jobs.xlsx is not opened."
    )
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.parallel) as executor:
        futures = {
            executor.submit(
                _run_one,
                row,
                provider=args.provider,
                model=args.model,
                runtime_mode=args.runtime_mode,
                cursor_routing=args.cursor_routing,
                cursor_basic_model=args.cursor_basic_model,
                cursor_hard_model=args.cursor_hard_model,
                summary_selector=args.summary_selector,
                skills_selector=args.skills_selector,
                timeout=args.timeout,
                artifact_root=artifact_root,
            ): row
            for row in rows
        }
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            marker = "OK" if result["success"] else "FAIL"
            print(
                f"[{marker}] {result['position']:02d} {result['company']} "
                f"({result['elapsed_seconds']}s)"
                + (f": {result['error']}" if result["error"] else ""),
                flush=True,
            )

    results.sort(key=lambda item: item["position"])
    summary = {
        "created_at": datetime.now().astimezone().isoformat(),
        "queue_path": str(queue_path),
        "provider": args.provider,
        "model": args.model,
        "runtime_mode": args.runtime_mode,
        "cursor_routing": args.cursor_routing if args.provider == "cursor" else None,
        "cursor_basic_model": args.cursor_basic_model if args.provider == "cursor" else None,
        "cursor_hard_model": args.cursor_hard_model if args.provider == "cursor" else None,
        "summary_selector": args.summary_selector,
        "skills_selector": args.skills_selector,
        "parallel": args.parallel,
        "jobs_xlsx_touched": False,
        "succeeded": sum(bool(item["success"]) for item in results),
        "failed": sum(not bool(item["success"]) for item in results),
        "results": results,
    }
    results_path = artifact_root / "results.json"
    results_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Results: {results_path}")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

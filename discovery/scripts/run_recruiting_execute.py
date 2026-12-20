#!/usr/bin/env python3
"""Execute step: act only on what Akshat ticked in the day's report.

Reads ../job_search/daily_reports/YYYY-MM-DD.md. Ticked "job" rows get a resume
(jobs.py generate --id ... --resume-only --budget-mode, default model). Ticked "invite" and
"followup" rows go to Outreach execute-invite-batch, which sends each one through the reviewed
LinkedIn path; invites stay within the daily caps (15 a day, 3 per company).

Dry run unless --execute. Run on the Mac (signed-in Chrome on port 9222 for invites,
Anthropic API for resumes). Writes YYYY-MM-DD-execute.json next to the report.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
for entry in (ROOT, ROOT / "discovery" / "scripts"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import build_daily_report as report  # noqa: E402

OUTREACH = ROOT.parent / "Outreach"
PYTHON = ROOT / "venv" / "bin" / "python"


def commands(day: date, ticks: dict[str, set[str]], execute: bool,
             report_dir: Path, batch_dir: Path) -> list[tuple[str, list[str], Path]]:
    out = []
    if ticks["job"]:
        cmd = [str(PYTHON), "jobs.py", "--no-color", "generate", "--id", ",".join(sorted(ticks["job"])),
               "--resume-only", "--budget-mode"]
        out.append(("resumes", cmd + ([] if execute else ["--dry-run"]), ROOT))
    messages = sorted(ticks["invite"]) + sorted(ticks.get("followup", set()))
    if messages:
        cmd = [str(OUTREACH / ".venv" / "bin" / "python"), "main.py", "execute-invite-batch",
               "--batch", str(batch_dir / f"{day.isoformat()}.json"), "--approve", ",".join(messages)]
        out.append(("linkedin", cmd + (["--execute"] if execute else []), OUTREACH))
    return out


def main(argv: list[str] | None = None, run=subprocess.run) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(report.PACIFIC).date())
    parser.add_argument("--execute", action="store_true", help="Generate and send for real; default is a dry run.")
    parser.add_argument("--report-dir", type=Path, default=report.REPORT_DIR)
    parser.add_argument("--batch-dir", type=Path, default=report.BATCH_DIR)
    args = parser.parse_args(argv)
    path = args.report_dir / f"{args.date.isoformat()}.md"
    if not path.exists():
        print(f"No report for {args.date}: {path}", file=sys.stderr)
        return 1
    ticks = report.ticked(path)
    steps = commands(args.date, ticks, args.execute, args.report_dir, args.batch_dir)
    summary = {"date": args.date.isoformat(), "mode": "execute" if args.execute else "dry_run",
               "approved": {kind: sorted(ids) for kind, ids in ticks.items()}, "steps": {}}
    if not steps:
        print("Nothing ticked in the report; nothing to do.")
    for name, cmd, cwd in steps:
        print(f"== {name}: {' '.join(cmd[1:])}", flush=True)
        result = run(cmd, cwd=cwd)
        summary["steps"][name] = result.returncode
    out = args.report_dir / f"{args.date.isoformat()}-execute.json"
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    failed = [name for name, code in summary["steps"].items() if code]
    print(f"Mode: {summary['mode']}. Failed: {', '.join(failed) or 'none'}. Summary: {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

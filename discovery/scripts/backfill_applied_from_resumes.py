#!/usr/bin/env python3
"""Backfill tracker status under the rule "generated resume = applied" (2026-12-19).

Covers two sets:
  1. roles listed in a reviewed manifest (hand-built resumes), matched by id or url,
     and added to the tracker when no row exists;
  2. every remaining row with status "generated" and a resume file on disk.

Rows in the manifest's "hold" map are never changed. Dry run unless --apply.
Live-queue jobs go through transition_application.py, so their folders are
archived and the queue indexes stay consistent. date_applied is the resume date,
not a confirmed submission date; the note on each row says so.

Manifest: {"hold": {"<id>": "<reason>"},
           "roles": [{"id"?, "company", "role_title", "url"?, "date", "resume", "lane"?, "note"?}]}
"""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
for entry in (ROOT, ROOT / "discovery" / "scripts"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import jobs  # noqa: E402
import transition_application as lifecycle  # noqa: E402

RESUME_RE = re.compile(r"resume.*\.(pdf|docx)$", re.I)
DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)")
UPDATABLE = {"queued", "promoted", "generated", "review"}


def url_hash(url: str, company: str, title: str) -> str:
    key = url.strip().lower() or f"manual://{company.strip().lower()}/{title.strip().lower()}"
    return hashlib.md5(key.encode()).hexdigest()


def newest_resume(folder: str) -> tuple[str, str] | None:
    """(resume date, path) of the newest resume in a job folder, or None."""
    if not folder or not Path(folder).is_dir():
        return None
    found = []
    for path in Path(folder).rglob("*"):
        if not path.is_file() or path.name.startswith("~$") or not RESUME_RE.search(path.name):
            continue
        match = DATE_RE.search(path.name)
        stamp = match.group(1) if match else date.fromtimestamp(path.stat().st_mtime).isoformat()
        found.append((stamp, str(path)))
    return max(found) if found else None


def build_plan(df: pd.DataFrame, manifest: dict, live_ids: set[str]) -> list[dict]:
    hold = {str(key): value for key, value in manifest.get("hold", {}).items()}
    by_id = {str(row["id"]): row for _, row in df.iterrows()}
    by_hash = {row["url_hash"]: row for _, row in df.iterrows() if row["url_hash"]}
    plan, seen = [], set()

    def existing(row, role: dict) -> None:
        job_id, status = str(row["id"]), str(row["status"]).strip().lower()
        seen.add(job_id)
        item = {"id": job_id, "company": row["company"], "role_title": row["role_title"],
                "from": status, **{k: role.get(k, "") for k in ("date", "resume", "note")}}
        if job_id in hold:
            item.update(action="hold", reason=hold[job_id])
        elif status == "applied":
            item["action"] = "already_applied"
        elif status not in UPDATABLE:
            item.update(action="hold", reason=f"status is {status or 'blank'}")
        else:
            item["action"] = "transition" if job_id in live_ids else "update"
        plan.append(item)

    for role in manifest.get("roles", []):
        date.fromisoformat(role["date"])
        if role.get("id"):
            if str(role["id"]) not in by_id:
                raise SystemExit(f"manifest id {role['id']} is not in the tracker")
            existing(by_id[str(role["id"])], role)
            continue
        digest = url_hash(role.get("url", ""), role["company"], role["role_title"])
        if digest in by_hash:
            existing(by_hash[digest], role)
        else:
            plan.append({**role, "id": "", "from": "", "action": "add", "url_hash": digest})

    for job_id, row in by_id.items():
        if job_id in seen or str(row["status"]).strip().lower() != "generated":
            continue
        resume = newest_resume(str(row["folder_path"]))
        if resume:
            existing(row, {"date": resume[0], "resume": resume[1]})
        else:
            existing(row, {})
            if plan[-1]["action"] != "hold":
                plan[-1].update(action="hold", reason="no resume file on disk")
    return plan


def note_for(item: dict) -> str:
    resume = item.get("resume", "")
    if resume:
        path = Path(resume)
        resume = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else resume
    text = ("[backfill] applied: generated resume = applied (rule 2026-12-19); "
            f"date_applied is the resume date; resume={resume}")
    return text + (f"; {item['note']}" if item.get("note") else "")


def apply_to_frame(df: pd.DataFrame, plan: list[dict], today: str) -> pd.DataFrame:
    """Apply update/add items, and add notes to rows already transitioned."""
    attrs = dict(df.attrs)
    ids = pd.to_numeric(df["id"], errors="coerce")
    next_id = int(ids.max()) + 1 if ids.notna().any() else 1
    added = []
    for item in plan:
        if item["action"] in {"transition", "update"}:
            index = df.index[df["id"].astype(str) == item["id"]]
            if len(index) != 1:
                raise RuntimeError(f"job {item['id']} does not resolve to one row")
            if item["action"] == "update":
                df.loc[index, ["status", "date_applied"]] = ["applied", item["date"]]
            note = note_for(item)
            old = str(df.loc[index[0], "notes"] or "").strip()
            if note not in old:
                df.loc[index, "notes"] = f"{old}\n{note}".strip()
        elif item["action"] == "add":
            row = dict.fromkeys(df.columns, "")
            row.update(id=str(next_id), date_found=today, company=item["company"],
                       role_title=item["role_title"], url=item.get("url", ""),
                       url_hash=item["url_hash"], source="manual", status="applied",
                       date_applied=item["date"], lane=item.get("lane", ""),
                       folder_path=str((ROOT / item["resume"]).parent),
                       classification="keep", notes=note_for(item))
            added.append(row)
            next_id += 1
    if added:
        df = pd.concat([df, pd.DataFrame(added, columns=df.columns)], ignore_index=True)
    df.attrs.update(attrs)
    return df


def live_queue_ids() -> set[str]:
    manifest = json.loads((lifecycle.QUEUE_DIR / "manifest.json").read_text(encoding="utf-8"))
    return {str(entry.get("id")) for key in ("ready_jobs", "manual_review_jobs")
            for entry in manifest[key]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="Write changes (default: dry run)")
    args = parser.parse_args(argv)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    for role in manifest.get("roles", []):
        if not (ROOT / role["resume"]).is_file():
            raise SystemExit(f"resume not found: {role['resume']}")

    plan = build_plan(jobs.load_jobs(), manifest, live_queue_ids())
    for item in plan:
        if item["action"] == "transition":  # surface lifecycle refusals before any write
            lifecycle.transition_application(
                int(item["id"]), "applied", dry_run=True, today=date.fromisoformat(item["date"]))
    for item in plan:
        print(f"{item['action']:15} {item['id'] or 'new':>5}  {item.get('date', ''):10}  "
              f"{item['company']} | {item['role_title']}"
              + (f"  [{item['reason']}]" if item.get("reason") else ""))
    counts = pd.Series([item["action"] for item in plan]).value_counts().to_dict()
    print(f"\n{'APPLYING' if args.apply else 'DRY RUN'}: {counts}")
    if not args.apply:
        return 0

    for item in plan:
        if item["action"] == "transition":
            lifecycle.transition_application(
                int(item["id"]), "applied", today=date.fromisoformat(item["date"]))
    with lifecycle._advisory_lock(lifecycle.NIGHTLY_LOCK_PATH, label="nightly pipeline", shared=True):
        with lifecycle._operator_guard(external_lock=False):
            with lifecycle._advisory_lock(lifecycle.QUEUE_LOCK_PATH, label="current apply queue"):
                with jobs.XlsxLock():
                    jobs.save_jobs(apply_to_frame(jobs.load_jobs(), plan, date.today().isoformat()))
    print("Tracker updated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

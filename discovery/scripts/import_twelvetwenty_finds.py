#!/usr/bin/env python3
"""Write postings an agent read in Akshat's open 12twenty tab into discovery/jobs.xlsx.

No browser, login or model call happens here. Akshat opens and signs in to the tab, the
agent reads it and saves what it saw as JSON, and this step dedupes, applies the shared
eligibility rules and appends rows with source=twelvetwenty_jobs_v1. Dry run unless --apply.

Finds file: {"checked_at": "2026-12-21T09:00:00-08:00", "complete": true, "finds": [
  {"company", "role_title", "url", "jd_text"?, "location"?, "role_type"?, "date_posted"?,
   "deadline"?, "anticipated_start_date"?, "work_authorization"?, "pay_text"?}]}
An empty "finds" list is a valid check. Use "complete": false if the check was cut short.

New rows get status "review" (kept or unsure) or "skipped" (rejected by a rule).
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
for entry in (ROOT, ROOT / "discovery" / "scripts"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import jobs  # noqa: E402
import transition_application as lifecycle  # noqa: E402
from discovery.auto import twelvetwenty_live as portal  # noqa: E402

REQUIRED = ("company", "role_title", "url")


def load_finds(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("finds"), list):
        raise SystemExit('Finds file must be an object with a "finds" list')
    checked = datetime.fromisoformat(str(payload.get("checked_at") or ""))
    if checked.tzinfo is None:
        raise SystemExit("checked_at needs a timezone offset")
    if not isinstance(payload.get("complete"), bool):
        raise SystemExit('"complete" must be true or false')
    return payload


def input_problem(find: object) -> str:
    if not isinstance(find, dict):
        return "not an object"
    missing = [key for key in REQUIRED if not str(find.get(key) or "").strip()]
    if missing:
        return "missing " + ", ".join(missing)
    parts = urlsplit(str(find["url"]).strip())
    host = (parts.hostname or "").casefold()
    if not host.endswith(".12twenty.com"):
        return "url is not a 12twenty link"
    posting = f"{parts.path}{parts.fragment.split('?', 1)[0]}".rstrip("/").rsplit("/", 1)[-1]
    if not posting.isdigit():
        return "url is not a single posting"
    return ""


def plan_rows(df: pd.DataFrame, finds: list) -> dict[str, list]:
    urls, pairs = portal._existing_keys(df)
    plan: dict[str, list] = {"add": [], "duplicates": [], "errors": []}
    for find in finds:
        problem = input_problem(find)
        if problem:
            plan["errors"].append({"find": find, "reason": problem})
            continue
        detail = {key: str(value or "").strip() for key, value in find.items()}
        detail["url"] = portal.canonical_url(detail["url"])
        detail["deadline_source"] = "12twenty_portal" if detail.get("deadline") else "rolling"
        pair = portal.title_company_hash(detail["company"], detail["role_title"])
        key = portal.url_hash(detail["url"])
        if key in urls or pair in pairs:
            plan["duplicates"].append({"company": detail["company"], "role_title": detail["role_title"]})
            continue
        urls.add(key)
        pairs.add(pair)
        row = portal._candidate(detail)
        if not detail.get("jd_text"):
            # The portal fields alone are not a job description.
            row.update(classification="unsure", reject_reason="Full JD not captured from 12twenty")
        row["status"] = "skipped" if row.get("classification") == "reject" else "review"
        row["notes"] = "12twenty, read from the open tab"
        plan["add"].append(row)
    return plan


def run_summary(payload: dict, plan: dict[str, list]) -> dict:
    kept = [row for row in plan["add"] if row["status"] == "review"]
    complete = payload["complete"] and not plan["errors"]
    return {
        "schema": portal.RUN_SCHEMA,
        "version": portal.RUN_VERSION,
        "mode": "agent_assisted_tab",
        "status": "completed" if complete else "partial_failed",
        "generated_at": payload["checked_at"],
        "source": portal.SOURCE_TAG,
        "counts": {
            "search_cards": len(payload["finds"]),
            "new_after_dedupe": len(plan["add"]),
            "review": len(kept),
            "rejected": len(plan["add"]) - len(kept),
            "skipped_duplicates": len(plan["duplicates"]),
            "error_count": len(plan["errors"]),
        },
        "errors": plan["errors"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("finds", type=Path)
    parser.add_argument("--apply", action="store_true", help="Write to jobs.xlsx (default: dry run)")
    args = parser.parse_args(argv)
    payload = load_finds(args.finds)

    if args.apply:
        with lifecycle._advisory_lock(lifecycle.NIGHTLY_LOCK_PATH, label="nightly pipeline", shared=True):
            with lifecycle._operator_guard(external_lock=False):
                with lifecycle._advisory_lock(lifecycle.QUEUE_LOCK_PATH, label="current apply queue"):
                    with jobs.XlsxLock():
                        df = jobs.load_jobs()
                        plan = plan_rows(df, payload["finds"])
                        if plan["add"]:
                            rows = portal._assign_ids(df, plan["add"])
                            merged = pd.concat(
                                [df, pd.DataFrame(rows).reindex(columns=jobs.COLUMNS).fillna("")],
                                ignore_index=True,
                            )
                            merged.attrs.update(df.attrs)
                            jobs.save_jobs(merged)
    else:
        plan = plan_rows(jobs.load_jobs(), payload["finds"])

    summary = run_summary(payload, plan)
    for row in plan["add"]:
        print(f"  {row['status']:<8} {row['company']}: {row['role_title']}  {row.get('reject_reason') or ''}")
    for item in plan["errors"]:
        print(f"  ERROR    {item['reason']}: {item['find']}")
    print("12twenty: " + ", ".join(f"{key}={value}" for key, value in summary["counts"].items()))
    if args.apply:
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        print(f"Artifact: {portal._write_artifact(portal.LOGS_DIR / f'twelvetwenty_import_{stamp}.json', summary)}")
    else:
        print("Dry run. Add --apply to write.")
    return 1 if plan["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

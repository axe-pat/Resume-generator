#!/usr/bin/env python3
"""Flag tracker postings to hold for a referral, and alert on watched seats. Read-only.

Choices live in a private file outside this public repo: ../job_search/hold_list.json

{"hold": [{"companies": ["Example Co"], "pick_over_most_offers": true,
           "referral_likely_within_4_weeks": true, "role_family": ["product manager"],
           "role_family_recurs": true, "referral_asked_on": "2026-12-21"}],
 "alerts": [{"label": "Example seat", "companies": ["Example"], "terms": ["deal tech"], "note": "..."}]}

Hold only when all three tests are true. Asking for the referral starts a 5-day clock, after
which the posting flips to "apply now"; so does a posting whose deadline is that close.
Alerts also cover skipped and rejected postings, since a filter may have hidden the seat.
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import re
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import jobs  # noqa: E402

HOLD_LIST = ROOT.parent / "job_search" / "hold_list.json"
TESTS = ("pick_over_most_offers", "referral_likely_within_4_weeks", "role_family_recurs")
OPEN_STATUSES = {"queued", "review", "new", "promoted", "generated", "unsure"}
DONE_STATUSES = {"applied", "closed"}
REFERRAL_WAIT_DAYS = 5
ALERT_LOOKBACK_DAYS = 30


def _norm(value: object) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _company(value: object) -> str:
    return re.sub(r"( (inc|llc|llp|ltd|corp|corporation|co))+$", "", _norm(value))


def _day(value: object) -> date | None:
    parsed = pd.to_datetime(str(value or "").strip() or None, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


def load_config(path: Path = HOLD_LIST) -> dict:
    config = json.loads(path.read_text(encoding="utf-8"))
    for entry in config["hold"]:
        bad = [key for key in TESTS if not isinstance(entry.get(key), bool)]
        if bad or not entry.get("companies") or not entry.get("role_family"):
            raise ValueError(f"hold entry needs companies, role_family and true/false for {', '.join(TESTS)}: {entry}")
        if entry.get("referral_asked_on"):
            date.fromisoformat(entry["referral_asked_on"])
    for entry in config["alerts"]:
        if not (entry.get("label") and entry.get("companies") and entry.get("terms")):
            raise ValueError(f"alert entry needs label, companies and terms: {entry}")
    return config


def hold_flag(row: dict, config: dict, today: date) -> dict | None:
    """Verdict for an open posting at a listed company and role family, else None."""
    if str(row.get("status") or "").strip().casefold() not in OPEN_STATUSES:
        return None
    for entry in config["hold"]:
        if _company(row.get("company")) not in {_company(name) for name in entry["companies"]}:
            continue
        if not any(_norm(term) in _norm(row.get("role_title")) for term in entry["role_family"]):
            continue
        failed = [key for key in TESTS if not entry[key]]
        if failed:
            return {"verdict": "apply now", "reason": "fails " + ", ".join(failed)}
        deadline = _day(row.get("deadline"))
        if deadline and deadline <= today + timedelta(days=REFERRAL_WAIT_DAYS):
            return {"verdict": "apply now", "reason": f"deadline {deadline}"}
        if not entry.get("referral_asked_on"):
            return {"verdict": "hold", "reason": "ask for the referral now, then apply 3-5 days later"}
        apply_by = date.fromisoformat(entry["referral_asked_on"]) + timedelta(days=REFERRAL_WAIT_DAYS)
        if today >= apply_by:
            return {"verdict": "apply now", "reason": f"referral wait ended {apply_by}"}
        return {"verdict": "hold", "reason": f"referral asked, apply by {apply_by}"}
    return None


def alert_flag(row: dict, config: dict, today: date) -> dict | None:
    if str(row.get("status") or "").strip().casefold() in DONE_STATUSES:
        return None
    found = _day(row.get("date_found"))
    if found and found < today - timedelta(days=ALERT_LOOKBACK_DAYS):
        return None
    company = _norm(row.get("company")) + " "
    for entry in config["alerts"]:
        if not any(company.startswith(_norm(name) + " ") for name in entry["companies"]):
            continue
        for field, where in (("role_title", "title"), ("jd_text", "description")):
            if any(_norm(term) in _norm(row.get(field)) for term in entry["terms"]):
                return {"label": entry["label"], "matched_in": where, "note": entry.get("note", "")}
    return None


def load_rows() -> list[dict]:
    """Open and filtered tracker rows, plus roles rejected before they reached the Jobs sheet."""
    rows = jobs.load_jobs().to_dict("records")
    cache = pd.read_excel(jobs.JOBS_XLSX, sheet_name="ReviewCache", dtype=str).fillna("")
    seen = {row["url"] for row in rows if row["url"]}
    for item in cache.to_dict("records"):
        if item["url"] not in seen:
            rows.append({**item, "id": "", "status": f"review cache: {item['decision']}",
                         "date_found": item["date_reviewed"]})
    return rows


def flag_rows(rows: list[dict], config: dict, today: date) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {"holds": [], "alerts": []}
    for row in rows:
        base = {key: str(row.get(key) or "") for key in ("id", "company", "role_title", "url", "status", "date_found")}
        if hold := hold_flag(row, config, today):
            result["holds"].append({**base, **hold})
        if alert := alert_flag(row, config, today):
            result["alerts"].append({**base, **alert})
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=HOLD_LIST)
    args = parser.parse_args(argv)
    config = load_config(args.config)
    rows = load_rows()
    flags = flag_rows(rows, config, date.today())
    print(f"Checked {len(rows)} postings; {len(config['hold'])} hold entries, {len(config['alerts'])} alerts configured")
    for item in flags["alerts"]:
        print(f"ALERT  {item['label']}: {item['company']}, {item['role_title']} ({item['status']}) {item['url']}")
    for item in flags["holds"]:
        print(f"{item['verdict'].upper():<9} {item['company']}, {item['role_title']}: {item['reason']}")
    if not any(flags.values()):
        print("Nothing flagged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

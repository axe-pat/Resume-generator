#!/usr/bin/env python3
"""One daily report from saved state: apply list, companies to approve, outreach batch,
replies needing Akshat, source health and days left to the visa deadlines.

Read-only apart from the report file. It collects nothing and sends nothing. A source that
cannot be read shows as FAILED, and old data shows as STALE with its date, so a missing run
can never look like an empty market. Output: ../job_search/daily_reports/YYYY-MM-DD.md
(outside this public repo, because it names people and companies).
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import sys
from typing import Callable
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
for entry in (ROOT, ROOT / "discovery" / "scripts"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import flag_hold_postings as hold_flags  # noqa: E402
from discovery.scripts.run_bounded_discovery import source_metric  # noqa: E402

OUTREACH = ROOT.parent / "Outreach"
REPORT_DIR = ROOT.parent / "job_search" / "daily_reports"
BATCH_DIR = ROOT.parent / "job_search" / "outreach_batches"
TICK = re.compile(r"^- \[[xX]\] (job|invite|followup) (\S+)", re.MULTILINE)
PACIFIC = ZoneInfo("America/Los_Angeles")
DEADLINES = (("Spring CPT request (self-deadline)", date(2027, 1, 22)),
             ("OPT I-20 request to OIS", date(2027, 2, 13)))
FRESH_DAYS = 2
LIST_LIMIT = 15
STAGES = {"linkedin": "LinkedIn", "handshake": "Handshake", "handshake-campus": "Handshake campus",
          "jobspy": "JobSpy", "startup": "Startups"}
STARTUP_FEEDS = {"yc_los_angeles": "YC LA", "builtin_la_job_lists": "Built In LA",
                 "a16z_job_board": "a16z board", "yc_sf_bay_hiring": "YC SF", "builtin_sf_job_lists": "Built In SF"}


@dataclass
class Source:
    name: str
    status: str  # ok, gaps, stale, not run, FAILED
    count: int | None = None
    as_of: date | None = None
    note: str = ""
    items: list = field(default_factory=list)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def local_day(value: str) -> date:
    stamp = datetime.fromisoformat(value)
    return (stamp.astimezone(PACIFIC) if stamp.tzinfo else stamp).date()


def file_day(path: Path) -> date:
    return datetime.fromtimestamp(path.stat().st_mtime, PACIFIC).date()


def guarded(name: str, load: Callable[[], Source], today: date, fresh_days: int = FRESH_DAYS) -> Source:
    """Turn any read error into a visible failure, and old data into a visible stale flag."""
    try:
        source = load()
    except Exception as exc:  # the report must still render and say which source broke
        return Source(name, "FAILED", note=f"{type(exc).__name__}: {str(exc)[:160]}")
    if source.status in {"ok", "gaps"} and (source.as_of is None or (today - source.as_of).days > fresh_days):
        source.note = "; ".join(filter(None, [source.note, "had gaps" if source.status == "gaps" else ""]))
        source.status = "stale"
    return source


def newest(folder: Path, pattern: str) -> Path:
    paths = list(folder.glob(pattern))
    if not paths:
        raise FileNotFoundError(f"no {pattern} in {folder.name}")
    return max(paths, key=lambda path: path.name)


def apply_queue(root: Path) -> Source:
    manifest = read_json(root / "apps" / "Apply queues" / "current_apply_queue" / "manifest.json")
    jobs_ready = manifest["ready_jobs"]
    return Source("Apply queue", "ok", len(jobs_ready), local_day(manifest["created_at"]), "last queue refresh", jobs_ready)


def discovery_stage(root: Path, stage: str) -> Source:
    name = STAGES[stage]
    metrics = newest(root / "discovery" / "source_validation", "*-source-run-metrics.json")
    run_id = read_json(metrics)["run_id"]
    run_dir = root / "discovery" / "auto" / "checkpoints" / run_id
    state = read_json(run_dir / "state.json")
    as_of = local_day(state.get("completed_at") or datetime.fromtimestamp(metrics.stat().st_mtime).isoformat())
    row = state["stages"].get(stage)
    if row is None:
        return Source(name, "not run", as_of=as_of, note=f"not part of run {run_id}")
    metric = source_metric(stage, row, run_dir)
    note = ""
    if stage == "linkedin":
        stream = read_json(run_dir / "linkedin" / "stream-state.json")
        count = int(stream["jds_saved"])
        missing = int(stream.get("admitted") or 0) - count
        note = f"{missing} descriptions missing" if missing > 0 else ""
    elif stage == "jobspy":
        manifest = read_json(run_dir / "jobspy-checkpoints" / "manifest.json")
        count = int(manifest["raw_result_count"])
        unfinished = sum(query["status"] != "completed" for query in manifest["queries"])
        note = f"{unfinished} of {len(manifest['queries'])} queries timed out or failed" if unfinished else ""
    elif stage == "startup":
        match = re.search(r"Run artifact: (.+\.json)", (run_dir / "startup.log").read_text(encoding="utf-8"))
        if not match:
            raise ValueError("startup log names no run artifact")
        counts = read_json(Path(match.group(1).strip()))["counts"]
        count = int(counts["discovered"])
        note = ", ".join(f"{label} {counts['discovered_by_source'].get(key, 'not run')}" for key, label in STARTUP_FEEDS.items())
    else:
        counts = read_json(run_dir / f"{stage}.json")["counts"]
        count = int(counts["input_rows"])
        note = f"{counts['error_count']} errors" if counts.get("error_count") else ""
    if metric["status"] == "failed":
        return Source(name, "FAILED", count, as_of, "; ".join(filter(None, [f"exit code {metric['returncode']}", note])))
    return Source(name, "gaps" if metric.get("gaps") or "errors" in note else "ok", count, as_of, note)


def twelvetwenty(root: Path) -> Source:
    logs = root / "discovery" / "auto" / "logs"
    paths = list(logs.glob("twelvetwenty_import_*.json"))
    if not paths:
        raise FileNotFoundError("no 12twenty check recorded")
    run = max((read_json(path) for path in paths), key=lambda item: datetime.fromisoformat(item["generated_at"]))
    errors = int(run["counts"]["error_count"])
    status = {"completed": "ok", "partial_failed": "gaps"}.get(run["status"], "FAILED")
    return Source("12twenty", status, int(run["counts"]["search_cards"]), local_day(run["generated_at"]),
                  f"{errors} errors" if errors else "")


def companies(outreach: Path) -> Source:
    folder = outreach / "workspace" / "company_discovery"
    pending = [row for row in read_csv(folder / "company_discovery_review.csv") if row["review_state"] == "pending"]
    ready = sorted((row for row in pending if row["recommendation"] == "promote"),
                   key=lambda row: -int(row["rubric_total"]))
    as_of = local_day(read_json(folder / "company_discovery_summary.json")["generated_at"])
    return Source("Company discovery", "ok", len(ready), as_of, f"{len(pending) - len(ready)} more need research", ready)


def followup_batch(batch_dir: Path) -> Source:
    """Tonight's drafted follow-ups and replies from the same batch. Nothing in it is sent yet."""
    batch = read_json(newest(batch_dir, "*.json"))
    rows, status = batch.get("followups") or [], batch.get("followup_status", "not_run")
    as_of = date.fromisoformat(batch["date"])
    if status in {"failed", "not_run"}:
        return Source("Follow-up drafts", "FAILED", None, as_of,
                      next((e for e in batch.get("errors") or [] if e.startswith("Follow-up")), f"follow-ups {status}"))
    manual = sum(bool(row.get("manual")) for row in rows)
    return Source("Follow-up drafts", "ok", len(rows), as_of, f"{manual} need sending by hand (no exact thread)" if manual else "", rows)


def invite_batch(batch_dir: Path) -> Source:
    """Tonight's drafted invites (Outreach build-invite-batch). Nothing in it is sent yet."""
    batch = read_json(newest(batch_dir, "*.json"))
    invites, errors = batch["invites"], batch.get("errors") or []
    as_of = date.fromisoformat(batch["date"])
    if batch["phase_status"] == "failed":
        return Source("Invite batch", "FAILED", len(invites), as_of, "; ".join(errors) or "drafting failed")
    return Source("Invite batch", "gaps" if errors else "ok", len(invites), as_of,
                  "; ".join(errors[:3]) + (f" (+{len(errors) - 3} more)" if len(errors) > 3 else ""), invites)


def ticked(path: Path) -> dict[str, set[str]]:
    """IDs Akshat ticked in a report: {"job": {...}, "invite": {...}}."""
    found: dict[str, set[str]] = {"job": set(), "invite": set(), "followup": set()}
    if path.exists():
        for kind, item in TICK.findall(path.read_text(encoding="utf-8")):
            found[kind].add(item)
    return found


def replies(outreach: Path) -> Source:
    path = outreach / "workspace" / "linkedin_inbox_actions.csv"
    rows = [row for row in read_csv(path) if row["status"] == "open"]
    rows.sort(key=lambda row: row["last_seen_at"], reverse=True)
    rows.sort(key=lambda row: {"high": 0, "medium": 1}.get(row["priority"], 2))
    return Source("LinkedIn replies", "ok", len(rows), file_day(path), "open items in the inbox ledger", rows)


def flags(_: Path, today: date) -> Source:
    config = hold_flags.load_config(hold_flags.HOLD_LIST)
    rows = hold_flags.load_rows()
    found = hold_flags.flag_rows(rows, config, today)
    to_check = [row for row in rows if row.get("source") == "twelvetwenty_jobs_v1" and row["status"] == "review"
                and str(row.get("date_found") or "") >= (today - timedelta(days=14)).isoformat()]
    return Source("Tracker flags", "ok", len(rows), today, f"{len(config['hold'])} companies on the hold list",
                  [found, to_check])


def collect(root: Path, outreach: Path, today: date, batch_dir: Path | None = None) -> dict[str, Source]:
    batch_dir = batch_dir or BATCH_DIR
    sources = {stage: guarded(name, lambda stage=stage: discovery_stage(root, stage), today)
               for stage, name in STAGES.items()}
    # The plan checks 12twenty twice a week until Jan 22, then every 5 days.
    sources["twelvetwenty"] = guarded("12twenty", lambda: twelvetwenty(root), today, 4 if today <= DEADLINES[0][1] else 5)
    sources["queue"] = guarded("Apply queue", lambda: apply_queue(root), today)
    sources["flags"] = guarded("Tracker flags", lambda: flags(root, today), today)
    sources["companies"] = guarded("Company discovery", lambda: companies(outreach), today)
    sources["outreach"] = guarded("Invite batch", lambda: invite_batch(batch_dir), today, 0)
    sources["followups"] = guarded("Follow-up drafts", lambda: followup_batch(batch_dir), today, 0)
    sources["replies"] = guarded("LinkedIn replies", lambda: replies(outreach), today)
    return sources


def clean(value: object, limit: int = 110) -> str:
    text = " ".join(str(value or "").split()).replace("|", "/").replace("[", "(").replace("]", ")")
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def link(label: str, url: object) -> str:
    return f"[{clean(label)}](<{url}>)" if str(url or "").startswith("http") else clean(label)


def section(title: str, source: Source, lines: list[str]) -> list[str]:
    out = ["", f"## {title} ({'unknown' if source.count is None else source.count})", ""]
    if source.status == "FAILED":
        return out + [f"**FAILED**, so this list is unknown, not empty. {clean(source.note, 200)}"]
    if source.status == "stale":
        out += [f"**STALE**: from {source.as_of}. Refresh before acting.", ""]
    out += lines[:LIST_LIMIT] or ["None."]
    if len(lines) > LIST_LIMIT:
        out.append(f"- ...and {len(lines) - LIST_LIMIT} more")
    return out


def render(sources: dict[str, Source], now: datetime, ticks: dict[str, set[str]] | None = None) -> str:
    today = now.date()
    ticks = ticks or {"job": set(), "invite": set(), "followup": set()}

    def box(kind: str, item: object) -> str:
        return f"- [{'x' if str(item) in ticks.get(kind, set()) else ' '}] {kind} {item} |"

    out = [f"# Daily report, {today:%A} {today:%B} {today.day}, {today.year}", "",
           f"Built {now:%H:%M} PT from saved state. Nothing was collected or sent.",
           "To approve, tick boxes ([x]) under Apply list, Invite batch and Follow-ups, save, then run the execute step "
           "(discovery/scripts/run_recruiting_execute.py). Rebuilding this report keeps your ticks.", ""]
    for label, day in DEADLINES:
        left = (day - today).days
        out.append(f"- **{label}, {day:%b} {day.day}:** " + (f"{left} days left" if left > 0 else "today" if left == 0 else f"passed {-left} days ago"))
    failed = [source.name for source in sources.values() if source.status == "FAILED"]
    stale = [source.name for source in sources.values() if source.status == "stale"]
    if failed:
        out.append(f"- **Failed:** {', '.join(failed)}")
    if stale:
        out.append(f"- **Stale:** {', '.join(stale)}")

    tracker = sources["flags"]
    found, to_check = tracker.items or ({"holds": [], "alerts": []}, [])
    out += ["", "## Alerts", ""]
    if tracker.status == "FAILED":
        out.append(f"**FAILED**: alerts and holds were not checked. {clean(tracker.note, 200)}")
    else:
        out += [f"- **{clean(item['label'])}**: {link(item['company'] + ', ' + item['role_title'], item['url'])} "
                f"({clean(item['status'])}, matched in {item['matched_in']}). {clean(item['note'])}"
                for item in found["alerts"]] or ["None."]

    verdicts = {item["id"]: item for item in found["holds"]}
    lines = []
    for job in sources["queue"].items:
        flag = verdicts.get(str(job["id"]))
        mark = "**HOLD** " if flag and flag["verdict"] == "hold" else ""
        extra = [f"score {job['fit_score'] or 'none'}"] + ([f"deadline {job['deadline']}"] if job.get("deadline") else [])
        lines.append(f"{box('job', job['id'])} {mark}{link(job['company'] + ', ' + job['role_title'], job['url'])}, {', '.join(extra)}"
                     + (f". {flag['reason']}" if flag else ""))
    out += section("Apply list", sources["queue"], lines)
    queued = {str(job["id"]) for job in sources["queue"].items}
    other = [item for item in found["holds"] if item["verdict"] == "hold" and item["id"] not in queued]
    if other:
        out += ["", "Also on hold:", *[f"- {link(item['company'] + ', ' + item['role_title'], item['url'])}. {item['reason']}" for item in other[:LIST_LIMIT]]]
    if to_check:
        out += ["", f"From 12twenty, not scored yet ({len(to_check)}):",
                *[f"- {link(row['company'] + ', ' + row['role_title'], row['url'])}" for row in to_check[:LIST_LIMIT]]]

    out += section("Companies to approve", sources["companies"], [
        f"- {link(row['company_name'], row['website'] or row['linkedin_company_url'])}, {row['rubric_total']}/15. {clean(row['description'])}"
        for row in sources["companies"].items])
    out += section("Invite batch", sources["outreach"], [
        f"{box('invite', row['id'])} {link(row['company'] + ': ' + row['name'], row['linkedin_url'])}"
        f"{', ' + clean(row['title'], 60) if row.get('title') else ''}\n  > {clean(row['note'], 400)}"
        for row in sources["outreach"].items])
    out += section("Follow-ups and replies to send", sources["followups"], [
        (f"- by hand | {link(row['company'] + ': ' + row['name'], row['linkedin_url'])} (no exact thread)"
         if row.get("manual") else
         f"{box('followup', row['id'])} {link(row['company'] + ': ' + row['name'], row['thread_url'])}")
        + (f"\n  Last: {clean(row['last_sender'], 40)}: {clean(row['last_message'], 200)}" if row.get("last_message") else "")
        + f"\n  > {clean(row['message'], 600)}"
        for row in sources["followups"].items])
    out += section("Replies needing you", sources["replies"], [
        f"- {'**High** ' if row['priority'] == 'high' else ''}{link(row['person'] + ', ' + row['company'], row['thread_url'] or row['linkedin_url'])} "
        f"({row['last_seen_at'][:10]}): {clean(row['message'])}" for row in sources["replies"].items])

    out += ["", "## Sources", "", "| Source | Status | Count | As of | Note |", "|---|---|---|---|---|"]
    out += [f"| {source.name} | {source.status} | {'unknown' if source.count is None else source.count} | "
            f"{source.as_of or 'unknown'} | {clean(source.note, 200)} |" for source in sources.values()]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", type=Path, default=REPORT_DIR)
    args = parser.parse_args(argv)
    now = datetime.now(PACIFIC)
    sources = collect(ROOT, OUTREACH, now.date())
    args.out_dir.mkdir(parents=True, exist_ok=True)
    path = args.out_dir / f"{now.date()}.md"
    path.write_text(render(sources, now, ticked(path)), encoding="utf-8")
    print(f"Report: {path}")
    for source in sources.values():
        print(f"  {source.status:<8} {source.name}: {'unknown' if source.count is None else source.count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from datetime import date, datetime
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "discovery" / "scripts"))

import build_daily_report as report  # noqa: E402

TODAY = date(2026, 12, 20)
NOW = datetime(2026, 12, 20, 7, 30, tzinfo=report.PACIFIC)


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload))


@pytest.fixture
def world(tmp_path, monkeypatch):
    root, outreach = tmp_path / "resume", tmp_path / "outreach"
    run = root / "discovery/auto/checkpoints/20261220-run"
    _write(root / "discovery/source_validation/20261220-run-source-run-metrics.json", {"run_id": "20261220-run"})
    done = {"returncode": 0}
    _write(run / "state.json", {"completed_at": "2026-12-20T02:00:00", "stages": {
        "linkedin": {"returncode": 2}, "handshake": done, "jobspy": done, "startup": {"returncode": 1}}})
    _write(run / "linkedin/stream-state.json", {"status": "finished_with_gaps", "jds_saved": 46, "admitted": 57})
    _write(run / "handshake.json", {"counts": {"input_rows": 0, "error_count": 0}})
    _write(run / "jobspy-checkpoints/manifest.json", {"raw_result_count": 30, "queries": [{"status": "completed"}, {"status": "timed_out"}]})
    _write(run / "startup.log", "crashed")
    _write(root / "discovery/auto/logs/twelvetwenty_import_a.json", {
        "generated_at": "2026-12-17T09:00:00-08:00", "status": "completed", "counts": {"search_cards": 5, "error_count": 0}})
    job = {"id": "7", "company": "Dream Co", "role_title": "APM", "url": "https://x.test/7", "fit_score": "8"}
    _write(root / "apps/Apply queues/current_apply_queue/manifest.json", {"created_at": "2026-12-20T03:00:00", "ready_jobs": [job]})
    header = "company_name,website,linkedin_company_url,description,rubric_total,recommendation,review_state\n"
    _write(outreach / "workspace/company_discovery/company_discovery_review.csv",
           header + "Acme,https://acme.test,,AI | tools,12,promote,pending\nOld,,,x,12,promote,approved\nMeh,,,x,5,research,pending\n")
    _write(outreach / "workspace/company_discovery/company_discovery_summary.json", {"generated_at": "2026-07-27T16:14:21+00:00"})
    batches = tmp_path / "outreach_batches"
    _write(batches / "2026-12-20.json", {"date": "2026-12-20", "phase_status": "prepared", "errors": ["Beta: discovery_failed"],
                                         "invites": [{"id": "I01", "company": "Acme", "name": "Pat Lee", "title": "PM",
                                                      "linkedin_url": "https://www.linkedin.com/in/pat/", "note": "Hi Pat"}],
                                         "followup_status": "drafted", "followups": [
                                             {"id": "F01", "company": "Acme", "name": "Maya", "thread_url": "https://www.linkedin.com/messaging/thread/2-a/",
                                              "linkedin_url": "", "last_sender": "Maya", "last_message": "Sure, happy to chat", "message": "Great, Tuesday?", "manual": False},
                                             {"id": "F02", "company": "Beta", "name": "Sam", "thread_url": "", "linkedin_url": "https://www.linkedin.com/in/sam/",
                                              "last_sender": "", "last_message": "", "message": "Hi Sam", "manual": True}]})
    monkeypatch.setattr(report, "BATCH_DIR", batches)
    monkeypatch.setattr(report, "flags", lambda root, today: report.Source("Tracker flags", "ok", 10, today, "", [
        {"holds": [{**job, "verdict": "hold", "reason": "ask"}], "alerts": []}, []]))
    return root, outreach


def test_each_source_reports_count_and_failures(world):
    sources = report.collect(*world, TODAY)
    seen = {key: (source.status, source.count) for key, source in sources.items()}
    assert seen["linkedin"] == ("gaps", 46)
    assert seen["handshake"] == ("ok", 0)
    assert seen["handshake-campus"] == ("not run", None)
    assert seen["jobspy"] == ("gaps", 30)
    assert seen["startup"] == ("FAILED", None)
    assert seen["twelvetwenty"] == ("ok", 5)
    assert seen["companies"] == ("stale", 1)
    assert seen["replies"] == ("FAILED", None)


def test_render_shows_countdown_holds_and_never_hides_a_failure(world):
    text = report.render(report.collect(*world, TODAY), NOW)
    assert "Jan 22:** 33 days left" in text and "Feb 13:** 55 days left" in text
    assert "**HOLD** [Dream Co, APM]" in text
    assert "## Replies needing you (unknown)" in text and "unknown, not empty" in text
    assert "**Failed:** Startups, LinkedIn replies" in text
    assert "**STALE**: from 2026-07-27" in text
    assert "AI / tools" in text and "Old" not in text


@pytest.mark.parametrize("day,expected", [(date(2027, 1, 22), "Jan 22:** today"), (date(2027, 1, 25), "Jan 22:** passed 3 days ago")])
def test_countdown_after_the_deadline(world, day, expected):
    now = NOW.replace(year=day.year, month=day.month, day=day.day)
    assert expected in report.render(report.collect(*world, day), now)


def test_stale_twelvetwenty_after_four_days(world):
    assert report.collect(*world, date(2026, 12, 22))["twelvetwenty"].status == "stale"


def test_invite_batch_counts_and_goes_stale_next_day(world):
    assert report.collect(*world, TODAY)["outreach"].status == "gaps"
    assert report.collect(*world, TODAY)["outreach"].count == 1
    assert report.collect(*world, date(2026, 12, 21))["outreach"].status == "stale"


def test_missing_invite_batch_is_a_failure(world, tmp_path, monkeypatch):
    monkeypatch.setattr(report, "BATCH_DIR", tmp_path / "none")
    assert report.collect(*world, TODAY)["outreach"].status == "FAILED"


def test_tick_boxes_render_and_survive_a_rebuild(world, tmp_path):
    sources = report.collect(*world, TODAY)
    text = report.render(sources, NOW)
    assert "- [ ] job 7 | **HOLD** [Dream Co, APM]" in text
    assert "- [ ] invite I01 | [Acme: Pat Lee]" in text and "  > Hi Pat" in text
    path = tmp_path / "report.md"
    path.write_text(text.replace("- [ ] invite I01", "- [x] invite I01").replace("- [ ] job 7", "- [X] job 7"))
    assert report.ticked(path) == {"job": {"7"}, "invite": {"I01"}, "followup": set()}
    rebuilt = report.render(sources, NOW, report.ticked(path))
    assert "- [x] invite I01" in rebuilt and "- [x] job 7" in rebuilt


def test_followups_render_with_boxes_and_manual_rows(world, tmp_path):
    sources = report.collect(*world, TODAY)
    assert (sources["followups"].status, sources["followups"].count) == ("ok", 2)
    text = report.render(sources, NOW)
    assert "## Follow-ups and replies to send (2)" in text
    assert "- [ ] followup F01 | [Acme: Maya]" in text and "Last: Maya: Sure, happy to chat" in text and "> Great, Tuesday?" in text
    assert "- by hand | [Beta: Sam]" in text and "followup F02" not in text
    path = tmp_path / "r.md"
    path.write_text(text.replace("- [ ] followup F01", "- [x] followup F01"))
    assert report.ticked(path)["followup"] == {"F01"}


def test_failed_followup_drafting_shows_as_failed(world, tmp_path, monkeypatch):
    batches = tmp_path / "fb"
    _write(batches / "2026-12-20.json", {"date": "2026-12-20", "phase_status": "prepared", "invites": [], "errors": ["Follow-up drafts were not written: boom"],
                                         "followup_status": "failed", "followups": []})
    monkeypatch.setattr(report, "BATCH_DIR", batches)
    source = report.collect(*world, TODAY)["followups"]
    assert source.status == "FAILED" and "boom" in source.note

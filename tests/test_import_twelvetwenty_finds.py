from contextlib import nullcontext
import json
from pathlib import Path
import sys

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "discovery" / "scripts"))

import import_twelvetwenty_finds as importer  # noqa: E402

BASE = "https://marshall-usc.12twenty.com/jobPostings#/jobPostings/"
JD = "Full-time MBA program for 2027 graduates. Work with engineering on the product roadmap. Start July 2027. " * 5


def _tracker():
    row = {"id": "41", "company": "Old Co", "role_title": "APM", "url": BASE + "1", "status": "applied"}
    df = pd.DataFrame([row]).reindex(columns=importer.jobs.COLUMNS).fillna("")
    df.attrs["tracker_revision"] = "rev"
    return df


def _find(number, company="New Co", title="Associate Product Manager, MBA 2027", **extra):
    return {"company": company, "role_title": title, "url": f"{BASE}{number}?p=true", "jd_text": JD, **extra}


def test_plan_dedupes_and_keeps_rule_rejects_out_of_review():
    plan = importer.plan_rows(_tracker(), [
        _find(1), _find(2), _find(2, title="Other title"), _find(3, company="Old Co", title="APM"),
        _find(4, company="Sr Co", title="Senior Director, Product", jd_text="Requires 15+ years of experience."),
        _find(5, company="Bare Co", jd_text=""),
    ])
    assert len(plan["duplicates"]) == 3 and not plan["errors"]
    by_company = {row["company"]: row for row in plan["add"]}
    assert by_company["New Co"]["source"] == "twelvetwenty_jobs_v1"
    assert by_company["New Co"]["url"] == BASE + "2"
    assert by_company["New Co"]["status"] == "review"
    assert by_company["Sr Co"]["status"] == "skipped" and by_company["Sr Co"]["reject_reason"]
    assert by_company["Bare Co"]["classification"] == "unsure"


@pytest.mark.parametrize("find", [
    "text", {"company": "A", "role_title": "B"}, _find("") , {**_find(1), "url": "https://example.com/jobs/1"},
    {**_find(1), "url": "https://evil12twenty.com/jobPostings#/jobPostings/1"},
])
def test_bad_input_is_reported_not_written(find):
    plan = importer.plan_rows(_tracker(), [find])
    assert len(plan["errors"]) == 1 and not plan["add"]


def _run(monkeypatch, tmp_path, payload, *flags):
    saved = []
    monkeypatch.setattr(importer.jobs, "load_jobs", _tracker)
    monkeypatch.setattr(importer.jobs, "save_jobs", saved.append)
    monkeypatch.setattr(importer.jobs, "XlsxLock", nullcontext)
    monkeypatch.setattr(importer.lifecycle, "_advisory_lock", lambda *a, **k: nullcontext())
    monkeypatch.setattr(importer.lifecycle, "_operator_guard", lambda **k: nullcontext())
    monkeypatch.setattr(importer.portal, "LOGS_DIR", tmp_path / "logs")
    path = tmp_path / "finds.json"
    path.write_text(json.dumps(payload))
    code = importer.main([str(path), *flags])
    artifacts = [json.loads(p.read_text()) for p in (tmp_path / "logs").glob("*.json")]
    return code, saved, artifacts


PAYLOAD = {"checked_at": "2026-12-21T09:00:00-08:00", "complete": True, "finds": [_find(2)]}


def test_dry_run_writes_nothing(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, PAYLOAD) == (0, [], [])


def test_apply_appends_with_next_id_and_revision(monkeypatch, tmp_path):
    code, saved, artifacts = _run(monkeypatch, tmp_path, PAYLOAD, "--apply")
    assert code == 0 and list(saved[0]["id"]) == ["41", "42"]
    assert saved[0].attrs["tracker_revision"] == "rev"
    assert artifacts[0]["status"] == "completed" and artifacts[0]["counts"]["review"] == 1


def test_empty_and_cut_short_checks_are_recorded(monkeypatch, tmp_path):
    payload = {**PAYLOAD, "finds": [], "complete": False}
    code, saved, artifacts = _run(monkeypatch, tmp_path, payload, "--apply")
    assert code == 0 and saved == []
    assert artifacts[0]["status"] == "partial_failed" and artifacts[0]["counts"]["search_cards"] == 0

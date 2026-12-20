from datetime import date
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "discovery" / "scripts"))

import flag_hold_postings as flags  # noqa: E402

TODAY = date(2026, 12, 20)


def _entry(**extra):
    return {"companies": ["Dream Co"], "role_family": ["product manager"], "pick_over_most_offers": True,
            "referral_likely_within_4_weeks": True, "role_family_recurs": True, **extra}


def _config(**extra):
    return {"hold": [_entry(**extra)],
            "alerts": [{"label": "Watched seat", "companies": ["Firm", "Big Firm"], "terms": ["deal tech", "deals tech"]}]}


def _row(**extra):
    return {"company": "Dream Co, Inc.", "role_title": "Associate Product Manager", "status": "queued",
            "date_found": "2026-12-18", **extra}


def test_hold_needs_all_three_tests():
    assert flags.hold_flag(_row(), _config(), TODAY)["verdict"] == "hold"
    for test in flags.TESTS:
        assert flags.hold_flag(_row(), _config(**{test: False}), TODAY)["verdict"] == "apply now"


def test_hold_ends_after_referral_wait_or_near_deadline():
    assert flags.hold_flag(_row(), _config(referral_asked_on="2026-12-16"), TODAY)["verdict"] == "hold"
    assert flags.hold_flag(_row(), _config(referral_asked_on="2026-12-15"), TODAY)["verdict"] == "apply now"
    assert flags.hold_flag(_row(deadline="12/24/2026"), _config(), TODAY)["verdict"] == "apply now"


@pytest.mark.parametrize("row", [
    _row(company="Dream Co Bank"), _row(role_title="Accountant"), _row(status="applied"), _row(status="skipped"),
])
def test_unlisted_or_finished_postings_are_not_held(row):
    assert flags.hold_flag(row, _config(), TODAY) is None


@pytest.mark.parametrize("row,expected", [
    (_row(company="Firm-Advisory", role_title="Senior Associate, Deal Technology", status="skipped"), "title"),
    (_row(company="Big Firm U.S. LLP", role_title="Senior Associate", jd_text="Join Deals Tech", date_found=""), "description"),
    (_row(company="Firmware Labs", role_title="Deal Tech Associate"), None),
    (_row(company="Firm", role_title="Deal Tech Associate", status="applied"), None),
    (_row(company="Firm", role_title="Deal Tech Associate", date_found="2026-10-01"), None),
    (_row(company="Firm", role_title="Audit Associate"), None),
])
def test_alert_matching(row, expected):
    alert = flags.alert_flag(row, _config(), TODAY)
    assert (alert or {}).get("matched_in") == expected


def test_incomplete_hold_entry_is_refused(tmp_path):
    config = _config()
    del config["hold"][0]["role_family_recurs"]
    path = tmp_path / "hold.json"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError):
        flags.load_config(path)

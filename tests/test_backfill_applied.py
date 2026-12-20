from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "discovery" / "scripts"))

import backfill_applied_from_resumes as backfill  # noqa: E402
import jobs  # noqa: E402


def _frame(tmp_path):
    folder = tmp_path / "job"
    folder.mkdir(exist_ok=True)
    (folder / "resume_2026-09-12.docx").write_text("x")
    (folder / "resume_2026-09-14_r8.1.pdf").write_text("x")
    (folder / "cl_2026-10-01.docx").write_text("x")
    rows = [
        {"id": "1", "status": "generated", "folder_path": str(folder)},
        {"id": "2", "status": "generated", "folder_path": str(folder)},
        {"id": "3", "status": "generated", "folder_path": str(tmp_path / "gone")},
        {"id": "4", "status": "queued"},
        {"id": "5", "status": "queued"},
        {"id": "6", "status": "closed"},
        {"id": "7", "status": "applied", "date_applied": "2026-09-05"},
        {"id": "8", "status": "queued"},
    ]
    df = pd.DataFrame(rows).reindex(columns=jobs.COLUMNS).fillna("")
    df["company"], df["role_title"] = "Acme", "PM"
    df.attrs["tracker_revision"] = "rev"
    return df


def _role(**extra):
    return {"company": "New Co", "role_title": "APM", "date": "2026-12-08",
            "resume": "resume_archive/NewCo/r.pdf", **extra}


def test_plan_and_apply(tmp_path):
    manifest = {"hold": {"2": "user skip"},
                "roles": [_role(id="4"), _role(id="5"), _role(id="6"), _role(id="7"),
                          _role(url="https://example.com/a")]}
    plan = backfill.build_plan(_frame(tmp_path), manifest, live_ids={"4"})
    actions = {item["id"] or "new": item["action"] for item in plan}
    assert actions == {"4": "transition", "5": "update", "6": "hold", "7": "already_applied",
                       "new": "add", "1": "update", "2": "hold", "3": "hold"}
    out = backfill.apply_to_frame(_frame(tmp_path), plan, "2026-12-19").set_index("id")
    assert out.attrs["tracker_revision"] == "rev"
    assert out.loc["1", ["status", "date_applied"]].tolist() == ["applied", "2026-09-14"]
    assert out.loc["5", "date_applied"] == "2026-12-08"
    assert out.loc["9", "status"] == "applied" and out.loc["9", "source"] == "manual"
    assert out.loc["7", "date_applied"] == "2026-09-05" and out.loc["7", "notes"] == ""
    assert out.loc[["2", "3", "6", "8"], "status"].tolist() == ["generated", "generated", "closed", "queued"]


def test_rerun_adds_nothing(tmp_path):
    manifest = {"roles": [_role(url="https://example.com/a"), _role(role_title="No URL")]}
    df = _frame(tmp_path)
    first = backfill.apply_to_frame(df, backfill.build_plan(df, manifest, set()), "2026-12-19")
    again = backfill.build_plan(first, manifest, set())
    assert {item["action"] for item in again} <= {"already_applied", "hold"}

from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "discovery" / "scripts"))

import run_recruiting_execute as ex  # noqa: E402

REPORT = """# Daily report
- [x] job 7 | [Dream Co, APM](<https://x.test/7>)
- [ ] job 8 | [Other, PM](<https://x.test/8>)
- [X] invite I02 | [Acme: Pat](<https://www.linkedin.com/in/pat/>)
  > Hi Pat
- [ ] invite I03 | [Acme: Sam](<https://www.linkedin.com/in/sam/>)
- [x] followup F01 | [Acme: Maya](<https://www.linkedin.com/messaging/thread/2-a/>)
"""


def _run(tmp_path, *flags, text=REPORT, code=0):
    (tmp_path / "2026-12-21.md").write_text(text)
    calls = []
    def fake(cmd, cwd):
        calls.append((cmd, cwd))
        return SimpleNamespace(returncode=code)
    rc = ex.main(["--date", "2026-12-21", "--report-dir", str(tmp_path), "--batch-dir", str(tmp_path / "b"), *flags], run=fake)
    return rc, calls


def test_dry_run_acts_only_on_ticked_rows(tmp_path):
    rc, calls = _run(tmp_path)
    assert rc == 0
    (resumes, rcwd), (invites, icwd) = calls
    assert resumes[resumes.index("--id") + 1] == "7" and "--dry-run" in resumes and rcwd == ex.ROOT
    assert invites[invites.index("--approve") + 1] == "I02,F01" and "--execute" not in invites and icwd == ex.OUTREACH
    assert invites[invites.index("--batch") + 1].endswith("b/2026-12-21.json")
    assert (tmp_path / "2026-12-21-execute.json").exists()


def test_execute_flag_passes_through(tmp_path):
    _, calls = _run(tmp_path, "--execute")
    assert "--dry-run" not in calls[0][0] and "--execute" in calls[1][0]


def test_nothing_ticked_runs_nothing(tmp_path):
    rc, calls = _run(tmp_path, text=REPORT.replace("[x]", "[ ]").replace("[X]", "[ ]"))
    assert rc == 0 and calls == []


def test_failure_is_reported(tmp_path):
    rc, _ = _run(tmp_path, code=2)
    assert rc == 1


def test_missing_report_stops(tmp_path):
    assert ex.main(["--date", "2026-12-21", "--report-dir", str(tmp_path)], run=None) == 1

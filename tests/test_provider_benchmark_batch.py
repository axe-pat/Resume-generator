from __future__ import annotations

from types import SimpleNamespace

from scripts import run_provider_benchmark_batch as batch


def test_benchmark_run_makes_runtime_and_cursor_policy_explicit(monkeypatch, tmp_path):
    app_dir = tmp_path / "application"
    app_dir.mkdir()
    (app_dir / "jd.txt").write_text("Role description", encoding="utf-8")
    captured: dict[str, object] = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["env"] = kwargs["env"]
        return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    result = batch._run_one(
        {
            "_position": 1,
            "_app_dir": app_dir,
            "id": "test-role",
            "company": "Example",
            "role_title": "Forward Deployed Engineer",
        },
        provider="cursor",
        model="claude-sonnet-4-6",
        runtime_mode="v2",
        cursor_routing="grok",
        cursor_basic_model="auto",
        cursor_hard_model="cursor-grok-4.6-high",
        summary_selector="apply",
        skills_selector="apply",
        timeout=60,
        artifact_root=tmp_path / "artifacts",
    )

    command = captured["command"]
    environment = captured["env"]
    assert command[command.index("--cursor-routing") + 1] == "grok"
    assert command[command.index("--cursor-hard-model") + 1] == "cursor-grok-4.6-high"
    assert environment[batch.RUNTIME_MODE_ENV] == "v2"
    assert environment[batch.SUMMARY_SELECTOR_ENV] == "apply"
    assert environment[batch.SKILLS_SELECTOR_ENV] == "apply"
    assert result["runtime_mode"] == "v2"
    assert result["success"] is True

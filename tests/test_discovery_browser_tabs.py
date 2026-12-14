import io
import json
import sys
import time
from pathlib import Path

from shared import discovery_browser_tabs as tabs
from discovery.scripts import run_bounded_discovery as runner


def test_cleanup_closes_only_registered_tabs_and_forgets_already_closed(tmp_path, monkeypatch):
    for target in ['owned', 'already_closed']:
        (tmp_path / f'{target}.json').write_text(json.dumps({'target_id': target, 'port': 9222}))
    calls = []
    def request(url, **kwargs):
        calls.append(url)
        return io.BytesIO(json.dumps([{'id': 'owned'}, {'id': 'personal'}]).encode())
    monkeypatch.setattr(tabs, 'urlopen', request)
    tabs.cleanup_owned_tabs(tmp_path)
    assert [url for url in calls if '/json/close/' in url] == ['http://127.0.0.1:9222/json/close/owned']
    assert not list(tmp_path.glob('*.json'))


def test_unreachable_browser_preserves_ownership_for_retry(tmp_path, monkeypatch):
    marker = tmp_path / 'owned.json'
    marker.write_text(json.dumps({'target_id': 'owned', 'port': 9222}))
    def unavailable(*args, **kwargs):
        raise OSError('offline')
    monkeypatch.setattr(tabs, 'urlopen', unavailable)
    tabs.cleanup_owned_tabs(tmp_path)
    assert marker.exists()


def test_supervisor_cleans_up_after_force_terminated_worker(tmp_path, monkeypatch):
    cleaned = []
    monkeypatch.setattr(runner, 'cleanup_owned_tabs', lambda directory: cleaned.append(Path(directory)))
    code = runner.execute([sys.executable, '-c', 'import time; time.sleep(20)'],
                          deadline=time.time() + .15, log_path=tmp_path / 'worker.log')
    assert code == 124
    assert len(cleaned) == 1 and cleaned[0].is_dir()


def test_supervisor_passes_registry_to_worker_and_cleans_on_success(tmp_path, monkeypatch):
    cleaned = []
    monkeypatch.setattr(runner, 'cleanup_owned_tabs', lambda directory: cleaned.append(directory))
    output = tmp_path / 'registry.txt'
    code = runner.execute([sys.executable, '-c',
        'import os,pathlib,sys; pathlib.Path(sys.argv[1]).write_text(os.environ["DISCOVERY_TAB_REGISTRY"])', str(output)],
        deadline=time.time() + 5, log_path=tmp_path / 'worker.log')
    assert code == 0
    assert cleaned == [output.read_text()]


def test_owned_page_is_registered_before_work_and_failure_closes_it(tmp_path, monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setenv(tabs.REGISTRY_ENV, str(tmp_path))
    context = Mock()
    session = context.new_cdp_session.return_value
    session.send.return_value = {'targetInfo': {'targetId': 'our-target'}}
    page = tabs.new_page(context)
    assert json.loads((tmp_path / 'our-target.json').read_text())['target_id'] == 'our-target'
    page.close.assert_not_called()
    session.detach.assert_called_once()
    session.send.side_effect = RuntimeError('registration unavailable')
    import pytest
    with pytest.raises(RuntimeError):
        tabs.new_page(context)
    page.close.assert_called_once()

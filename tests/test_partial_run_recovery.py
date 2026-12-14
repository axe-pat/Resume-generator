import json
from discovery.scripts.review_run_discovery import collect_inputs


def test_review_includes_jobspy_checkpoints_without_final_artifact(tmp_path):
    p=tmp_path/'jobspy-checkpoints';p.mkdir()
    checkpoint=p/'query_39_saved.json';checkpoint.write_text(json.dumps({'jobs':[{'url':'https://example.com/job'}]}))
    assert checkpoint in collect_inputs(tmp_path)

import json
import sys
from discovery.scripts.review_run_discovery import collect_inputs


def test_review_includes_jobspy_checkpoints_without_final_artifact(tmp_path):
    p=tmp_path/'jobspy-checkpoints';p.mkdir()
    checkpoint=p/'query_39_saved.json';checkpoint.write_text(json.dumps({'jobs':[{'url':'https://example.com/job'}]}))
    assert checkpoint in collect_inputs(tmp_path)


def test_review_rebuilds_handoff_after_collector_is_killed(tmp_path):
    from discovery.scripts.run_bounded_discovery import atomic_json
    directory=tmp_path/'linkedin'; directory.mkdir()
    card={'url':'https://www.linkedin.com/jobs/view/12345/', 'company':'Example',
          'title':'Product Manager Graduate 2027',
          'jd_text':('Responsibilities: Manage product roadmap, research and analytics. '
                     'Qualifications: MBA graduating in 2027. ')*20}
    atomic_json(directory/'stream-state.json', {'queries':{'PM':{
        'outcomes':[{'card':card,'status':'jd_saved'}]}}})
    atomic_json(directory/'score-input.json', {'jobs':[]})
    paths=collect_inputs(tmp_path)
    jobs=json.loads(paths[0].read_text())['jobs']
    assert len(jobs)==1 and jobs[0]['jd_text']==card['jd_text']
    assert jobs[0]['url']==card['url']


def test_saved_review_with_uncertainty_is_not_reported_as_complete(tmp_path, monkeypatch):
    from discovery.scripts import review_saved_discovery as review
    from discovery.auto import linkedin_live
    source=tmp_path/'input.json'
    source.write_text(json.dumps({'jobs':[{'url':'https://example.com/job'}]}))
    logs=tmp_path/'discovery/auto/logs';logs.mkdir(parents=True)
    def score(*args, **kwargs):
        (logs/'linkedin_live_scored_test.json').write_text(json.dumps({'jobs':[{'decision':'Unsure'}]}))
    monkeypatch.setattr(review,'ROOT',tmp_path)
    monkeypatch.setattr(linkedin_live,'score_from_raw_artifacts',score)
    monkeypatch.setattr(sys,'argv',['review','--input',str(source)])
    assert review.main()==2

import json
from discovery.scripts import run_linkedin_streamed as stream

def test_admission_deduplicates_and_never_overfills_jd_capacity():
    cards=[{'url':'https://www.linkedin.com/jobs/view/1/'},{'url':'https://www.linkedin.com/jobs/view/1/?tracking=x'},{'url':'https://www.linkedin.com/jobs/view/2/'}]
    kept,deferred=stream.admit(cards,set(),1)
    assert len(kept)==1 and len(deferred)==1

def test_failed_search_does_not_starve_other_lanes(tmp_path,monkeypatch):
    calls=[]
    def stage(command,*args):
        calls.append(command)
        return 124,None
    monkeypatch.setattr(stream,'stage',stage)
    result=stream.run(['Graduate 2027','Spring 2027','MBA 2027'],tmp_path,5,25,window='24h')
    assert len(calls)==3
    assert set(result['queries'])=={'Graduate 2027','Spring 2027','MBA 2027'}

def test_daily_overlap_passes_two_day_filter_without_weekly_mode(tmp_path,monkeypatch):
    calls=[]
    monkeypatch.setattr(stream,'stage',lambda command,*args: calls.append(command) or (124,None))
    result=stream.run(['Graduate 2027'],tmp_path,5,25,window='24h',lookback_hours=48)
    assert calls[0][calls[0].index('--time')+1]=='r172800'
    assert result['window']=='24h' and result['lookback_hours']==48

def test_admission_cap_does_not_skip_remaining_searches(tmp_path,monkeypatch):
    captured=[]
    def fake_stage(command,marker,prefix,deadline):
        if marker=='Raw artifact: ':
            captured.append(command[command.index('--search')+1])
        cards=[dict(title='Product Manager Graduate 2027',company='Example',url=f'https://www.linkedin.com/jobs/view/{len(captured)}{i}/',jd_text='Complete saved description')for i in range(3)]
        artifact=prefix.with_suffix('.json');artifact.write_text(json.dumps({'cards':cards}))
        return 0,artifact
    monkeypatch.setattr(stream,'stage',fake_stage)
    monkeypatch.setattr(stream,'recovered_checkpoint',lambda p:p)
    monkeypatch.setattr(stream,'usable_jd',lambda c:bool(c.get('jd_text')))
    result=stream.run(['Graduate 2027','Spring 2027','MBA 2027'],tmp_path,5,2,window='24h')
    assert captured==['Graduate 2027','Spring 2027','MBA 2027']
    assert result['searches_processed']==3 and result['admitted']==2
    assert result['status']=='finished_with_gaps'

def test_interrupted_batch_resumes_jds_without_recollecting(tmp_path,monkeypatch):
    raw=tmp_path/'raw.json';selected=tmp_path/'selected.json';partial=tmp_path/'partial.json';full=tmp_path/'full.json'
    cards=[{'title':'Product Manager 2027','company':'Example','url':f'https://www.linkedin.com/jobs/view/{i}/','jd_text':''}for i in [1,2]]
    for p in [raw,selected]:p.write_text(json.dumps({'cards':cards,'count':2}))
    partial.write_text(json.dumps({'cards':[{**cards[0],'jd_text':'Saved description'},cards[1]]}))
    full.write_text(json.dumps({'cards':[{**r,'jd_text':'Complete saved description'}for r in cards]}))
    calls=[]
    def stage(command,marker,*args):
        calls.append(marker)
        if marker=='Raw artifact: ':return 0,raw
        if marker=='Selected raw artifact: ':return 0,selected
        return (124,partial)if calls.count(marker)==1 else(0,full)
    monkeypatch.setattr(stream,'stage',stage)
    monkeypatch.setattr(stream,'recovered_checkpoint',lambda p:p)
    monkeypatch.setattr(stream,'usable_jd',lambda c:bool(c.get('jd_text')))
    first=stream.run(['Product Manager 2027'],tmp_path/'run',5,2)
    assert first['queries']['Product Manager 2027']['status']=='interrupted'
    assert first['jds_saved']==1
    assert first['queries']['Product Manager 2027']['outcomes'][1]['status']=='jd_unfinished_interruption'
    second=stream.run(['Product Manager 2027'],tmp_path/'run',90,2,resume=True)
    assert second['deadline']==first['deadline']
    assert second['jds_saved']==2 and second['status']=='finished'
    assert calls.count('Raw artifact: ')==1

def test_expired_budget_still_publishes_saved_input(tmp_path,monkeypatch):
    stream.atomic_json(tmp_path/'stream-state.json',{'queries':{},'deadline':0})
    monkeypatch.setattr(stream,'stage',lambda *a:(_ for _ in ()).throw(AssertionError('Must not collect after expiry')))
    state=stream.run(['example'],tmp_path,5,2,resume=True)
    assert state['status']=='finished_with_gaps'
    assert json.loads((tmp_path/'score-input.json').read_text())['jobs']==[]

def test_exact_run_inputs_do_not_include_other_runs(tmp_path):
    from discovery.scripts.review_run_discovery import collect_inputs
    other=tmp_path/'old-jobspy.json';other.write_text('{"jobs":[]}')
    run=tmp_path/'run';(run/'linkedin').mkdir(parents=True)
    stream_input=run/'linkedin/score-input.json';stream_input.write_text('{"jobs":[]}')
    assert collect_inputs(run)==[stream_input]

def test_credit_failure_stops_retrying_same_job():
    from discovery.auto import scorer
    from types import SimpleNamespace
    calls=[]
    def fail(**kwargs):
        calls.append(kwargs)
        raise RuntimeError('Your credit balance is too low to access the Anthropic API')
    jd=('MBA graduates completing their degree between December 2026 and June 2027 are eligible. '
        'The Associate Product Manager owns product discovery, roadmap, user research and engineering prioritization. '
        'Responsibilities include working with engineering, design and business teams to measure customer outcomes. '
        'Qualifications include analytical skills, technical experience, communication and product delivery. ')*5
    result=scorer.score_job({'company':'Example','role_title':'Associate Product Manager 2027','lane':'B','jd_text':jd},SimpleNamespace(messages=SimpleNamespace(create=fail)),'candidate','rubric',verbose=False)
    assert result.get('_scoring_fatal_error')=='insufficient_credits'
    assert len(calls)==1
    calls.clear()
    jobs=[{'company':'Example','role_title':'Associate Product Manager 2027','lane':'B','jd_text':jd,'url':str(i)}for i in range(8)]
    out=scorer.score_batch(jobs,client=SimpleNamespace(messages=SimpleNamespace(create=fail)),verbose=False)
    assert len(calls)<=2
    assert len(out)==8 and all(r['decision']=='Error'for r in out)


def test_hydration_gets_fresh_budget_after_slow_search(tmp_path, monkeypatch):
    clock=[100.0]
    monkeypatch.setattr(stream.time, 'time', lambda: clock[0])
    cards=[{'title':'Product Manager 2027','company':'Example','url':'https://www.linkedin.com/jobs/view/123/','jd_text':''}]
    raw=tmp_path/'raw.json'; raw.write_text(json.dumps({'cards':cards}))
    deadlines={}
    def stage(command, marker, directory, deadline):
        deadlines[marker]=deadline
        if marker=='Raw artifact: ':
            clock[0]+=65
        if marker=='Hydrated raw artifact: ':
            return 124, raw
        return 0, raw
    monkeypatch.setattr(stream,'stage',stage)
    monkeypatch.setattr(stream,'recovered_checkpoint',lambda p:p)
    stream.run(['Graduate 2027','Spring 2027','MBA 2027'],tmp_path/'run',5,1,window='24h')
    assert deadlines['Hydrated raw artifact: ']>165


def test_public_hydration_avoids_browser_when_all_jds_available(tmp_path, monkeypatch):
    from discovery.auto import linkedin_live as live
    from discovery.auto import public_job_description as public
    source=tmp_path/'cards.json'
    source.write_text(json.dumps({'cards':[{'title':'Product Manager 2027','company':'Example','url':'https://www.linkedin.com/jobs/view/123/','jd_text':''}]}))
    jd=('Responsibilities: Own product roadmap and delivery. Qualifications: MBA graduate in 2027. ')*50
    monkeypatch.setattr(public,'fetch_cached_public_listing',lambda *a,**k:{'retrieval_status':'retrieved','jd_text':jd})
    checkpoint_dir=tmp_path/'fresh-logs'
    monkeypatch.setattr(live,'LOGS_DIR',checkpoint_dir)
    monkeypatch.setattr(live,'sync_playwright',lambda: (_ for _ in ()).throw(AssertionError('Browser should not open')))
    result=live.hydrate_from_raw_artifacts([str(source)],9222,True,1)
    saved=json.loads(result.read_text())
    assert saved['cards'][0]['jd_text']==jd
    assert saved['jd_repair_summary']['repaired']==1


def test_fast_hydration_artifacts_cannot_overwrite_each_other(tmp_path, monkeypatch):
    from discovery.auto import linkedin_live as live
    monkeypatch.setattr(live,'LOGS_DIR',tmp_path)
    a=live._write_run_artifact('hydrated',{'cards':['first']})
    b=live._write_run_artifact('hydrated',{'cards':['second']})
    assert a!=b
    assert json.loads(a.read_text())['cards']==['first']


def test_public_reads_back_off_on_429_and_retry():
    from discovery.auto.linkedin_live import _paced_public_reads
    calls, sleeps = [], []
    replies = iter([{'retrieval_status': 'http_429'}, {'retrieval_status': 'retrieved', 'jd_text': 'x'}])
    def fetch(card):
        calls.append(card)
        return next(replies)
    out = list(_paced_public_reads(['a'], fetch, sleep=sleeps.append))
    assert calls == ['a', 'a']
    assert sleeps == [8]
    assert out[0][1]['retrieval_status'] == 'retrieved'


def test_public_reads_stop_after_persistent_throttling():
    from discovery.auto.linkedin_live import _paced_public_reads
    calls = []
    def fetch(card):
        calls.append(card)
        return {'retrieval_status': 'http_429'}
    out = list(_paced_public_reads(list('abcdef'), fetch, sleep=lambda s: None, max_throttled=2))
    # Two listings exhaust their retries; the rest go to the signed-in browser.
    assert [card for card, _ in out] == ['a', 'b']
    assert len(calls) == 6

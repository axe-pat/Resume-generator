from urllib.parse import parse_qs, urlsplit
from discovery.auto.import_handshake_csv import (
    CsvJob, HANDSHAKE_QUERY_PACKS, _search_urls, _duplicate_count,
    _handshake_title_prefilter_reason, _parse_card_metadata,
)
from shared.job_eligibility import evaluate_discovery_timing


def test_native_queries_have_separate_keywords_and_pages():
    urls = _search_urls('https://app.joinhandshake.com/job-search?jobType=3&page=9', HANDSHAKE_QUERY_PACKS['A'], 2)
    assert len(urls) == 6
    params = [parse_qs(urlsplit(url).query) for url in urls]
    assert {p['query'][0] for p in params} == set(HANDSHAKE_QUERY_PACKS['A'])
    assert all(p['jobType'] == ['3'] for p in params)
    assert [p['page'][0] for p in params] == ['1'] * 3 + ['2'] * 3


def test_campus_search_keeps_native_filter_without_internship_query():
    url, = _search_urls('https://app.joinhandshake.com/job-search?jobType=6&sort=posted_date_desc', (), 1)
    params = parse_qs(urlsplit(url).query)
    assert params['jobType'] == ['6']
    assert 'query' not in params


def test_missing_term_gets_jd_review_but_explicit_summer_does_not():
    def job(title):
        return CsvJob('1', 'Example', title, '', '', '', '', '')
    for title in ['Product Management Intern', 'Business Operations Intern', 'Strategy Intern']:
        assert not _handshake_title_prefilter_reason(job(title))
    assert _handshake_title_prefilter_reason(job('Product Management Intern Summer 2027'))
    assert _handshake_title_prefilter_reason(job('Development/Fundraising Intern'))
    assert _handshake_title_prefilter_reason(job('Product Manager'))


def test_title_exclusions_are_not_reported_as_duplicates():
    rows = [{'reason': 'title_prefilter:lane_a_not_explicit_spring_2027'}] * 9 + [{'reason': 'duplicate_url'}]
    assert _duplicate_count(rows) == 1


def test_mba_graduate_missing_start_stays_clarification_lead():
    status, reason = evaluate_discovery_timing('Networking MBA Product Manager Graduate', 'Completed MBA required by start date. Full-time.', 'B')
    assert status == 'unsure'
    assert 'timing unconfirmed' in reason
    assert evaluate_discovery_timing('Networking MBA Product Manager Graduate', 'Start immediately. Full-time.', 'B')[0] == 'reject'


def test_current_handshake_card_metadata():
    assert _parse_card_metadata('SprintRay Inc.\nProduct Management Intern\n$32-35/hr · Internship · Jan 3—Jun 26\nLos Angeles, CA', 'Product Management Intern') == ('SprintRay Inc.', 'Product Management Intern')


def test_detail_term_survives_description_trimming_without_other_card_dates():
    from discovery.auto.import_handshake_csv import _trim_jd_text
    body = "Other company\nSummer 2027 Intern\nSprintRay Inc.\nProduct Management Intern\nAt a glance\nPart-time. From January 4, 2027 to June 27, 2027\nJob description\nProduct Management Intern\nBuild prototypes and analyze product usage.\nWhat they're looking for\nMasters"
    jd = _trim_jd_text(body, 'SprintRay Inc.', 'Product Management Intern')
    assert 'January 4, 2027' in jd
    assert 'Summer 2027 Intern' not in jd
    assert evaluate_discovery_timing('Product Management Intern', jd, 'A')[0] == 'keep'


def test_saved_handshake_descriptions_resume_without_browser(tmp_path, monkeypatch):
    import asyncio
    from playwright import async_api
    from discovery.auto import import_handshake_csv as hs
    job=hs.CsvJob('1','USC','Graduate Assistant','','','','','https://app.joinhandshake.com/job-search/123')
    checkpoint=tmp_path/'jds.json'
    checkpoint.write_text(__import__('json').dumps({'jobs':[{'url':job.url,'ok':True,'jd_text':'Saved description'}]}))
    monkeypatch.setattr(async_api,'async_playwright',lambda: (_ for _ in ()).throw(AssertionError('No repeat fetch')))
    rows=asyncio.run(hs._fetch_with_cdp([job],'http://127.0.0.1:9222',0,checkpoint))
    assert rows[0]['jd_text']=='Saved description'


def test_income_filter_holds_required_work_study_and_long_commitments():
    from discovery.auto.scorer import score_job
    for requirement in ['Federal Work Study is required.', 'Must have federal work-study eligibility.', 'Must be available through Spring 2028 at a minimum.']:
        row=score_job({'company':'USC','role_title':'Student Assistant','lane':'C','jd_text':'$22/hour. '+requirement},None,'','',verbose=False)
        assert row['decision']=='Unsure'
        assert row['status']=='review'


def test_income_filter_keeps_optional_work_study_and_missing_dates():
    from discovery.auto.scorer import score_job
    for requirement in ['Federal Work Study is not required.', 'Work-study preferred.', 'Current graduate student preferred.', 'Must be available through Spring 2027.']:
        row=score_job({'company':'USC','role_title':'Graduate Assistant','lane':'C','jd_text':'$22/hour. '+requirement},None,'','',verbose=False)
        assert row['decision']=='Proceed'


def test_income_roles_allow_front_desk_but_hold_missing_pay_and_required_work_study():
    from discovery.auto.scorer import score_job
    def score(jd):
        return score_job({'company':'USC','role_title':'Library Assistant','lane':'C','jd_text':jd},None,'','',verbose=False)
    assert score('$18/hour. Front desk and customer service.')['decision']=='Proceed'
    assert score('Provide IT support. Salary to be discussed.')['decision']=='Unsure'
    assert score('$18/hour. Must be currently enrolled USC students who have been awarded Federal Work Study for the academic year.')['decision']=='Unsure'
    assert score('$20/hour. LENGTH OF APPOINTMENT: January 11, 2027- August 31, 2027')['decision']=='Unsure'


def test_handshake_saved_rejections_use_jd_dates_and_education():
    from discovery.auto.scorer import score_job
    def score(jd):
        return score_job({'company':'Example','role_title':'Business Intern','lane':'A','jd_text':jd},None,'','',verbose=False)
    assert score('Full-time. From May 10, 2027 to August 13, 2027. Paid $25/hour.')['decision']=='Reject'
    assert score('Currently pursuing a master’s degree. Must be graduating no sooner than September 2027.')['decision']=='Reject'


def test_year_alone_does_not_reject_undated_internship_after_jd_reading():
    from shared.job_eligibility import evaluate_discovery_timing, classify_discovery_job_offline
    assert evaluate_discovery_timing('2027 Product Management Intern','Current graduate students welcome.','A')[0]=='unsure'
    for jd in ['$18/hour. Federal Work Study is required.','Hourly rate not provided.']:
        result=classify_discovery_job_offline({'role_title':'Library Assistant','lane':'C','jd_text':jd})
        assert result['classification']=='unsure'

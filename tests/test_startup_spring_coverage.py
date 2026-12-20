"""Spring 2027 startup coverage: titles, Built In seeds and the YC LA crawl floor."""
import pytest

from discovery.auto import startup_apply_pipeline as sap


@pytest.mark.parametrize("title", [
    "Product Management Intern",
    "Spring 2027 Product Management Intern",
    "Product Manager Intern",
    "Growth Intern",
    "Operations Intern",
    "AI Automation Intern",
    "Business Analyst Intern",
    "Analytics Intern",
])
def test_spring_scope_titles_are_admitted(title):
    assert sap._is_target_startup_role(title)


@pytest.mark.parametrize("title", [
    "Growth Marketing Intern",
    "Sales Operations Intern",
    "Finance Operations Intern",
    "Software Engineer Intern",
    "Head of Operations",
    "Warehouse Operations Associate",
])
def test_out_of_scope_titles_stay_rejected(title):
    assert not sap._is_target_startup_role(title)


def test_built_in_la_includes_internship_and_operations_feeds():
    source = next(s for s in sap.SOURCE_REGISTRY if s.source_id == "builtin_la_job_lists")
    assert "https://www.builtinla.com/jobs/internships" in source.seed_urls
    assert "https://www.builtinla.com/jobs/operations/entry-level" in source.seed_urls


def test_yc_la_crawl_is_not_capped_by_the_run_limit(monkeypatch):
    seen = {}
    def fake_yc(source, limit_companies):
        seen[source.source_id] = limit_companies
        return []
    monkeypatch.setattr(sap, "_discover_yc_source_jobs", fake_yc)
    sap._discover_startup_jobs(limit_companies=12, include_sources={"yc_los_angeles", "yc_sf_bay_hiring"}, verbose=False)
    assert seen["yc_los_angeles"] == 50
    assert seen["yc_sf_bay_hiring"] == 12


def test_sales_style_growth_titles_stay_rejected():
    assert not sap._is_target_startup_role("Business Growth Intern")
    assert not sap._is_target_startup_role("Sales Growth Intern")


@pytest.mark.parametrize("pay", [
    "Monthly stipend provided",
    "Compensation: $2,500 per month",
    "$3,000/month",
    "This is a paid internship.",
])
def test_non_hourly_pay_is_not_treated_as_unpaid(pay):
    from shared.job_eligibility import evaluate_lane_c
    keep, reason, low, high = evaluate_lane_c("Student Assistant", "Duties include research.", pay)
    assert keep, reason
    assert low is None and high is None


def test_unpaid_wording_still_blocks_stipend_fallback():
    from shared.job_eligibility import evaluate_lane_c
    keep, _, _, _ = evaluate_lane_c("Volunteer Assistant", "Unpaid role. A stipend is not provided.", "")
    assert not keep


def test_no_pay_evidence_still_goes_to_review():
    from shared.job_eligibility import evaluate_lane_c
    keep, reason, _, _ = evaluate_lane_c("Student Assistant", "Duties include filing.", "")
    assert not keep and "pay review" in reason

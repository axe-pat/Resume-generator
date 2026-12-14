#!/usr/bin/env python3
"""
Import Handshake jobs into the application tracker from a CSV export or a
saved Handshake search URL.

This is intentionally browser-backed: direct HTTP fetches to Handshake are
Cloudflare/auth gated, so JD extraction requires a signed-in Chrome session with
remote debugging enabled.

Default behavior is dry-run. Pass --write to append accepted rows to jobs.xlsx
and refresh the current apply queue.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import pandas as pd

HERE = Path(__file__).resolve().parent
DISCOVERY_DIR = HERE.parent
ROOT = DISCOVERY_DIR.parent
LOGS_DIR = HERE / "logs"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# The repository tracker must win over the unrelated discovery/auto/jobs.py module.
sys.path.insert(0, str(ROOT))
import jobs  # noqa: E402
from scorer import DEFAULT_MODEL, score_batch  # noqa: E402
from shared.discovery_browser_tabs import new_page_async
from shared.discovery_sources import min_apply_queue_score_for_row  # noqa: E402
from shared.job_eligibility import (  # noqa: E402
    LANE_A,
    LANE_B,
    LANE_C,
    annotate_discovery_job,
    classify_start_timing,
    normalize_discovery_lane,
)

SOURCE_TAG = "handshake_jobs_v1"
HANDSHAKE_RUN_ARTIFACT_SCHEMA = "resume_generator.handshake_import_run"
HANDSHAKE_RUN_ARTIFACT_VERSION = 1
DEFAULT_CSV = Path("/Users/akshat/Downloads/-JobTitle-Company-Industry-Pay-Deadline-Status-URL.csv")
DEFAULT_SEARCH_URL = (
    "https://app.joinhandshake.com/job-search?jobType=3&sort=posted_date_desc&per_page=25&page=1"
)
HANDSHAKE_QUERY_PACKS = {
    "B": ("Associate Product Manager 2027", "Business Operations New Grad 2027", "MBA Program 2027"),
    "A": (
        "product intern",
        "business operations intern",
        "strategy intern",
    ),
    "C": (
        "on-campus",
        "part-time",
        "student worker",
        "research assistant",
        "teaching assistant",
    ),
}
HANDSHAKE_JOB_ID_RE = re.compile(r"/job-search/(\d+)")
GENERIC_LINK_TEXT = {
    "apply",
    "job",
    "open",
    "save",
    "view",
    "view details",
    "view job",
    "view posting",
}

HANDSHAKE_TITLE_PREFILTERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("camp_or_childcare", re.compile(r"\b(summer camp|camp administrative|camp counselor|childcare)\b", re.I)),
    ("admin_or_clerical", re.compile(r"\b(administrative|admin assistant|office assistant|clerical|receptionist)\b", re.I)),
    ("hr_or_recruiting", re.compile(r"\b(human resources|hr\b|recruit(?:er|ing)|talent acquisition|compensation and benefits)\b", re.I)),
    ("channel_management", re.compile(r"\bchannel management specialist\b", re.I)),
    ("social_media", re.compile(r"\b(social media|livestream|live stream|content creator)\b", re.I)),
    ("generic_sales_bd", re.compile(r"\b(sales\s*(?:&|and)\s*business development|sales business development|business development intern)\b", re.I)),
    ("arts_or_production", re.compile(r"\b(production intern|symphony|theatre|theater|performing arts)\b", re.I)),
)


@dataclass
class CsvJob:
    row_number: str
    company: str
    role_title: str
    industry: str
    pay: str
    deadline: str
    urgency: str
    url: str
    origin: str = "csv"
    apply_flow: str = ""


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _is_generic_link_text(value: str) -> bool:
    normalized = re.sub(r"\s+", " ", _clean(value).lower())
    return normalized in GENERIC_LINK_TEXT


def _handshake_title_prefilter_reason(job: CsvJob, lane: str = LANE_A) -> str:
    if lane == LANE_B:
        from discovery.scripts.select_linkedin_2027_candidates import classify_title
        return "" if classify_title(job.role_title)[0] else "lane_b_title_mismatch"
    text = f"{job.company}\n{job.role_title}"
    for label, pattern in HANDSHAKE_TITLE_PREFILTERS:
        if pattern.search(text):
            return label
    timing = classify_start_timing(job.role_title, "")
    if timing in {"summer_2027_internship", "summer_internship_unspecified_year"}:
        return "lane_a_wrong_season"
    if not re.search(r"\b(intern(?:ship)?|co[- ]?op)\b", job.role_title, re.I):
        return "lane_a_not_internship"
    if not re.search(r"\b(product|strategy|strategic|operations|solutions|analytics|business)\b", job.role_title, re.I):
        return "lane_a_title_mismatch"
    return ""


def _canonical_handshake_url(url: str) -> str:
    raw = _clean(url)
    if not raw:
        return ""
    absolute = urljoin("https://app.joinhandshake.com", raw)
    match = HANDSHAKE_JOB_ID_RE.search(absolute)
    if match:
        return f"https://app.joinhandshake.com/job-search/{match.group(1)}"
    return absolute


def _url_hash(url: str) -> str:
    canonical = _canonical_handshake_url(url) or url
    return hashlib.md5(canonical.strip().lower().encode()).hexdigest() if canonical else ""


def _tc_hash(company: str, title: str) -> str:
    return hashlib.md5(f"{company.strip().lower()}|{title.strip().lower()}".encode()).hexdigest()


def _load_csv(path: Path) -> list[CsvJob]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        required = {"#", "Job Title", "Company", "Industry", "Pay", "Deadline", "Status", "URL"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise SystemExit(f"CSV missing required columns: {', '.join(sorted(missing))}")
        rows = []
        for row in reader:
            url = _clean(row.get("URL"))
            company = _clean(row.get("Company"))
            title = _clean(row.get("Job Title"))
            if not url or not company or not title:
                continue
            rows.append(
                CsvJob(
                    row_number=_clean(row.get("#")),
                    company=company,
                    role_title=title,
                    industry=_clean(row.get("Industry")),
                    pay=_clean(row.get("Pay")),
                    deadline=_clean(row.get("Deadline")),
                    urgency=_clean(row.get("Status")),
                    url=url,
                    origin="csv",
                )
            )
    return rows


def _search_url_for_page(search_url: str, page_number: int) -> str:
    parts = urlsplit(search_url)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "page"]
    query.append(("page", str(page_number)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), parts.fragment))


def _parse_card_metadata(text: str, anchor_text: str = "") -> tuple[str, str]:
    lines = [_clean(line) for line in re.split(r"\n+", text or "") if _clean(line)]
    anchor = _clean(anchor_text)
    if anchor and not _is_generic_link_text(anchor) and not HANDSHAKE_JOB_ID_RE.search(anchor) and len(anchor) > 3:
        title = anchor
        candidates = [line for line in lines if line != title]
        company = candidates[0] if candidates else ""
        return company, title

    noise_prefixes = (
        "save",
        "apply",
        "posted",
        "expires",
        "job",
        "internship",
        "full-time",
        "part-time",
        "$",
    )
    useful = [
        line
        for line in lines[:8]
        if not line.lower().startswith(noise_prefixes) and len(line) <= 120
    ]
    if len(useful) >= 2:
        return useful[0], useful[1]
    if useful:
        return "", useful[0]
    return "", ""


def _search_urls(search_url: str, query_terms: tuple[str, ...], max_pages: int) -> list[str]:
    """Use Handshake's observed native query parameter; do not infer dates from titles."""
    parts = urlsplit(search_url)
    params = [(k, v) for k, v in parse_qsl(parts.query) if k not in {"query", "page"}]
    terms = query_terms or (dict(parse_qsl(parts.query)).get("query", ""),)
    return [urlunsplit((parts.scheme, parts.netloc, parts.path,
                       urlencode(params + ([("query", term)] if term else []) + [("page", str(page))]), parts.fragment))
            for page in range(1, max_pages + 1) for term in terms]


def _duplicate_count(skipped: list[dict]) -> int:
    return sum(row.get("reason") in {"duplicate_url", "previously_seen_handshake", "duplicate_company_title", "duplicate_in_csv"} for row in skipped)


async def _discover_search_with_cdp(
    search_url: str,
    cdp_url: str,
    delay_ms: int,
    max_pages: int,
    max_results: int,
    query_terms: tuple[str, ...] = (),
    checkpoint_path: Path | None = None,
) -> list[CsvJob]:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise SystemExit("Playwright is not installed in this venv.") from exc

    discovered: list[CsvJob] = []
    seen: set[str] = set()
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(cdp_url, timeout=20000)
        except Exception as exc:
            raise SystemExit(
                f"Could not attach to Chrome at {cdp_url}. "
                "Launch a signed-in Handshake browser with remote debugging first."
            ) from exc

        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await new_page_async(context, cdp_url)
        try:

            search_urls = _search_urls(search_url, query_terms, max_pages)
            per_search_cap = max(1, max_results // len(search_urls)) if max_results else 0
            for page_number, page_url in enumerate(search_urls, 1):
                print(f"Discovering Handshake search page {page_number}: {page_url}")
                await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
                await page.wait_for_timeout(delay_ms)
                try:
                    await page.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass

                body_text = await page.locator("body").inner_text(timeout=10000)
                blocker = _looks_like_blocker(body_text, "")
                if blocker:
                    if discovered:
                        print(
                            f"Handshake search page {page_number} could not be read ({blocker}); "
                            f"keeping {len(discovered)} result(s) from completed page(s)."
                        )
                        break
                    raise SystemExit(f"Handshake search page could not be read: {blocker}")

                cards = await page.evaluate(
                    """
                    () => Array.from(document.querySelectorAll('[data-hook^="job-hide-button-"]')).map((button) => {
                      const id = button.getAttribute('data-hook').replace('job-hide-button-', '');
                      let node = button;
                      for (let depth = 0; depth < 10 && node.parentElement; depth += 1) {
                        node = node.parentElement;
                        if ((node.innerText || '').split('\\n').filter(Boolean).length >= 3) break;
                      }
                      return {href: 'https://app.joinhandshake.com/job-search/' + id,
                              anchorText: button.getAttribute('aria-label').replace(/^Hide /, ''),
                              text: node.innerText || ''};
                    }).concat(Array.from(document.querySelectorAll('a[href*="/job-search/"]')).map((anchor) => {
                      let node = anchor;
                      for (let depth = 0; depth < 5 && node.parentElement; depth += 1) {
                        node = node.parentElement;
                        const text = (node.innerText || '').trim();
                        if (text.split('\\n').filter(Boolean).length >= 3) break;
                      }
                      return {
                        href: anchor.href,
                        anchorText: (anchor.innerText || '').trim(),
                        text: (node.innerText || anchor.innerText || '').trim(),
                      };
                    }))
                    """
                )

                page_new = 0
                for card in cards:
                    raw_url = urljoin("https://app.joinhandshake.com", str(card.get("href") or ""))
                    url_key = _canonical_handshake_url(raw_url)
                    if not raw_url or not url_key or url_key in seen:
                        continue
                    seen.add(url_key)
                    company, title = _parse_card_metadata(str(card.get("text") or ""), str(card.get("anchorText") or ""))
                    discovered.append(
                        CsvJob(
                            row_number=f"search-p{page_number}-{len(discovered) + 1}",
                            company=company,
                            role_title=title,
                            industry="",
                            pay="",
                            deadline="",
                            urgency="",
                            url=raw_url,
                            origin="search",
                        )
                    )
                    page_new += 1
                    if per_search_cap and page_new >= per_search_cap:
                        break

                if checkpoint_path:
                    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
                    temp = checkpoint_path.with_suffix(".tmp")
                    temp.write_text(json.dumps({"jobs": [asdict(job) for job in discovered], "last_completed_search_url": page_url, "search_urls": search_urls}, indent=2))
                    temp.replace(checkpoint_path)
                print(f"  found {page_new} new job link(s) on page {page_number}")
                if max_results and len(discovered) >= max_results:
                    break

        finally:
            await page.close()

    return discovered


def _existing_keys(df: pd.DataFrame) -> tuple[set[str], set[str]]:
    url_hashes = set(df.get("url_hash", pd.Series(dtype=str)).fillna("").astype(str))
    title_company = {
        _tc_hash(str(row.get("company") or ""), str(row.get("role_title") or ""))
        for _, row in df.iterrows()
    }
    return url_hashes, title_company


def _historical_seen_url_hashes() -> set[str]:
    seen: set[str] = set()
    for path in LOGS_DIR.glob("handshake_import_*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if payload.get("source") != SOURCE_TAG or not payload.get("write"):
            continue
        for item in payload.get("scored") or []:
            decision = str(item.get("decision") or "").strip().lower()
            fit_score = str(item.get("fit_score") or "").strip()
            url = str(item.get("url") or "").strip()
            if url and (decision or fit_score):
                seen.add(_url_hash(url))
        for item in payload.get("fetch_failed") or []:
            url = str(item.get("url") or "").strip()
            if url:
                seen.add(_url_hash(url))
    return seen


def _detect_apply_flow(text: str) -> str:
    if re.search(r"(?im)^\s*apply externally\s*$", text or ""):
        return "external"
    if re.search(r"(?im)^\s*apply\s*$", text or ""):
        return "internal"
    return "unknown"


def _source_notes(job: CsvJob, *, apply_flow: str = "", lane: str = LANE_A) -> str:
    import_label = "Handshake search import" if job.origin == "search" else "Handshake CSV import"
    flow = (apply_flow or job.apply_flow or "").strip().lower()
    parts = [
        import_label,
        f"CSV row {job.row_number}" if job.row_number else "",
        f"Apply flow: {flow}" if flow else "",
        f"Industry: {job.industry}" if job.industry else "",
        f"Pay: {job.pay}" if job.pay else "",
        f"Urgency: {job.urgency}" if job.urgency else "",
    ]
    return "; ".join(part for part in parts if part)


def _candidate_dict(
    job: CsvJob,
    jd_text: str,
    *,
    company: str = "",
    role_title: str = "",
    apply_flow: str = "",
    lane: str = LANE_A,
) -> dict[str, Any]:
    today = datetime.now().strftime("%Y-%m-%d")
    effective_company = _clean(company) or job.company or "Unknown"
    effective_title = _clean(role_title) or job.role_title or "Unknown Handshake Role"
    candidate = {
        "id": "",
        "date_found": today,
        "date_posted": "",
        "company": effective_company,
        "role_title": effective_title,
        "role_type": "",
        "location": "",
        "url": job.url,
        "url_hash": _url_hash(job.url),
        "source": SOURCE_TAG,
        "fit_score": "",
        "fit_rationale": "",
        "status": "new",
        "date_applied": "",
        "folder_path": "",
        "resume_run": "",
        "jd_text": jd_text,
        "notes": _source_notes(job, apply_flow=apply_flow, lane=lane),
        "lane": normalize_discovery_lane(lane),
        "pay_text": job.pay,
        "application_deadline": job.deadline,
        "deadline": job.deadline,
        "deadline_source": "provided" if job.deadline else "",
        "everify_status": "",
        "sponsorship_flag": "",
        "classification": "",
        "reject_reason": "",
    }
    return annotate_discovery_job(candidate, default_lane=lane)


def _looks_like_blocker(text: str, title: str) -> str:
    lower = text.lower()
    if not text.strip():
        return "empty page text"
    if "just a moment" in lower and "cloudflare" in lower:
        return "Cloudflare challenge"
    if "sign in" in lower and "handshake" in lower and len(text) < 2500:
        return "Handshake login wall"
    if "enable javascript" in lower and len(text) < 2500:
        return "JavaScript/browser challenge"
    if len(text) < 500:
        return f"too little page text ({len(text)} chars)"
    if title and title.lower() not in lower and len(text) < 1800:
        return "job title not visible in extracted text"
    return ""


async def _expand_handshake_page(page: Any) -> None:
    selectors = [
        "button:has-text('More')",
        "button:has-text('Show more')",
        "[role=button]:has-text('More')",
        "[role=button]:has-text('Show more')",
    ]
    for selector in selectors:
        locator = page.locator(selector)
        try:
            count = min(await locator.count(), 6)
        except Exception:
            continue
        for idx in range(count):
            try:
                item = locator.nth(idx)
                if await item.is_visible(timeout=1000):
                    await item.click(timeout=2000)
                    await page.wait_for_timeout(350)
            except Exception:
                continue


def _trim_jd_text(text: str, company: str, title: str) -> str:
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    lower = text.lower()
    start = 0
    detail_idx = lower.rfind("job description")
    title_idx = (
        lower.rfind(title.lower(), 0, detail_idx)
        if title and detail_idx != -1
        else lower.find(title.lower()) if title else -1
    )
    company_idx = (
        lower.rfind(company.lower(), max(0, title_idx - 600), title_idx)
        if company and title_idx != -1
        else lower.find(company.lower()) if company else -1
    )
    if title_idx != -1 and company_idx != -1 and 0 <= title_idx - company_idx <= 600:
        start = company_idx
    elif title_idx != -1:
        start = max(0, title_idx - 80)
    else:
        for anchor in ("job description", "about the role", "about the job", "responsibilities", "what you'll do"):
            idx = lower.find(anchor)
            if idx != -1:
                start = max(0, idx - 120)
                break

    trimmed = text[start:]
    # Handshake keeps term dates/hours outside the description. Preserve the
    # selected detail's summary, without bringing in other search-card dates.
    glance_idx = text.rfind("At a glance", 0, detail_idx) if detail_idx >= 0 else -1
    if 0 <= glance_idx < start:
        trimmed = text[glance_idx:detail_idx] + "\n" + trimmed
    end_markers = (
        "\nWhat they're looking for",
        "\nWhat your school says",
        "\nAbout the employer",
        "\nSimilar Jobs",
        "\nAlumni at this employer",
    )
    end_positions = [
        trimmed.find(marker)
        for marker in end_markers
        if trimmed.find(marker) >= 0
    ]
    if end_positions:
        trimmed = trimmed[: min(end_positions)]
    if company and company.lower() not in trimmed.lower():
        trimmed = f"{company}\n{title}\n\n{trimmed}"
    return trimmed[:12000]


def _parse_detail_metadata(text: str, fallback_company: str = "", fallback_title: str = "") -> tuple[str, str]:
    lines = [_clean(line) for line in re.split(r"\n+", text or "") if _clean(line)]
    if not lines:
        return fallback_company, fallback_title

    safe_fallback_title = "" if _is_generic_link_text(fallback_title) else _clean(fallback_title)
    safe_fallback_company = "" if _is_generic_link_text(fallback_company) else _clean(fallback_company)
    if safe_fallback_company and safe_fallback_title:
        return safe_fallback_company, safe_fallback_title
    title = safe_fallback_title
    company = safe_fallback_company

    posted_idx = -1
    for idx, line in enumerate(lines[:80]):
        lower = line.lower()
        if lower.startswith("posted ") or lower.startswith("apply by") or lower.startswith("expires "):
            posted_idx = idx
            break

    if posted_idx > 0 and not _is_generic_link_text(lines[posted_idx - 1]):
        title = lines[posted_idx - 1]

    if posted_idx > 1:
        company_candidates = lines[max(0, posted_idx - 4) : posted_idx - 1]
        for candidate in company_candidates:
            lower = candidate.lower()
            if candidate == title:
                continue
            if lower in {"medical devices", "computer software", "internet", "financial services"}:
                continue
            if not lower.startswith(("posted", "apply by", "expires", "save")):
                company = candidate
                break

    if not company and title and title in lines:
        title_idx = lines.index(title)
        if title_idx >= 1:
            company = lines[title_idx - 1]
        if title_idx >= 2 and company.lower() in {"medical devices", "computer software", "internet", "financial services"}:
            company = lines[title_idx - 2]

    if not title:
        for idx, line in enumerate(lines[:50]):
            if line.lower() == "job description" and idx > 0:
                title = lines[max(0, idx - 1)]
                break

    return company or safe_fallback_company, title or safe_fallback_title


async def _fetch_with_cdp(candidates: list[CsvJob], cdp_url: str, delay_ms: int, checkpoint_path: Path | None = None) -> list[dict[str, Any]]:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise SystemExit("Playwright is not installed in this venv.") from exc

    recovered = {}
    if checkpoint_path and checkpoint_path.exists():
        try:
            recovered = {_canonical_handshake_url(row.get('url', '')): row
                for row in json.loads(checkpoint_path.read_text()).get('jobs', [])
                if row.get('ok') and row.get('jd_text', '').strip()}
        except (OSError, ValueError):
            pass
    if candidates and all(_canonical_handshake_url(job.url) in recovered for job in candidates):
        print(f"Reused {len(candidates)} saved Handshake descriptions; no browser fetch needed.")
        return [recovered[_canonical_handshake_url(job.url)] for job in candidates]

    fetched: list[dict[str, Any]] = []
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(cdp_url, timeout=20000)
        except Exception as exc:
            raise SystemExit(
                f"Could not attach to Chrome at {cdp_url}. "
                "Launch a signed-in Handshake browser with remote debugging first."
            ) from exc

        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await new_page_async(context, cdp_url)
        try:

            for idx, job in enumerate(candidates, start=1):
                cached = recovered.get(_canonical_handshake_url(job.url))
                if cached:
                    fetched.append(cached)
                    print(f"Reusing [{idx}/{len(candidates)}]: {job.company} | {job.role_title}")
                    continue
                result: dict[str, Any] = {
                    "company": job.company,
                    "role_title": job.role_title,
                    "url": job.url,
                    "ok": False,
                    "jd_text": "",
                    "error": "",
                }
                try:
                    print(f"Fetching [{idx}/{len(candidates)}]: {job.company} | {job.role_title}")
                    await page.goto(job.url, wait_until="domcontentloaded", timeout=45000)
                    await page.wait_for_timeout(delay_ms)
                    try:
                        await page.wait_for_load_state("networkidle", timeout=10000)
                    except Exception:
                        pass
                    await _expand_handshake_page(page)

                    page_title = await page.title()
                    body_text = await page.locator("body").inner_text(timeout=10000)
                    parsed_company, parsed_title = _parse_detail_metadata(body_text, job.company, job.role_title)
                    result["company"] = parsed_company or job.company
                    result["role_title"] = parsed_title or job.role_title
                    result["apply_flow"] = _detect_apply_flow(body_text)
                    blocker = _looks_like_blocker(body_text, parsed_title or job.role_title)
                    if blocker:
                        result["error"] = f"{blocker}; page_title={page_title!r}"
                    else:
                        result["ok"] = True
                        result["jd_text"] = _trim_jd_text(
                            body_text,
                            parsed_company or job.company,
                            parsed_title or job.role_title,
                        )
                        result["page_title"] = page_title
                except Exception as exc:
                    result["error"] = str(exc)
                fetched.append(result)
                if checkpoint_path:
                    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
                    temp = checkpoint_path.with_suffix(".tmp")
                    temp.write_text(json.dumps({"jobs": fetched}, indent=2))
                    temp.replace(checkpoint_path)

        finally:
            await page.close()

    return fetched


def _assign_ids(existing: pd.DataFrame, new_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    numeric_ids = pd.to_numeric(existing.get("id", pd.Series(dtype=str)), errors="coerce").dropna()
    next_id = int(numeric_ids.max()) + 1 if not numeric_ids.empty else 1
    for row in new_rows:
        row["id"] = str(next_id)
        next_id += 1
    return new_rows


def _write_raw_log(
    payload: dict[str, Any],
    exact_path: Path | None = None,
) -> Path:
    if exact_path is None:
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        path = LOGS_DIR / f"handshake_import_{stamp}.json"
    else:
        path = exact_path.expanduser().resolve(strict=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.tmp")
    temp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temp_path.replace(path)
    return path


def _handshake_health(
    *,
    candidate_count: int,
    fetch_ok_count: int,
    fetch_failed_count: int,
    scored: list[dict[str, Any]],
) -> dict[str, int | str]:
    scoring_errors = sum(
        1
        for row in scored
        if str(row.get("decision") or "").strip().casefold() == "error"
        or str(row.get("status") or "").strip().casefold() == "error"
    )
    processing_errors = max(0, fetch_ok_count - len(scored))
    error_count = fetch_failed_count + scoring_errors + processing_errors
    if candidate_count == 0 or error_count == 0:
        status = "completed"
    elif error_count >= candidate_count:
        status = "failed"
    else:
        status = "partial_failed"
    return {
        "status": status,
        "error_count": error_count,
        "fetch_error_count": fetch_failed_count,
        "scoring_error_count": scoring_errors,
        "processing_error_count": processing_errors,
    }


def _handshake_run_payload(
    *,
    args: argparse.Namespace,
    csv_path: Path,
    input_count: int,
    candidates: list[CsvJob],
    skipped: list[dict[str, str]],
    historical_seen_count: int,
    fetch_ok: list[CsvJob],
    fetch_failed: list[dict[str, Any]],
    scored: list[dict[str, Any]],
    accepted: list[dict[str, Any]],
    rejected: list[dict[str, Any]],
) -> dict[str, Any]:
    lane = normalize_discovery_lane(getattr(args, "lane", LANE_A))
    health = _handshake_health(
        candidate_count=len(candidates),
        fetch_ok_count=len(fetch_ok),
        fetch_failed_count=len(fetch_failed),
        scored=scored,
    )
    return {
        "schema": HANDSHAKE_RUN_ARTIFACT_SCHEMA,
        "version": HANDSHAKE_RUN_ARTIFACT_VERSION,
        "status": health["status"],
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "csv": "" if args.search_url else str(csv_path),
        "search_url": args.search_url or "",
        "source": SOURCE_TAG,
        "lane": lane,
        "query_terms": list(getattr(args, "query_terms", ()) or ()),
        "executed_search_urls": _search_urls(args.search_url, tuple(getattr(args, "query_terms", ()) or ()), args.max_pages) if args.search_url else [],
        "write": bool(args.write),
        "counts": {
            "input_rows": input_count,
            "deduped_candidates": len(candidates),
            "skipped_duplicates": _duplicate_count(skipped),
            "skipped_total": len(skipped),
            "historical_seen_urls": historical_seen_count,
            "title_prefilter_skipped": sum(
                1
                for item in skipped
                if str(item.get("reason") or "").startswith("title_prefilter:")
            ),
            "fetch_ok": len(fetch_ok),
            "fetch_failed": len(fetch_failed),
            "scored": len(scored),
            "accepted_min_score": len(accepted),
            "accepted_lane_gate": len(accepted),
            "rejected_or_below_min": len(rejected),
            "error_count": health["error_count"],
            "fetch_error_count": health["fetch_error_count"],
            "scoring_error_count": health["scoring_error_count"],
            "processing_error_count": health["processing_error_count"],
        },
        "skipped": skipped,
        "fetch_failed": fetch_failed,
        "scored": [
            {
                "company": row.get("company"),
                "role_title": row.get("role_title"),
                "fit_score": row.get("fit_score"),
                "status": row.get("status"),
                "decision": row.get("decision"),
                "category": row.get("category"),
                "lane": row.get("lane"),
                "start_timing": row.get("start_timing"),
                "application_deadline": row.get("application_deadline"),
                "deadline_lookup": row.get("deadline_lookup"),
                "e_verify_status": row.get("e_verify_status"),
                "eligibility_flags": row.get("eligibility_flags"),
                "rejection_reason": row.get("rejection_reason"),
                "url": row.get("url"),
                "queue_min_score": row.get("queue_min_score"),
                "notes": row.get("notes"),
                "fit_rationale": row.get("fit_rationale"),
            }
            for row in scored
        ],
        "accepted": [
            {
                "company": row.get("company"),
                "role_title": row.get("role_title"),
                "fit_score": row.get("fit_score"),
                "queue_min_score": row.get("queue_min_score"),
                "lane": row.get("lane"),
                "start_timing": row.get("start_timing"),
                "application_deadline": row.get("application_deadline"),
                "url": row.get("url"),
                "notes": row.get("notes"),
                "fit_rationale": row.get("fit_rationale"),
            }
            for row in accepted
        ],
    }


def _refresh_queue() -> None:
    from discovery.scripts.refresh_current_apply_queue import main as refresh_main

    result = refresh_main([])
    if result != 0:
        raise RuntimeError(f"Apply queue refresh exited with {result}")


def run(args: argparse.Namespace) -> int:
    lane = normalize_discovery_lane(getattr(args, "lane", LANE_A))
    csv_path = Path(args.csv).expanduser()
    if args.search_url:
        import asyncio

        csv_jobs = asyncio.run(
            _discover_search_with_cdp(
                args.search_url,
                args.cdp_url,
                args.delay_ms,
                args.max_pages,
                args.max_search_results,
                query_terms=tuple(getattr(args, "query_terms", ()) or ()),
                checkpoint_path=(Path(args.run_artifact).with_suffix(".cards.json") if getattr(args, "run_artifact", None) else LOGS_DIR / "handshake_latest_cards.json"),
            )
        )
    else:
        if not csv_path.exists():
            raise SystemExit(f"CSV not found: {csv_path}")
        csv_jobs = _load_csv(csv_path)

    df_existing = jobs.load_jobs()
    existing_urls, existing_tc = _existing_keys(df_existing)
    historical_urls = set() if args.ignore_handshake_history else _historical_seen_url_hashes()

    seen_urls: set[str] = set()
    candidates: list[CsvJob] = []
    skipped: list[dict[str, str]] = []
    consecutive_existing = 0
    for item in csv_jobs:
        url_key = _url_hash(item.url)
        title_key = _tc_hash(item.company, item.role_title)
        if url_key in existing_urls:
            skipped.append({"url": item.url, "company": item.company, "role_title": item.role_title, "reason": "duplicate_url"})
            consecutive_existing += 1
            if args.search_url and args.stop_after_existing and consecutive_existing >= args.stop_after_existing:
                print(f"Stopping search intake after {consecutive_existing} consecutive known job URL(s).")
                break
            continue
        if url_key in historical_urls:
            skipped.append({"url": item.url, "company": item.company, "role_title": item.role_title, "reason": "previously_seen_handshake"})
            consecutive_existing += 1
            if args.search_url and args.stop_after_existing and consecutive_existing >= args.stop_after_existing:
                print(f"Stopping search intake after {consecutive_existing} consecutive previously-seen Handshake job(s).")
                break
            continue
        if title_key in existing_tc:
            skipped.append({"url": item.url, "company": item.company, "role_title": item.role_title, "reason": "duplicate_company_title"})
            consecutive_existing += 1
            if args.search_url and args.stop_after_existing and consecutive_existing >= args.stop_after_existing:
                print(f"Stopping search intake after {consecutive_existing} consecutive known title/company match(es).")
                break
            continue
        if url_key in seen_urls:
            skipped.append({"url": item.url, "company": item.company, "role_title": item.role_title, "reason": "duplicate_in_csv"})
            continue
        if not args.no_title_prefilter and lane != LANE_C:
            prefilter_reason = _handshake_title_prefilter_reason(item, lane)
            if prefilter_reason:
                skipped.append(
                    {
                        "url": item.url,
                        "company": item.company,
                        "role_title": item.role_title,
                        "reason": f"title_prefilter:{prefilter_reason}",
                    }
                )
                seen_urls.add(url_key)
                consecutive_existing = 0
                continue
        consecutive_existing = 0
        seen_urls.add(url_key)
        candidates.append(item)

    if args.limit:
        candidates = candidates[: args.limit]

    source_label = "Handshake search links" if args.search_url else "CSV rows"
    print(f"{source_label}: {len(csv_jobs)}")
    print(f"New candidates after dedupe: {len(candidates)}")
    print(f"Skipped duplicates: {_duplicate_count(skipped)}")
    print(f"Skipped by title filter: {sum(str(x.get('reason', '')).startswith('title_prefilter:') for x in skipped)}")
    if not candidates:
        log_payload = _handshake_run_payload(
            args=args,
            csv_path=csv_path,
            input_count=len(csv_jobs),
            candidates=[],
            skipped=skipped,
            historical_seen_count=len(historical_urls),
            fetch_ok=[],
            fetch_failed=[],
            scored=[],
            accepted=[],
            rejected=[],
        )
        log_path = _write_raw_log(log_payload, getattr(args, "run_artifact", None))
        print(f"Log: {log_path}")
        return 0

    fetched: list[dict[str, Any]]
    if args.no_fetch:
        fetched = [
            {
                "company": item.company,
                "role_title": item.role_title,
                "url": item.url,
                "ok": True,
                "jd_text": f"{item.company}\n{item.role_title}\n\n{_source_notes(item, lane=lane)}",
                "apply_flow": item.apply_flow or "unknown",
                "warning": "no_fetch placeholder; not scoreable as a real JD",
            }
            for item in candidates
        ]
    else:
        import asyncio

        fetched = asyncio.run(_fetch_with_cdp(candidates, args.cdp_url, args.delay_ms, checkpoint_path=Path(args.run_artifact).with_suffix(".jds.json") if getattr(args, "run_artifact", None) else LOGS_DIR / "handshake_latest_jds.json"))

    fetched_by_url = {str(item.get("url") or ""): item for item in fetched}
    fetch_ok = [item for item in candidates if fetched_by_url.get(item.url, {}).get("ok")]
    fetch_failed = [fetched_by_url.get(item.url, {}) for item in candidates if not fetched_by_url.get(item.url, {}).get("ok")]

    rows_to_score = []
    for item in fetch_ok:
        fetched_item = fetched_by_url[item.url]
        rows_to_score.append(
            _candidate_dict(
                item,
                str(fetched_item.get("jd_text") or ""),
                company=str(fetched_item.get("company") or ""),
                role_title=str(fetched_item.get("role_title") or ""),
                apply_flow=str(fetched_item.get("apply_flow") or ""),
                lane=lane,
            )
        )

    scored: list[dict[str, Any]] = []
    if rows_to_score and not args.skip_score:
        scored = score_batch(rows_to_score, model=args.model, verbose=not args.quiet, max_workers=args.max_workers)
    else:
        scored = rows_to_score

    allowed_decisions = {"proceed"}
    if args.include_deprioritized:
        allowed_decisions.add("deprioritize")
    for row in scored:
        if lane == LANE_C:
            row["queue_min_score"] = None
        else:
            row["queue_min_score"] = min_apply_queue_score_for_row(
                str(row.get("source") or ""),
                str(row.get("notes") or ""),
                args.min_score,
            )

    if lane == LANE_C:
        accepted = [
            row for row in scored
            if str(row.get("status") or "").lower() == "review"
            and str(row.get("decision") or "").lower() == "proceed"
        ]
    else:
        accepted = [
            row for row in scored
            if str(row.get("status") or "").lower() == "queued"
            and str(row.get("decision") or "").lower() in allowed_decisions
            and pd.to_numeric(row.get("fit_score"), errors="coerce") >= row.get("queue_min_score", args.min_score)
        ]
    rejected = [row for row in scored if row not in accepted]

    log_payload = _handshake_run_payload(
        args=args,
        csv_path=csv_path,
        input_count=len(csv_jobs),
        candidates=candidates,
        skipped=skipped,
        historical_seen_count=len(historical_urls),
        fetch_ok=fetch_ok,
        fetch_failed=fetch_failed,
        scored=scored,
        accepted=accepted,
        rejected=rejected,
    )
    log_path = _write_raw_log(log_payload, getattr(args, "run_artifact", None))

    print(f"Fetched JDs: {len(fetch_ok)} ok, {len(fetch_failed)} failed")
    if fetch_failed:
        print("Fetch failures:")
        for item in fetch_failed[:8]:
            print(f"  - {item.get('company')} | {item.get('role_title')}: {item.get('error')}")

    if scored:
        print(f"Scored: {len(scored)}")
        if lane == LANE_C:
            print(f"Accepted by Lane C pay/shift gate: {len(accepted)}")
        else:
            print(f"Accepted using Handshake flow-aware min scores (fallback {args.min_score}): {len(accepted)}")
        print("Top scored:")
        for row in sorted(scored, key=lambda r: float(r.get("fit_score") or 0), reverse=True)[:8]:
            print(
                f"  [{row.get('fit_score')}] {row.get('company')} | {row.get('role_title')} | "
                f"{row.get('decision')} / {row.get('category')} | min={row.get('queue_min_score')}"
            )
        for row in sorted(accepted, key=lambda r: float(r.get("fit_score") or 0), reverse=True):
            print(f"  [{row.get('fit_score')}] {row.get('company')} | {row.get('role_title')}")

    print(f"Log: {log_path}")

    if not args.write:
        print("Dry run only. Re-run with --write to append accepted rows and refresh the queue.")
        return 0

    if not accepted:
        print("No accepted rows to write.")
        return 0

    accepted = _assign_ids(df_existing, accepted)
    df_new = pd.DataFrame(accepted, columns=jobs.COLUMNS)
    df_all = pd.concat([df_existing[jobs.COLUMNS], df_new], ignore_index=True)
    jobs.save_jobs(df_all)
    print(f"Wrote {len(accepted)} row(s) to discovery/jobs.xlsx")

    if not args.no_refresh_queue:
        _refresh_queue()
        print("Refreshed apps/Apply queues/current_apply_queue")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Import Handshake jobs into ResumeGenerator.")
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="Handshake CSV export path.")
    parser.add_argument(
        "--lane",
        choices=(LANE_A, LANE_B, LANE_C),
        default=LANE_A,
        help="Handshake discovery lane: A for explicit Spring 2027 internships, C for income-now roles.",
    )
    parser.add_argument(
        "--search-url",
        default="",
        help="Handshake search URL to discover newest jobs from. When set, --csv is ignored.",
    )
    parser.add_argument(
        "--default-search",
        action="store_true",
        help="Use the saved default Handshake source filter.",
    )
    parser.add_argument("--query-term", action="append", dest="query_terms", default=None, help="Native Handshake keyword query; repeat for separate searches.")
    parser.add_argument("--max-pages", type=int, default=1, help="Search result pages to inspect for --search-url.")
    parser.add_argument("--max-search-results", type=int, default=25, help="Cap search links collected before dedupe.")
    parser.add_argument(
        "--stop-after-existing",
        type=int,
        default=8,
        help="For --search-url, stop dedupe after this many consecutive already-known jobs.",
    )
    parser.add_argument("--cdp-url", default="http://127.0.0.1:9222", help="Chrome DevTools endpoint.")
    parser.add_argument("--limit", type=int, default=0, help="Limit candidates for smoke tests.")
    parser.add_argument("--delay-ms", type=int, default=2500, help="Wait after page load before extracting text.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Scoring model.")
    parser.add_argument("--max-workers", type=int, default=1, help="Scoring workers.")
    parser.add_argument("--min-score", type=float, default=5.9, help="Minimum score to write to queue lane.")
    parser.add_argument(
        "--include-deprioritized",
        action="store_true",
        help="Allow Deprioritize rows above --min-score; Reject rows still stay out.",
    )
    parser.add_argument("--skip-score", action="store_true", help="Fetch JDs but do not call the scorer.")
    parser.add_argument("--no-fetch", action="store_true", help="Parse/dedupe only with placeholder text.")
    parser.add_argument("--no-title-prefilter", action="store_true", help="Do not skip obvious non-fit Handshake titles before JD fetch.")
    parser.add_argument(
        "--ignore-handshake-history",
        action="store_true",
        help="Do not dedupe against prior Handshake import logs.",
    )
    parser.add_argument("--write", action="store_true", help="Append accepted rows to jobs.xlsx and refresh queue.")
    parser.add_argument("--no-refresh-queue", action="store_true", help="Do not refresh current_apply_queue after writing.")
    parser.add_argument(
        "--run-artifact",
        type=Path,
        default=None,
        help=(
            "Write the structured Handshake result to this exact JSON path. The "
            "Daily Engine sets this so zero-candidate runs remain run-scoped."
        ),
    )
    parser.add_argument("--quiet", action="store_true", help="Reduce scorer output.")
    args = parser.parse_args()
    if args.lane == LANE_B and args.default_search and not args.search_url:
        parser.error("Graduate lane requires a full-time saved-search URL; the internship default cannot be reused.")
    if args.default_search and not args.search_url:
        args.search_url = DEFAULT_SEARCH_URL
    if args.query_terms is None:
        args.query_terms = HANDSHAKE_QUERY_PACKS[args.lane] if args.default_search and args.lane == LANE_A else ()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())

# TODO — ResumeGenerator v1

Last reviewed: 2026-12-14. This file is the current work list; older run requests
below are historical and must not be triggered automatically.

## Current recruiting priorities

- [x] December 14 health pass: inspect both Git repositories, refresh remote
  status, save local recovery snapshots, and run relevant offline checks.
  Discovery: 189 tests passed. Outreach LinkedIn session checks: 39 passed.
- [ ] Checkpoint and push the reviewed discovery reliability and documentation
  changes. Keep resume/story work, private planning material and live outreach
  tracker changes out of the discovery commit.
- [ ] Run a discovery-only **weekly / seven-day catch-up** after health checks;
  last confirmed collection was December 10. Use Cursor scoring with no paid
  provider fallback, existing time bounds and checkpoints; no outreach or
  application submission is included.
- [ ] Before that run, freeze an exact dedupe baseline covering the current
  workbook, confirmed applications and earlier application/review artifacts.
  Match listing identity and company + exact role, not company alone. Preserve
  confirmed application history without inventing dates. Never reissue older
  recommendations as new.
- [ ] Search both **2027 MBA/graduate full-time roles** and **Spring/Winter
  company work in LA or genuinely US-remote**, alongside broad paid Handshake
  campus work. A co-op title alone neither qualifies nor disqualifies a role;
  read dates, hours, enrollment, location, pay and actual authorization terms.
- [ ] Review resulting JDs and resolve retrieval/system failures internally.
  Publish at most two candidate lists: ranked new application recommendations
  and roles requiring a specific answer from Akshat. Source gaps must remain
  visible in run health; a process exiting successfully is not proof of coverage.

## Discovery repairs — pending, not implemented by the health pass

- [ ] **LA startups:** fix the startup title gate that admits `Product Manager
  Intern` but rejects `Product Management Intern`, even with Spring 2027 in the
  title. Check relevant operations, growth and AI automation internship titles.
- [ ] Add Built In LA's internship/part-time and relevant functional feeds;
  current startup seeds only search product pages. Validate parsing and full-JD
  retrieval with source-level examined/rejected/failed counts.
- [ ] Validate YC LA jobs/company coverage; the December 10 pass kept zero YC
  candidates, which does not prove the source was adequately searched.
- [ ] Implement and live-validate Wellfound LA/US-remote collection. References
  in enrichment code are not an active collector. No active adapter existed in
  the December 10 source audit.
- [ ] Automatically reuse remaining JD/time capacity for deferred LinkedIn
  cards after all query lanes have run. Keep the shared cap; do not silently
  present budget-deferred cards as assessed or increase limits without review.
- [ ] Make JobSpy query timeouts propagate into source/parent health even when
  the wrapper exits zero. All three December 10 queries timed out.
- [ ] Fix Handshake missing-pay handling: paid/stipend evidence must not become
  an unpaid rejection solely because no hourly rate was parsed. Check actual
  student eligibility and actual mandatory commitments, not metadata alone.
- [ ] Keep 12twenty as an explicitly manual signed-in browser supplement until
  unattended access is validated; do not let login loops stall the other sources.
- [ ] Make known-application/history exclusions durable across all collectors
  and manual publications, not dependent on an operator remembering one artifact.

## Related work and Git follow-up

- [ ] Refresh the old Fall company universe and warm relationships for Spring
  before an outreach restart. Read current threads before deciding next actions.
  Company-learning briefs should follow companies actually targeted.
- [ ] Continue six-month strategy/prep planning in **Six-month job search plan**;
  this discovery chat does not launch that plan's research or outreach work.
- [ ] Review and checkpoint unrelated resume/story edits and private source
  material separately. Preserve local recovery copies and old generated outputs;
  never stage all pending files as a shortcut to a clean working tree.
- [ ] Review Outreach's legacy Fall launchers and live CSV/proof changes
  separately; no campaign or scheduled sends are activated by this health pass.

Detailed current checks and limits: [December 14 health record](docs/discovery_health_2026-12-14.json).

## Historical backlog — March 2026, not revalidated

The remaining sections are preserved for review. Their unchecked boxes are not
current execution instructions or proof that a feature is still missing.

---

## Pending runs

### Re-run (failed from prior sessions)
- [ ] StockX
- [ ] Walt Disney
- [ ] Nasdaq
- [ ] Novartis

### Batch score-only (March 24 dirs — existing .txt files, no full re-run needed)
- [ ] FlairX
- [ ] Galaxy
- [ ] Lincoln Electric
- [ ] MeeBoss
- [ ] Modisoft

---

## Pipeline / code

- [ ] **PM summary signal extraction review** — revisit Step 0 / summary-safe signal compression if PM summary qualifiers consistently miss important signals like cross-functional execution in generalist PM JDs
- [ ] **Consumer / market-research JD anti-monotony review** — Lasko-style PM runs can still feel over-diagnostic even when the score recovers; revisit action-vs-diagnostic balance and opener diversity for category-analysis / market-intelligence JDs when we do the deeper resume-tone pass
- [ ] **Dedup between pipeline/screenshot sources** — jobs added via screenshot scoring can duplicate pipeline-sourced rows; need a dedup pass keyed on (company, role_title) or URL
- [ ] **TikTok-specific scraper query** — add a query cluster targeting TikTok PM/APM roles in `scraper.py` QUERIES; update query count in docstring + discovery/README
- [ ] **Docx section gap formatting** — improve spacing between resume sections in the generated .docx output
- [ ] **`jobs.py` promote/generate loop** — automation of the promote → generate → mark-applied flow is built but not yet in cron

---

## Nice-to-have / longer term

- [ ] Score-only mode docs — document `score_only_app()` in `apps/README.md`
- [ ] Source taxonomy cleanup — "seeded" vs "manual" distinction is fuzzy; consider merging

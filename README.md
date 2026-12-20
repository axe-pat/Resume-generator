# ResumeGenerator v1

December 18 closeout: discovery now recognizes the explicit May-2027 engineering
degree requirement and Handshake campus jobs marked `Paid` without a numeric
rate. The original scoring and retrieval evidence is retained alongside reviewed
corrections; successful publication alone does not establish complete coverage.
An `Unsure` assessment now keeps saved-input review in a gap state instead of
letting the supervisor report a clean review completion.

Local recruiting workflow for discovering jobs, reviewing fit, generating application materials and tracking outcomes. The bounded discovery entrypoint below is under live verification; existing schedules are unchanged.

December 16 recovery: the bounded runner prevents Mac idle sleep while active and
persists the saved-JD scoring handoff after every LinkedIn state checkpoint.
After preserving a failed attempt's state, explicitly resume it with
`--window 7d --run-id <original-id> --resume --renew-budget --minutes 90`.
This grants a fresh bounded budget, reviews recovered descriptions first, and
reuses completed queries. Ordinary resume preserves its original deadline.
Idle-sleep prevention does not override lid closure, forced sleep or power loss.

Start with the [current TODO and run checklist](TODO.md), reviewed December 14,
and the [project/Git health record](docs/discovery_health_2026-12-14.json).
The next collection is a seven-day catch-up for 2027 full-time and LA/remote
Spring roles, deduplicated against known applications and earlier reviewed lists.
YC/Built In LA coverage repairs and an active Wellfound collector remain pending.
Six-month strategy and private planning context stay in the separate planning
chat; this checklist covers discovery execution and repository health.

Daily discovery can bridge a collection gap with
`venv/bin/python discovery/scripts/run_bounded_discovery.py --window 24h --lookback-hours 48 --run-id <id>`.
This keeps the daily query pack and 30-minute budget. LinkedIn/JobSpy use the
48-hour recency; Handshake widens newest-first intake because it lacks a reliable
native 48-hour filter. See [discovery details](discovery/README.md).

---

## How it works

The diagram below describes legacy entrypoints and schedule intentions; it does
not certify that cron or LaunchAgents are currently active. The manually
triggered bounded runner is `discovery/scripts/run_bounded_discovery.py`, with
`--window 7d` for a weekly pull and repeatable `--exclude-artifact` inputs for
earlier reviewed listings. Collection alone does not finish the JD/eligibility
review. Discovery scoring currently defaults to Cursor; do not infer a paid
Haiku call from historical model names or the legacy diagram.

```
discovery/auto/pipeline.py   (cron: every 3h)
  ↓  scrapes LinkedIn/Indeed via 9 keyword queries
  ↓  pre-filters obvious non-PM roles (no API call)
  ↓  scores with Claude Haiku, writes to jobs.xlsx

discovery/auto/score_screenshots.py   (manual, as needed)
  ↓  LinkedIn screenshot PDFs → vision extract → JobSpy JD fetch → score
  ↓  catches top-tier jobs that bypass automated keyword queries
  ↓  appends to jobs.xlsx with source=screenshot

jobs.py pipeline              (cron: every 12h)
  ↓  promotes top-scored jobs → creates apps/<Company>/ dirs
  ↓  runs run_app.py for each → resume output by default
     (CLs are opt-in with --with-cl or run_app.py --cl-only)
  ↓  writes folder_path + status=generated back to jobs.xlsx

apply_assist/                 (supervised, manual trigger)
  ↓  turns a selected queue item into an auditable application task packet
  ↓  can call rtrvr.ai to fill/upload/paste while stopping before final submit

You                           (every ~12h)
  ↓  open apps/<Company>/ dirs, review resume, generate CL only if needed
  ↓  transition_application.py archives artifacts, then marks applied/closed
```

---

## Status lifecycle

```
new → queued → promoted → generated → applied
               (auto)     (auto)      (manual)

Terminal (automation never touches): applied, rejected, skip, skipped
```

---

## File structure

```
ResumeGenerator v1/
│
├── jobs.py                     Pipeline manager (promote, generate, list, sort, archive, sync)
├── run_app.py                  Single-application orchestrator (strategy + resume + CL)
├── logs/                       run_app.py output logs (run_app_<Company>_YYYYMMDD_HHMMSS.txt)
│
├── discovery/
│   ├── jobs.xlsx               Master job tracker (source of truth)
│   ├── blocklist.txt           Companies to skip at promotion time (fnmatch wildcards OK)
│   └── auto/
│       ├── pipeline.py         Scrape → score → sort → fully format xlsx
│       ├── scraper.py          JobSpy wrapper (9 query clusters, LinkedIn + Indeed)
│       ├── scorer.py           Claude Haiku fit scorer with pre-filters
│       ├── scorer_prompt.md    Scoring rubric and 25-pt breakdown
│       ├── score_screenshots.py LinkedIn PDF screenshots → vision extract → score
│       ├── seed_from_csv.py    One-time import of LinkedIn CSV exports
│       └── logs/               Per-run digest files
│
├── apps/                       One directory per application
│   └── <Company>/
│       ├── jd.txt              Job description (written by jobs.py promote)
│       ├── intel.txt           Optional context (referral notes, insider info)
│       ├── strategy.json       Positioning brief (generated by run_app.py)
│       ├── resume_YYYY-MM-DD.txt
│       ├── resume_YYYY-MM-DD.docx  ← generated by default (use --no-docx to skip)
│       ├── cl_YYYY-MM-DD.txt
│       ├── cl_YYYY-MM-DD.json
│       └── cl_YYYY-MM-DD.docx      ← generated by default (use --no-docx to skip)
│
│   └── runs/                   Dated discovery exports with report + accepted JD folders
│
├── apply_assist/               Supervised apply execution layer
│   ├── build_apply_task.py     Builds rtrvr task packets from current_apply_queue
│   ├── rtrvr_apply_runner.py   Dry-runs or live-calls rtrvr; stops before submit
│   ├── profile_answers.template.json
│   ├── tasks/                  Generated task packets
│   └── results/                Dry-run payloads and live rtrvr responses
│
├── shared/
│   ├── strategy.py             Shared Step 0 strategy generator
│   ├── llm_provider.py          Anthropic/Cursor execution boundary, stage routing, telemetry
│   ├── job_eligibility.py      Shared no-AI pre-filters reused by discovery + manual app-dir generation
│   ├── queue_preflight.py      Pure pass/warn/block checks for missing, truncated, duplicate, or mismatched JD inputs
│   ├── generation_routing.py   Metadata-owned professional/Lane C boundary plus fail-closed Lane C adapter registry
│   ├── resume_artifacts.py     Observed one-page PDF + canonical-text release gate
│   ├── resume_fill.py          Bbox geometry, v2 release floor, and bounded adaptive-fill planner
│   ├── claim_spine.py          Inert claim-spine schema + deterministic incumbent/challenger non-regression decisions
│   └── prompts/
│       └── step0_strategy.txt
│
├── resume/freeform/
│   ├── freeform_runner.py      Resume pipeline (Pass 0–4 + QC + docx; --track pm|nonpm)
│   └── prompts/
│       ├── freeform_master_v2.txt       PM track (default)
│       ├── freeform_master_nonpm.txt    Non-PM track (strategy/bizops/commercial/research/AI-automation/client/ops + optional Projects & Consulting)
│       ├── freeform_voice_rewrite.txt
│       ├── freeform_scorer.txt
│       └── freeform_targeted_swap.txt   Pass 4 fix loop
│
├── cover_letters/
│   ├── cl_pipeline.py          CL pipeline (Steps 0–3 + QC + optional docx)
│   ├── cl_docx.py              Generates clean .docx CL ([Company] Product Team / Best, Akshat)
│   └── prompts/
│       ├── step2_cl_generation.txt
│       └── step3_cl_qc.txt
│
└── profile/
    └── profile.md              Akshat's experience, skills, and background (scorer input)
```

### Resume page-fill status

Legacy output remains unchanged. V2 validates an actual one-page PDF, canonical
text parity, and observed Poppler word geometry before publishing artifacts. A
v2 page below the calibrated 93% usable-height floor is blocked rather than padded
or rewritten. In the default resume-only `jobs.py generate` path, a true underfill
automatically gets exactly one second attempt with an admitted 11th distinct
Experience proof. Generic failures and resume-plus-cover-letter runs do not retry.
Set `RESUME_V2_BULLET_BUDGET=11` only when deliberately taking manual control;
optionally set `RESUME_V2_ADD_COMPANY` to a profile company with slot headroom.
The closed bank, marginal-value gate, profile bounds, unique-story-family checks,
and one shared per-job timeout still apply. Skills, Community, and Interests are
never used as filler. See
`docs/resume_generator_reviews/PAGE_FILL_ADAPTIVE_CONTRACT_REVIEW_2026-09-03.md`
and its adjacent JSON calibration data for the observed geometry contract.

### Resume role differentiation

V2 separates stable page architecture from JD-specific evidence selection.
Profiles continue to own headings, titles, company visibility, bullet budgets,
Skills, and the closed reviewed wording bank. A deterministic evidence mandate
inside the resolved profile owns the role-native summary slate and required
story-family mix. This prevents broad profiles such as enterprise leadership
from collapsing corporate strategy, general management, research, and BizOps
roles onto the same generic resume. The selected mandate and its story-family
requirements are persisted in selection notes and validated as release blockers.

### LLM provider routing

Discovery job-fit scoring now defaults to **Cursor Auto**, reusing the existing
Cursor adapter, isolated text-only execution, exact-response cache and telemetry.
This applies to LinkedIn saved-JD review, the standard and startup discovery
pipelines and `review_backlog_semantics.py`. There is no automatic paid API fallback. Authenticate
the installed CLI with `~/.local/bin/agent login` before running discovery.
`DISCOVERY_LLM_PROVIDER=anthropic` explicitly restores Haiku discovery scoring;
the legacy model constant and resume/cover-letter provider defaults are unchanged.
Cursor plan allowances still apply; included access is not a guarantee of unlimited
usage. No account billing settings are changed by this code.

Application generation can run through the incumbent Anthropic API or the local
Cursor Agent CLI. Anthropic remains the default, so installing the adapter does
not change existing runs. `--provider cursor --cursor-routing hybrid` sends basic
analysis stages (strategy, resume scoring, and CL analysis/QC) to Cursor Auto and
hard semantic or generative stages (one-call summary selection, variant selection,
voice/fix/expansion, and CL drafting) to non-Fast `cursor-grok-4.6-high`.
Rubric scoring stays on Auto because it is structured,
substantially faster, and now resumes safely from the exact call cache. Unknown
future AI stages default to Grok rather than
silently receiving the cheaper model. `auto` and `grok` can be forced for
canaries with `--cursor-routing auto|grok`.

Cursor calls run in an empty temporary workspace with Ask mode and sandboxing.
They receive prompts over stdin, cannot modify the repository, and never fall
back to Anthropic on failure. Non-sensitive per-call metadata is appended to
`logs/llm_calls.jsonl`; prompts and provider secrets are not logged. The CLI uses
the signed-in Cursor plan, so there is no per-call API charge while included plan
usage remains. Keep Cursor on-demand spending disabled if a hard cash ceiling is
required.

Successful Cursor responses are cached by exact prompt, model, stage, and schema.
A transient process retry therefore resumes at the first unfinished call. When a
v2 score identifies weak slots, the one bounded retry freezes every passing
variant, summary, and Fluo choice. It reopens only failed slots and uses a compact
incumbent-versus-challenger comparison with critical vetoes and Pareto
non-regression; unchanged bullets are never rescored on a noisy second pass.

Every successful Cursor response is also cached locally by the exact prompt,
model, stage label, token ceiling, and cache-schema version. A restarted run
therefore resumes at the first previously unsuccessful call instead of consuming
the completed calls again. Cached response bodies live under the git-ignored
`logs/cursor_response_cache/` directory with owner-only permissions. Set
`RESUME_CURSOR_CACHE_MODE=off` to bypass and disable writes, or `refresh` to
ignore existing entries while replacing them with fresh successful responses.

One-time setup:

```bash
curl https://cursor.com/install -fsS | bash
~/.local/bin/agent login
~/.local/bin/agent status
```

---

## Running manually

### Discovery — pipeline

```bash
# Standard run (scrape last 24h, score, write xlsx)
python discovery/auto/pipeline.py

# Widen scrape window (e.g. after a gap)
python discovery/auto/pipeline.py --hours-old 48

# Re-score any unscored rows already in xlsx (status=new, no fit_score)
python discovery/auto/pipeline.py --skip-scrape

# Dry run — scrape and score but don't write
python discovery/auto/pipeline.py --dry-run

# Override results per query (default: 100 for 24h runs)
python discovery/auto/pipeline.py --results 200

# Use a different model (default: claude-haiku-4-5-20251001)
python discovery/auto/pipeline.py --model claude-sonnet-4-6

# Suppress per-job output
python discovery/auto/pipeline.py --quiet
```

### Discovery — screenshot scoring

```bash
# Score PDFs in discovery/manual/ (default)
python discovery/auto/score_screenshots.py

# Different directory
python discovery/auto/score_screenshots.py --dir path/to/screenshots

# Dry run — don't write to xlsx
python discovery/auto/score_screenshots.py --dry-run

# Widen JD search window (default: 168h = 7 days)
python discovery/auto/score_screenshots.py --hours-old 336

# Skip JobSpy JD fetch — score on title+company only (fast, lower confidence)
python discovery/auto/score_screenshots.py --no-jd-fetch
```

### JD fetch / retry (for missing JDs in xlsx)

```bash
# Retry all screenshot rows with no JD
python discovery/auto/jd_fetch.py

# Specific row IDs
python discovery/auto/jd_fetch.py --id 1540,1541,1543

# After manually pasting JDs
python discovery/auto/jd_fetch.py --rescore-pastes
```

⚠️  **Run score_screenshots.py and jd_fetch.py from your Mac terminal, not the Cowork VM.**
The Cowork VM routes traffic through an ephemeral MITM proxy (Coworkd MITM CA) that presents a
self-signed certificate, causing `CERTIFICATE_VERIFY_FAILED` errors.

> **jobs.py workaround (2026-03-21):** `jobs.py` now auto-detects the VM environment
> (`/sessions` exists + `HTTPS_PROXY` set) and patches the `anthropic` httpx transport to
> skip SSL verification, so the application pipeline *can* run unattended from the Cowork
> scheduled task.  `score_screenshots.py` does **not** have this patch and still requires the
> Mac terminal.

### Application pipeline

```bash
# See what's queued (top 20 by fit score)
python jobs.py list --status queued --top 20

# See promoted (generated, waiting to apply)
python jobs.py list --status generated

# Promote specific jobs and generate immediately
python jobs.py promote --id 42,47
python jobs.py generate --all-promoted

# Batch-generate for every apps/ dir that has a jd.txt (skips already-generated)
# Dirs without an xlsx row get a new row auto-created (id, company, folder_path,
# status=generated, jd_text, role_title from strategy.json if available)
python jobs.py generate --all-apps
python jobs.py generate --all-apps --force        # rerun even if resume already exists
python jobs.py generate --all-apps --parallel 3   # 3 jobs at once
python jobs.py generate --companies Flexera,Lennox,Risepoint --parallel 3
python jobs.py generate --companies Flexera,Lennox --with-cl --parallel 2
python jobs.py generate --companies Flexera,Lennox --no-docx   # skip docx for debug/test runs

# Included-plan generation: Auto for basic work, standard Grok 4.6 for hard work.
# --no-smart-cost keeps the full quality pass set now that API spend is not the limiter.
python jobs.py generate --queue --provider cursor --cursor-routing hybrid --no-smart-cost

# jobs.py generate is resume-only by default. CLs are generated only when asked:
python jobs.py generate --queue --with-cl
python run_app.py Stripe --cl-only

# Budget mode skips resume rewrite for lower-fit batch jobs:
python jobs.py generate --queue --budget-mode

# Timeout: default 2400s (40 min). Raise for slow API runs:
python jobs.py generate --all-apps --timeout 3600

# Generate for a single company (will recreate app dir from xlsx if dir is missing)
python jobs.py generate --company Stripe

# Generate for a hand-picked list of companies
python jobs.py generate --companies Stripe,Flexera,Lennox --parallel 3
python jobs.py generate --companies Stripe,Flexera --with-cl --parallel 2

# Full pipeline in one shot (same as what the cron does; resume-only by default)
python jobs.py pipeline --min-score 8.0 --top 10
python jobs.py pipeline --min-score 8.0 --top 10 --with-cl

# Run a single application manually
python run_app.py Stripe
python run_app.py Stripe --resume-only
python run_app.py Stripe --cl-only
python run_app.py Stripe                     # also produces .docx by default
python run_app.py Stripe --no-docx          # skip .docx for debug/test runs
python run_app.py Stripe --no-strategy       # skip strategy step
python run_app.py Stripe --no-rewrite --no-score --no-qc  # fast mode ~$0.08
python run_app.py Stripe --score-only        # re-score existing resume txt, rename docx
python run_app.py Stripe --docx-only         # regenerate docx from latest resume_*.txt with no AI
python run_app.py Stripe --no-smart-cost     # disable fit-score-based model/pass downgrades
python run_app.py Stripe --resume-only --provider cursor --cursor-routing hybrid --no-smart-cost

# Non-PM resume track (Strategy / Consulting / S&O / PgM / RevOps)
python run_app.py McKinsey --track nonpm     # uses freeform_master_nonpm.txt
python run_app.py McKinsey --track nonpm --resume-only

# Preview, then archive and mark a reviewed application as applied
venv/bin/python discovery/scripts/transition_application.py \
  --id 42 --status applied --dry-run --json
venv/bin/python discovery/scripts/transition_application.py \
  --id 42 --status applied --confirm "APPLY 42" --json

# Backfill "generated resume = applied" from a reviewed manifest (dry run; add --apply to write)
venv/bin/python discovery/scripts/backfill_applied_from_resumes.py --manifest <manifest.json>

# Close a live queue role without applying
venv/bin/python discovery/scripts/transition_application.py \
  --id 55 --status not-applied --confirm "CLOSE 55" --json

# Re-sort and re-apply full xlsx formatting without changing any data
python jobs.py sort

# Scan apps/ dirs and backfill folder_path in xlsx
python jobs.py sync

# Monthly cleanup
python jobs.py archive --older-than 60
```

### Apply Assist — rtrvr no-submit runner

Apply Assist is a supervised execution layer. It does not discover or score jobs,
and it does not submit applications. It builds a reviewable task packet and can
ask rtrvr.ai to fill the application up to the final review screen.

```bash
# Build a task packet from the top live-queue item
python apply_assist/build_apply_task.py --rank 1

# Dry-run the exact rtrvr payload, no API call
python apply_assist/rtrvr_apply_runner.py apply_assist/tasks/TASK.json

# Live run via rtrvr MCP, still stopping before final submit
python apply_assist/rtrvr_apply_runner.py apply_assist/tasks/TASK.json --live --mode mcp
```

Live file uploads require `resume.file_url` in the task packet. Local resume
paths are recorded for review but are not sent as rtrvr file inputs.

---

## jobs.xlsx protection

Every `save_jobs()` call automatically creates `jobs.xlsx.bak` before writing. If another agent or process corrupts the file's formatting or view, restore with:

```bash
cp "discovery/jobs.xlsx.bak" "discovery/jobs.xlsx"
```

The `.bak` file reflects the state immediately before the most recent programmatic write. For additional protection against accidental edits, you can use Excel's **Review → Protect Workbook** feature after a clean write — though this also blocks the cron from writing until you unprotect it.

---

## Source taxonomy

The `source` column in jobs.xlsx distinguishes how each job entered the tracker:

| source       | meaning                                                              |
|--------------|----------------------------------------------------------------------|
| `linkedin`   | Found by automated pipeline scraper (LinkedIn)                       |
| `indeed`     | Found by automated pipeline scraper (Indeed)                         |
| `screenshot` | Extracted from LinkedIn screenshot PDF via score_screenshots.py      |
| `seeded`     | Pre-seeded historical jobs (applied before this system was built)    |
| `manual`     | Manually added rows (direct input into xlsx)                         |

Deduplication runs automatically between pipeline and screenshot sources. There is no cross-dedup between `seeded` and live sources (no risk — seeded jobs have already been applied to).

---

## Blocklist

`discovery/blocklist.txt` — one company name per line. Supports `fnmatch` wildcards (case-insensitive).

```
TikTok
Nvidia
IBM
# *staffing*       ← commented lines are ignored
# tik*             ← wildcards supported
```

Blocklisted companies are:
- **Skipped at promotion time** — `jobs.py promote` and `jobs.py pipeline` filter them out before applying `--top N`, so you always get N real candidates
- **Visually flagged in xlsx** — rows appear greyed out with strikethrough at the bottom of their status group
- **Not deleted from xlsx** — they stay in the tracker so dedup still works

To add a company mid-session: edit `discovery/blocklist.txt` directly, then run `python jobs.py sort` to refresh the xlsx view.

---

## Cost reference

| Stage              | Model       | Cost/job  |
|--------------------|-------------|-----------|
| Discovery scoring  | Haiku       | ~$0.002   |
| Strategy (Step 0)  | Haiku by default under smart-cost | ~$0.01-$0.04 |
| Resume Pass 1      | Sonnet      | ~$0.06    |
| Resume Pass 2      | Sonnet      | ~$0.04    |
| Resume Pass 3      | Haiku by default; Sonnet for premium scored jobs | ~$0.005-$0.02 |
| CL generation      | Sonnet      | ~$0.05    |
| CL QC              | Haiku       | ~$0.002-$0.004 |
| **Full pipeline**  |             | **varies by fit-score tier** |

Fast mode flags: `--no-rewrite --no-score --no-qc` → ~$0.12/job
Default batch generation is resume-only, saving roughly `$0.05/job` by
deferring CL generation until an ATS actually asks for one. For a 50-job batch,
that is about `$2.50-$2.70` saved before other smart-cost reductions.

The pipeline prints a cost estimate before each scoring run so you can abort if the batch is unexpectedly large.

The dollar figures above describe the Anthropic incumbent. Cursor-provider runs
consume Cursor plan usage instead of Anthropic API credits. The adapter records
model/call counts but the CLI does not currently expose token usage in its final
JSON result.

### Smart-cost policy

`run_app.py` now reads `fit_score=` from `apps/<Company>/intel.txt` and uses that to decide how much model spend is justified for that job.

- `fit_score >= 8.5` → premium full mode: keep the full quality path and keep resume scoring on the main model.
- `7.8 <= fit_score < 8.5` → full mode: keep strategy, rewrite, scoring, fix loop, CL QC, and QC-13 trim available, but run strategy and scoring on Haiku by default.
- `7.0 <= fit_score < 7.8` → balanced mode: keep core generation, but downgrade strategy and resume scoring to Haiku; skip Pass 4 targeted fixes and CL QC.
- `fit_score < 7.0` → lean mode: skip rewrite, resume scoring, fix loop, CL QC, and QC-13 trim. Core resume generation still runs; CL generation is opt-in. A cheap title router keeps Haiku strategy enabled for likely non-PM roles so strategy/ops/research resumes can still use the non-PM track.

Batch `--budget-mode` adds one more cut: for lower-fit jobs, it skips resume
Pass 2 rewrite for jobs below the full-quality cutoff (`fit_score < 7.8`), even
when the normal smart-cost policy would otherwise keep it.
The current apply queue's `generate_command.sh` uses `--resume-only --budget-mode`
by default.

This is meant to preserve quality where job relevance is high while cutting spend on lower-fit applications. Use `--no-smart-cost` if you want to force the old all-on behavior.

---

## Cron schedule

| Task          | Schedule     | Script                              |
|---------------|--------------|-------------------------------------|
| Discovery     | every 3h     | `discovery/auto/pipeline.py`        |
| Generation    | every 12h    | `jobs.py pipeline --min-score 8.0`  |
| Archive       | 1st of month | `jobs.py archive --older-than 60`   |

Managed via Claude Cowork scheduled tasks.

---

## xlsx schema

`discovery/jobs.xlsx` — sheet: `Jobs`

| Column        | Set by             | Notes                                          |
|---------------|--------------------|------------------------------------------------|
| id            | pipeline.py        | Auto-incrementing int                          |
| date_found    | pipeline.py        | Date this row was added to jobs.xlsx           |
| date_posted   | scraper            | Date the job was originally posted (from JobSpy); blank for seeded/manual rows |
| company       | scraper            | Aggregator names resolved to real employer     |
| role_title    | scraper            |                                                |
| role_type     | scorer             | PM / Strategy / Ops / TPM / Solutions / Other |
| location      | scraper            |                                                |
| url           | scraper            | Canonical ATS URL preferred over redirect      |
| url_hash      | pipeline.py        | MD5 of canonical URL (primary dedup key)       |
| source        | scraper/script     | linkedin / indeed / screenshot / seeded        |
| fit_score     | scorer             | 0–10                                           |
| fit_rationale | scorer             | [Decision \| Category] one-sentence explanation |
| status        | lifecycle          | new→queued→promoted→generated→applied          |
| date_applied  | manual             |                                                |
| folder_path   | jobs.py            | Absolute path to apps/<Company>/               |
| resume_run    | jobs.py            | Resume-generation run tag                      |
| jd_text       | scraper            | Full JD text                                   |
| notes         | manual/script      | Human-readable notes only                       |
| lane          | discovery          | A = Fall 2026 internship, B = 2027 full-time, C = income-now |
| deadline      | discovery          | Application deadline when stated                |
| deadline_source | discovery        | Provenance for `deadline`                        |
| everify_status | discovery         | E-Verify lookup/status signal                    |
| sponsorship_flag | discovery      | Sponsorship constraint signal                    |
| classification | discovery/scorer | keep / reject / unsure                           |
| reject_reason | discovery/scorer  | Structured reason for reject/unsure review       |

---

## Scraper query clusters

9 clusters covering all target role types. Each runs on LinkedIn + Indeed every scheduled run.

| id                   | search_term                          | role_type |
|----------------------|--------------------------------------|-----------|
| pm_intern            | Product Manager Intern               | PM        |
| product_ops_intern   | Product Operations Intern            | Ops       |
| growth_intern        | Growth Product Intern                | Ops       |
| strategy_intern      | Strategy Intern MBA                  | Strategy  |
| bizops_intern        | Business Operations Intern           | Ops       |
| tpm_intern           | Program Manager Intern               | TPM       |
| product_owner_intern | Product Owner Intern                 | PM        |
| apm_intern           | Associate Product Manager Intern     | PM        |
| ai_pm_intern         | AI Product Manager Intern            | PM        |

Results per query scale with lookback: 50 (≤6h) / 100 (≤30h) / 150 (>30h).

---

## Scorer pre-filters (no API call)

Three pre-filters run before any Claude API call, saving tokens on obvious rejects:

1. **Role-type mismatch** — checks `role_title` for non-PM domains: pharmacy/medical, architecture/construction, trades, non-PM engineering disciplines (electrical, mechanical, firmware, etc.), accounting, legal, logistics/warehouse, HR. Only fires on unambiguous titles — grey areas like "Supply Chain PM" pass through.

2. **Immigration hard reject** — checks JD text for US-citizen-only, security clearance required, explicit CPT/OPT rejection. "No visa sponsorship" alone is NOT a hard reject (usually means no future H-1B, doesn't affect CPT/OPT internships).

3. **Full-time hire level mismatch** — rejects if no internship signal in title/JD and 4+ years experience is explicitly required.

---

## Rate limiting notes

Scoring runs at 2 parallel workers to stay under the 50K tokens/minute org limit (~1,800 tokens/job). On rate-limit hits (429), the scorer backs off exponentially: 60s → 120s → 240s → 480s, then retries (up to 5 attempts).

Do not run multiple pipeline instances simultaneously.
# Bounded discovery entrypoint (November 13)

November 16 daily completion: daily searches reach graduate, Spring and MBA lanes
in their first three slots, with per-query time shares and four-JD admission caps.
Generic undated roles remain in the card audit for later review. Before collection,
the combined runner verifies actual browser attachment; recovery uses the existing
profile/ownership guard. Inbox reconciliation and rotating three-profile checks
have separate budgets, and each completed profile batch is saved. The complete
combined command shares a 30-minute daily or 90-minute weekly wall-clock budget.
Its planner uses `--current-hiring-only`: closed, Fall-2026 and older-than-30-day
openings no longer add current-hiring credit; company/relationship fit remains.
The preview explicitly reports collection gaps even when planning succeeds.
Its learning briefs render sourced company facts, business models, fit hypotheses,
people/skills to investigate and contribution ideas. The internal live inbox
artifact is attached automatically, with per-thread sender and capture confidence.

Run from this project directory with `venv/bin/python discovery/scripts/run_bounded_discovery.py --window 7d --run-id <unique-id>`
for a 90-minute weekly ceiling, or `--window 24h` for a 30-minute daily ceiling.
Use the same ID with `--resume` to skip successful unchanged stages and retain
individual review results. `--saved-only` publishes available saved inputs without
source/model calls. Results and stage logs are in `discovery/auto/checkpoints/<id>/`.
Exit 2 with `finished_with_gaps` means publication succeeded with incomplete coverage;
it does not claim all JDs were reviewed. Exit 75 means another bounded run holds the lock.
This is an explicit CLI entrypoint; recurring schedules have not been replaced.
The complete live 90-minute run has not yet been verified after this change.



November 15 completion repair: saved-JD review accepts `--input`, `--since`,
`--limit`, and `--minutes` (default 8). The scoring deadline now reaches every
request; bounded scoring disables nested SDK retries while retaining the existing
model and outer retry policy. A successful review command exits zero regardless
of the number of new tracker rows. Post-score reports exclude skipped, applied,
held, or closed tracker rows from selected applications. MBA leadership associate
programs with product/strategy rotations and MBA internship programs with explicit
strategy placements are recognized from their JDs.

The November 15 [completed saved-results shortlist](discovery/source_validation/20261115-weekly-application-list.md) records three newly queued roles and explicit holds/access gaps. The coverage audit also rechecks deterministic rejections locally and recognizes documented direct JD reviews, avoiding paid-review queues for already reviewed decisions. Completion exits nonzero if scoring still contains errors or budget-exhausted rows.

`discovery/scripts/review_backlog_semantics.py` reviews a frozen backlog JD packet with the existing Haiku model, short request limits, two workers and per-result checkpoints. It requires authorization to transfer the candidate profile/JDs. Outputs are evidence-based apply/hold/skip assessments; it does not write the tracker or relax canonical eligibility gates.

## November 15 discovery closeout and batch-flow repair

The [current run closeout](discovery/source_validation/backlog-recovery/closeout.md)
accounts for all 844 baseline pending records, including seven retrieval gaps.
It distinguishes current-search timing deferrals from unattempted collection.

The bounded entrypoint now collects and completes JDs one admitted page at a time.
`run_linkedin_streamed.py` checkpoints each query/batch; `review_run_discovery.py`
uses only exact artifacts from the same run. `--legacy-linkedin` retains the prior
path for explicit comparison. 12twenty requires `--include-twelvetwenty`.
A small live pilot completed 50 cards / six admitted candidates / six saved JDs
in 141 seconds. 115 relevant checks pass. This does not validate a full new weekly
run; automatic scoring is currently blocked by insufficient Anthropic credits.
Existing recurring schedules have not been changed.

## Combined recruiting preview (November 15)

`venv/bin/python discovery/scripts/run_recruiting_daily.py --run-id <id>` builds
a review-only preview from saved jobs and the existing Outreach company queue.
Use `--collect --window 24h` to run bounded discovery first; `--window 7d` selects
the weekly window. The same run ID links stage logs and preview artifacts.
`--warm-context <snapshot.json>` explicitly adds dated historical conversation
evidence alongside the default live check. This command never enables message sends.

The combined daily command now reconciles live LinkedIn messages and pending
connection statuses before company selection, with a shared three-minute budget.
Reading is an internal prerequisite rather than a user task in the preview.
Coverage limits and failures stay in `relationship-sync.json`; a failed sync
produces `preview_needs_live_sync`, not a claim of current conversation state.
`--offline-preview` explicitly uses saved state without a live check. This does
not activate a recurring schedule or continuous inbox watcher.

The existing nightly orchestrator accepts opt-in `--bounded-discovery`, preserves
source skip flags, and receives an exact action-queue/source-metrics manifest from
the bounded controller. Its job import now selects `spring_ft_2027`. No recurring
schedule or send setting was activated by this implementation. The complete
integrated live sending path remains unvalidated; company facts and message
quality gates must be checked before activation.

Git maintenance: runtime previews, temporary captures and tracker recovery copies stay local. Scheduler contract tests isolate their state and browser lifecycle.

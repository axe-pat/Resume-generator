# Discovery coverage repair — November 4, 2026

The seven-role shortlist did not establish complete discovery coverage.
The audit found lasting workflow defects and failures specific to this run.

## Lasting defects corrected

- Weekly JobSpy previously used only 12 of 47 full-time query families. Weekly
  LinkedIn and JobSpy now use the full canonical catalog.
- Known target titles without graduation wording stopped before JD retrieval.
  They now proceed to requirement review using the canonical role families.
- Old machine rejections survived replay after the rules changed. Scoring,
  cache checks, and offline replay now recompute the current rules.
- A 401(k) benefits date was mistaken for an employment start date. Benefits
  context is excluded from the pre-graduation start-date check.
- Query failures could coexist with a successful parent run. Query health now
  travels with the exact raw artifact; partial runs are marked incomplete.
- The default ten-candidate score limit is removed for eligible survivors.
- Latest-file reports omitted partial batches. The coverage ledger merges every
  saved batch, reuses JDs by posting ID, and records every listing's outcome.
- Raw title/company deduplication merged distinct openings. Distinct URLs are
  retained, and LinkedIn tracking/slash variants match their original posting.
- Extra provenance fields silently discarded recovery cards. The card loader
  now reads known fields and tolerates extra metadata.

## Current recovery and limits

The reconciled capture contains 5,946 posting identities, including irrelevant
listings. The last full audit still had 1,181 cards requiring JDs and hundreds
of review cases. The current discovery is therefore incomplete.

Saved LinkedIn cards are being recovered in batches of 25 without repeating
searches. Inputs and hydrated artifacts are checkpointed; only eligible,
unblocked survivors reach scoring. Weekly runs invoke this recovery before
their final report.

Run-specific gaps remain: two JobSpy queries failed and failed on retry,
LinkedIn included interrupted/capped captures, and 12twenty was unavailable
and deferred. These are coverage gaps rather than empty results.

## Outcomes from the saved JDs

- Gallup — Product Manager, Digital Commerce: 8.2; added to the ready queue.
- Verkada — MBA Full-Time Hire, Sales Strategy & Operations: 5.8; retained as
  a lower-priority scored role below the ready-queue threshold.
- Momentum MBA Strategy & Operations was already prepared at 9.2 under a
  variant title/URL. A new duplicate was removed; the original was preserved.
- Solace APM, College Grad 2027 was already applied to at 9.4.
- HR, supply-chain, and education operations examples were rejected or
  deprioritized after review. Blocked employers remain visible for review.

The refreshed queue has eight ready roles and IBM in manual review.

## Evidence

- Ledger: discovery/source_validation/20261104-152506-discovery-coverage.json
- Live checkpoint: discovery/source_validation/20261104-152506-discovery-coverage-recovery-progress.json
- Scores: discovery/auto/logs/linkedin_live_scored_2026-11-04_151545.json
- Validation: 116 regression checks passed. Modified modules compile.

## Recovery restart

The first worker checked 175 listings and saved 149 description texts. A later
quality check found five previews among those captures: overlapping expansion
selectors could click Show less after Show more. Expansion now skips already
expanded controls and prefers the description itself over a surrounding wrapper.
Short, unfinished previews are excluded from usable-JD counts and scoring.

The timing parser also now recognizes comma-separated dates such as
JANUARY, 2027 START DATE and explicit MBA internship statements after a long
company introduction. These prevent unnecessary scoring of pre-graduation starts
and Summer 2027 internships.

The worker was stopped and restarted with 144 valid saved descriptions reused
and 1,036 cards still pending. It now writes atomic checkpoints per listing as
well as per batch. The original seven batch outputs remain saved.

Queue size must never be used as evidence that all relevant openings were seen.

# Discovery: November 13 review and proposed local redesign

Status: architecture review and proposal. This review does not implement or activate a replacement runner. The November 10 weekly run remains incomplete.

The latest [March-November historical review and proposal](../discovery/source_validation/20261113-historical-review-and-proposal.md)
supersedes the source-allocation recommendations below. It preserves bounded
Handshake graduate/Spring and startup/program checks, adds historical reference
cases, and proposes a thin controller and review journal before any datastore
migration. The user requested a proposal before approving implementation.

Follow-up: the [source-yield audit and exact search proposal](../discovery/source_validation/20261113-source-yield-and-search-plan.md)
adds platform-versus-collector attribution, query-level waste analysis, and a
20-slot weekly search scope. It refines the source allocation and phase budgets
below; both documents describe proposals rather than active runner settings.

## Findings from the saved run

The two recorded engine attempts both failed:

| Attempt | Recorded duration | Result |
| --- | --- | --- |
| November 10, 18:54–19:26 | 32m 08s | LinkedIn hit its 30-minute timeout; 12twenty was blocked; Handshake produced a valid completed artifact, but its process exit code stopped the parent. |
| November 10, 19:41–20:12 | 30m 48s | JobSpy hit the parent's 30-minute timeout; startup and relationship searches ran; action-queue construction failed with `No module named 'discovery'`. |
| November 12, JobSpy recovery | 12m 14s + 30m 24s + 4m 51s | Completed 9 missed queries, 23 further queries, and 2 of 3 retries. Forward Deployed Engineer timed out again. |

These attempts account for approximately 1h 50m of recorded processing. This excludes additional failed setup, JD recovery, manual review, and repair work. There is no successful end-to-end runtime for this weekly run. The records span multiple days.

The 48 items are JobSpy search queries across LinkedIn and Indeed, not 48 sources. A separate LinkedIn browser stage also uses 48 weekly searches, so the collection paths overlap substantially. JobSpy eventually completed 47/48 queries and saved 4,231 distinct listings. Of those, 4,230 contain at least 300 characters of saved JD text. That measures text availability, not completed fit review or independent confirmation that every description is complete.

The combined capture ledger contains 4,957 unique listing IDs/URLs:

| Disposition in the saved audit | Count |
| --- | ---: |
| Rejected by eligibility/scope rules | 3,985 |
| Excluded by title | 191 |
| Need review | 324 |
| Need JD text | 418 |
| Have saved scoring results | 18 |
| Need a score | 7 |
| Previously terminal in tracker | 11 |
| Already prepared | 1 |
| Already queued | 2 |

The largest rule-rejection reason is lack of explicit 2027 eligibility or an eligible post-graduation start: 3,659 listings. This is evidence that retrieval and the eligibility policy are poorly aligned; it is not a reason to silently relax the candidate's timing requirements.

The unresolved total is 749. Within it:

- 226 review rows have early-career eligibility but unconfirmed 2027 timing; another 24 are internships without an established eligible term.
- 19 review rows are blocklisted companies; these should not be live review tasks.
- The 418 rows missing JDs represent 325 employer/title groups. Only five cards, in three employer/title groups, have an explicit graduate/cohort signal in the title. These are priority hints, not eligibility decisions; absence of a title signal does not establish what an unseen JD says.
- Seven rows have already cleared the audit's deterministic keep gate but need scoring; they still require contextual education, timing, authorization, and fit checks.

Other source outputs: Handshake imported 20 rows, deduplicated to one candidate, and accepted Zipline's Spring 2027 supply-chain business-operations internship. The startup application source found one candidate, which was rejected. Relationship discovery produced company leads, not verified application openings: four source artifacts contained 25, 25, 20, and 20 selected records before later limits/deduplication. 12twenty yielded no listings because access was blocked.

Reviewed new findings recorded so far are Whatnot Category Associate and Traba Strategy & Operations Analyst. Hunter Douglas, TD Digital Banking, TD Payments, and Zipline remain conditional findings. This is not the final measured yield of the run: review was not completed. The previously supplied eight-role list mixed new findings with carryovers. The generated queue's count of 20 is stale after eligibility corrections and must not be used as a count of valid application options.

## What is wrong with the architecture

1. **No deadline for the complete workflow.** Most sources run sequentially. Current defaults allow 30 minutes for browser LinkedIn, up to 90 minutes inside the JobSpy scrape, and 100 minutes in its weekly parent timeout, before later work. Several portal, recovery, scoring, and report subprocesses have no shared remaining-time budget. Raising the old parent timeout preserves more work but does not solve the total runtime problem. A 13-query scrape on November 2 took 19m 42s; the current daily parent fetch default is only 10 minutes, which illustrates another mismatch rather than proving a current daily runtime.
2. **Too much collection before selectivity.** Broad untimed technical/rotational queries retrieve jobs the timing rules will reject. JobSpy requests LinkedIn descriptions for every result before global deduplication, tracker checks, and review-cache checks. The browser lane repeats much of the same search space.
3. **Persistence is uneven.** Query checkpoints are useful and saved collection was recoverable. Model scoring accumulates the batch in memory and writes a checkpoint after the batch returns. Interruption during scoring can therefore lose completed reviews. Some run status files also remain `running` after their parent dies.
4. **Several overlapping sources of state.** Raw artifacts, review cache, tracker rows, current queue, and date-based audit reconstruction can disagree. The audit merges files by date rather than an explicit run membership list. Queue construction also consumes derived queue artifacts. This explains stale counts, carryover confusion, and repeated repair work.
5. **Uncertainty becomes a perpetual backlog.** Blocklists, unknown timing, duplicate requisitions, missing descriptions, and genuinely unreviewed fits share the same unfinished bucket. The recovery step can try the full historical backlog. Unavailable information needs a named hold or deferred state and a retry condition; it cannot be made available by indefinite retries.
6. **Resume/generation/outreach work is coupled to discovery.** Even the LinkedIn collection wrapper refreshes application queues before searching. A failure in an application-folder or lock operation can interfere with collecting jobs. Discovery should publish a result independently of those later workflows.
7. **Retries do not preserve a stable reporting window.** The recovered queries ran two days later with the same rolling 168-hour lookback. Their source windows differ. The merged data is usable, but 47 completed queries do not establish complete coverage of one frozen week.
8. **Fixes have not been proven together.** Several exit-code, checkpoint-salvage, import, and timeout fixes exist in the working tree. Neither a complete unattended weekly run nor its promised runtime has been demonstrated after those changes.

## Proposed local workflow

Use one local Python controller for `preflight -> collect -> deduplicate/filter -> fetch missing JDs -> review/score -> publish`. It owns the deadline, children, checkpoints, and final report. A conversation is not responsible for starting each stage. Keep application tracking in the existing `discovery/jobs.xlsx`; introduce a small SQLite execution ledger for run state, listing identities, JD versions, tasks, and cached decisions. Preserve raw source snapshots for audit and recovery.

The ledger records a result immediately after each query, JD fetch, and review, before report or workbook writes. Resuming skips completed items. Cache identities include canonical requisition/URL, JD content hash, candidate-policy version, and scoring-rubric version so changed jobs or changed preferences can be reconsidered. Group location variants for review while retaining their original requisitions and evidence.

Focus source work on explicit 2027/new-grad/MBA programs and eligible Spring 2027 roles. Start with a small core search pack and a capped exploration pack; consolidate overlapping queries, qualify currently broad terms, and rotate lower-yield searches. Check known employer/program career pages directly where an accessible feed or page exists. Use Handshake and 12twenty when their sessions are healthy. Give browser LinkedIn a small supplementary budget. Do not let a blocked portal delay the others. Query selection must be checked against known relevant saved examples before retiring queries, so speed improvements do not silently remove a role family.

For connectors that permit separate metadata and detail retrieval, collect titles/URLs first, remove existing jobs, blocklists and clear title mismatches, then fetch descriptions for survivors. Retain descriptions that arrive with metadata. Preserve ambiguous plausible titles in a limited exploration queue. Use one eligibility policy across sources, with quoted JD evidence for timing, degree/cohort, return-to-school requirements, and explicit authorization restrictions. Fit scoring runs only after eligibility checks.

Use modest parallelism for independent HTTP sources, one owner for the browser session, and one tracker publisher. Give every external operation a timeout bounded by the remaining global budget. Stop repeated source failures quickly and save the reason. Do not try to bypass sign-in or portal challenges. Preflight scorer availability and output/lock permissions before collection. A failed scorer must still permit a report containing a clearly provisional shortlist and its pending review count.

Model scoring is a replaceable worker with a time and candidate cap. The controller, checkpointing, and rules do not require a language-model conversation. Reuse the configured scorer only through an authorized, working noninteractive execution path; do not assume the previously blocked external call is available. A purely local ranking fallback must be labeled provisional until its quality is checked. This proposal does not change any default model or retry configuration.

Proposed budgets, to be validated on this Mac:

| Phase | Daily ceiling | Weekly ceiling |
| --- | ---: | ---: |
| Preflight | 1 min | 2 min |
| Collection | 8 min | 25 min |
| Missing-JD retrieval and eligibility | 10 min | 35 min |
| Fit review/scoring | 6 min | 20 min |
| Publish tracker snapshot and report | 3 min | 5 min |
| Reserve | 2 min | 3 min |
| **Whole-run limit** | **30 min** | **90 min** |

These are proposed ceilings, not measured performance. Aim for 15–20 minute daily runs when little has changed. Reserve publication time before starting more collection. A fixed deadline requires a limited workload and explicit deferred work. The controller must publish by the deadline while the Mac is awake and functioning, even if a source fails or review capacity is exhausted. Sleep, power loss, and loss of connectivity cannot guarantee fresh results on schedule; saved progress must survive, and an expired run should publish its available result when resumed.

Use separate run-completion and coverage fields. For example, `finished_with_gaps` means a report was published and every attempted item has a disposition; it must still show missing JDs, pending fit reviews, source failures and deferred counts. Do not present that status as exhaustive discovery or fully reviewed coverage. End users see new verified options, carryovers, conditional holds with reasons, and a compact gap summary from the same snapshot. Track useful new eligible roles per query/minute, not raw volume.

Daily runs use per-source/query successful-fetch checkpoints with an overlap window, so missed executions can catch up without advancing failed queries. Weekly runs broaden coverage within a frozen reporting window. Record actual source bounds and unknown posting dates; if a connector cannot recover an older interval, show the gap rather than claiming the original week is complete.

## How to use the current run

Do one bounded finishing pass over the saved data; avoid restarting collection. Freeze the exact input manifest and distinguish original November 10 capture from November 12 recovery. Apply deterministic exclusions and reconcile tracker/applied status. Move genuinely unknown timing to an explicit hold, with the evidence retained, rather than repeatedly rereading the same JD.

Review the seven score-ready rows and deduplicated plausible dated/MBA/cohort candidates with saved descriptions first. Fetch missing descriptions only for prioritized candidates, with a small reserve for promising ambiguous cards. Check current availability for the final shortlist. Review the 19 blocklisted rows as exclusions. Preserve pending/deferred records rather than silently rejecting unseen descriptions.

Publish one ranked list with links, new-versus-carryover provenance, fit evidence, timing/authorization flags, and a specific apply/hold/skip decision. Refresh the application queue from current tracker state after preserving generated files, and verify that skipped, applied, or held roles cannot reappear as actionable. Keep 12twenty and the timed-out query as documented gaps. The existing new-run-results report is an interim shortlist, not completion evidence.

## Implementation sequence and proof required

1. Finish the current saved batch and publish its useful output with remaining coverage explicitly recorded.
2. Add the deadline controller and execution ledger around reusable fetch/filter/score components; remove queue maintenance from collection and persist individual review results.
3. Tighten query/source selection and evaluate retained coverage against known good results from this saved run. Separate discovery's command from resume generation and outreach.
4. Verify a source failure cannot stop other sources or publishing; an interrupted process resumes without losing/repeating completed reviews; applied/skipped rows stay out of the final queue; all subprocesses respect the remaining deadline; generated application files survive queue refresh.
5. Run a real daily job and a real weekly job, measure elapsed time and useful yield, inspect the final tracker/report agreement, and only then call unattended execution ready. Activate any recurring schedule separately and inspect that it is actually loaded before claiming scheduled operation.

## Primary evidence

- `discovery/source_validation/20261110-185420-daily-engine-run-manifest.json`
- `discovery/source_validation/20261110-194149-daily-engine-run-manifest.json`
- `discovery/auto/checkpoints/run_20261112_113113_14276/manifest.json`
- `discovery/auto/checkpoints/run_20261112_weekly_remaining/manifest.json`
- `discovery/auto/checkpoints/run_20261112_weekly_retry/manifest.json`
- `discovery/auto/logs/jobspy_breadth_raw_168h_2026-11-12_weekly_merged.json`
- `discovery/source_validation/20261112-185235-discovery-coverage.json`
- `discovery/source_validation/20261112-185422-daily-action-queue.json`
- `discovery/source_validation/20261113-weekly-new-run-results.md`
- `discovery/auto/logs/handshake_import_20261110-192541_20261110-192541-914900.json`
- `discovery/auto/logs/startup_apply_run_20261110-201149_20261110-201149-993697.json`
- `discovery/source_validation/20261110-201236-20261110-201236-423861-startup-source-report.json`
- `discovery/scripts/run_daily_engine.py`, `recover_discovery_coverage.py`, `audit_discovery_coverage.py`, `run_jobspy_scoring_lane.py`, `build_daily_action_queue.py`, and `run_linkedin_discovery.sh`
- `discovery/auto/scraper.py`, `discovery/auto/scorer.py`, `discovery/auto/linkedin_live.py`

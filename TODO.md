# TODO: ResumeGenerator v1

Last reviewed: 2026-12-20. Open engineering items only. Finished items are in git history;
the March 2026 backlog is in [docs/plans/BACKLOG_2026-03.md](docs/plans/BACKLOG_2026-03.md).

## Discovery runs

- [ ] Run the daily engine end to end once on the repaired code and publish assessed results.
  A restarted controller is not a completed run.
- [ ] Cover both lanes in each run: 2027 graduate full-time roles, and Spring/Winter company work
  in LA or genuinely US-remote, alongside paid Handshake campus work. A co-op title alone neither
  qualifies nor disqualifies a role; read dates, hours, enrollment, location, pay and work authorization.
- [ ] Review resulting JDs. Publish at most two lists: ranked new recommendations, and roles that need
  a specific answer. Keep source gaps visible in run health.
- [ ] Automate evidence closeout for ambiguous role-family and timing decisions within the run budget.
  The December 18 closeout was an explicit manual review, not a tested unattended resolver.

## Sources

- [ ] Live-validate the Built In LA internship/operations feeds (`215532f`): parsing, full JDs, and
  examined/rejected/failed counts.
- [ ] Validate YC LA coverage. The December 10 pass kept zero YC candidates, which does not prove the
  source was searched adequately.
- [ ] Build and live-validate a Wellfound LA/US-remote collector. Enrichment references are not a collector.
- [ ] Reuse leftover JD/time capacity for deferred LinkedIn cards after all query lanes have run. Keep the
  shared cap, and never present budget-deferred cards as assessed.
- [ ] Handshake: cover monthly stipend parsing and the remaining eligibility cases with tests. Standalone
  Paid and other non-hourly pay already work (`db44932`).
- [ ] 12twenty stays a manual, signed-in check; a login problem must not stall other sources.
- [ ] Make known-application exclusions durable across all collectors and manual publications.

## Git

- [ ] Push only with explicit approval. Both GitHub repositories are public, so check the full unpushed
  diff for personal content first.
- [ ] Never stage all pending files as a shortcut to a clean working tree.

Last recorded health check: [December 14](docs/discovery_health_2026-12-14.json).

"""Local post-run eligibility reconciliation. No browser or scoring API calls."""
import argparse
from datetime import datetime
import fcntl
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def finalize(directory):
    import jobs
    from discovery.auto.scorer import score_job
    artifact = directory / 'handshake-campus.json'
    descriptions = directory / 'handshake-campus.jds.json'
    if not artifact.exists() or not descriptions.exists():
        raise RuntimeError('Campus artifact or saved descriptions missing; review remains incomplete')
    payload = json.loads(artifact.read_text())
    jds = {row['url']: row.get('jd_text', '') for row in json.loads(descriptions.read_text()).get('jobs', []) if row.get('ok')}
    original_accepted = {row['url'] for row in payload.get('accepted', [])}
    prior_held = {row['url'] for row in payload.get('eligibility_review', {}).get('held', [])}
    held = []
    for row in payload.get('scored', []):
        if row['url'] not in jds:
            continue
        reviewed = score_job({**row, 'lane': 'C', 'jd_text': jds[row['url']]}, None, '', '', verbose=False)
        row.update(reviewed)
        if row.get('decision') == 'Unsure' or (row['url'] in (original_accepted | prior_held) and row.get('decision') != 'Proceed'):
            held.append(row)
    backup = directory / 'handshake-campus-before-eligibility-review.json'
    if not backup.exists():
        backup.write_text(artifact.read_text())
    payload['accepted'] = [row for row in payload.get('scored', []) if row.get('decision') == 'Proceed' and row.get('status') == 'review']
    payload.setdefault('counts', {})['accepted'] = len(payload['accepted'])
    for key in ['accepted_min_score','accepted_lane_gate']:
        payload['counts'][key] = len(payload['accepted'])
    payload['counts']['rejected_or_below_min'] = len(payload.get('scored', [])) - len(payload['accepted'])
    payload['eligibility_review'] = {'completed_at': datetime.now().isoformat(), 'held': [{'company':row['company'], 'role_title':row['role_title'], 'url':row['url'], 'reason':row['fit_rationale']} for row in held]}
    if held:
        tracker = jobs.load_jobs()
        changed = False
        for row in held:
            mask = tracker['url'].fillna('').str.rstrip('/') == row['url'].rstrip('/')
            for index in tracker.index[mask]:
                if str(tracker.at[index, 'status']).lower() in {'applied','closed','skipped','hold'}:
                    continue
                for key, value in {'status':'review','classification':'unsure','fit_score':'','fit_rationale':row['fit_rationale'],'reject_reason':row.get('reject_reason','')}.items():
                    tracker.at[index, key] = value
                changed = True
        if changed:
            jobs.save_jobs(tracker)
    artifact.write_text(json.dumps(payload, indent=2) + '\n')
    # Retain every score artifact from attempts of this same run in its final report.
    from discovery.scripts.run_bounded_discovery import publication_scores
    scores = json.loads(publication_scores(directory).read_text())
    primary = [row for row in scores['jobs'] if row.get('decision') == 'Proceed'] + payload['accepted']
    output = {'run_id': directory.name, 'state': json.loads((directory/'state.json').read_text()), 'primary_roles': primary, 'eligibility_holds': payload['eligibility_review']['held']}
    (directory/'final-results.json').write_text(json.dumps(output, indent=2) + '\n')
    lines = ['# Discovery results', '', f"Run: {directory.name}", '', '| Company | Role | Link |', '|---|---|---|']
    for row in primary:
        lines.append(f"| {row['company']} | {row['role_title']} | [Listing]({row['url']}) |")
    lines += ['', '## Eligibility holds', '']
    lines += [f"- {row['company']} — {row['role_title']}: {row['reason']}" for row in output['eligibility_holds']]
    lines += ['', 'Applied Intuition requires role-specific OPT and export/clearance eligibility verification before treating it as an application-ready recommendation.', '']
    (directory/'final-results.md').write_text('\n'.join(lines))
    print(f"Final primary roles: {len(primary)}; eligibility holds: {len(held)}", flush=True)
    print('Final report:', directory/'final-results.md', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', required=True, type=Path)
    parser.add_argument('--wait', action='store_true', help='Wait for the current discovery writer to finish.')
    args = parser.parse_args()
    directory = args.run_dir.resolve()
    directory.relative_to(ROOT/'discovery/auto/checkpoints')
    deadline = json.loads((directory/'state.json').read_text()).get('deadline_epoch', time.time()) + 60
    with (ROOT/'discovery/auto/checkpoints/.bounded-discovery.lock').open('a') as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not args.wait or time.time() >= deadline:
                    raise RuntimeError('Discovery writer is still active; nothing changed')
                time.sleep(2)
        state = json.loads((directory/'state.json').read_text())
        if state.get('status') == 'running':
            raise RuntimeError('Run did not finalize normally; needs review')
        finalize(directory)

if __name__ == '__main__':
    main()

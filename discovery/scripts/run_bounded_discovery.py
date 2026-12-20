#!/usr/bin/env python3
"""Local discovery supervisor: deadline, per-stage resume and unconditional report."""
import argparse
import fcntl
import hashlib
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import re
import tempfile
from contextlib import contextmanager
import shutil

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / 'venv/bin/python'
sys.path.insert(0, str(ROOT))
from shared.discovery_browser_tabs import REGISTRY_ENV, cleanup_owned_tabs

@contextmanager
def prevent_idle_sleep():
    """Keep an unattended Mac awake only for this controller's lifetime."""
    executable = shutil.which('caffeinate') if sys.platform == 'darwin' else None
    guard = subprocess.Popen([executable, '-i', '-w', str(os.getpid())],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL) if executable else None
    try:
        yield guard is not None
    finally:
        if guard is not None and guard.poll() is None:
            guard.terminate()
            guard.wait(timeout=5)

def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2, default=str) + '\n')
    temp.replace(path)

def execute(command, *, deadline, log_path, cwd=None, env=None):
    """Kill the whole child group on expiry, including browser/scorer children."""
    remaining = deadline - time.time()
    if remaining <= 0:
        return 124
    child_env = dict(os.environ if env is None else env)
    registry = child_env.get(REGISTRY_ENV) or tempfile.mkdtemp(prefix='.owned-tabs-', dir=log_path.parent)
    child_env[REGISTRY_ENV] = registry
    with log_path.open('a') as output:
        proc = subprocess.Popen([str(x) for x in command], cwd=cwd or ROOT, env=child_env,
                                stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while proc.poll() is None:
                if time.time() >= deadline:
                    return 124
                time.sleep(min(.2, max(deadline-time.time(), 0)))
            return proc.returncode
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            cleanup_owned_tabs(registry)

def publication_scores(directory):
    """Keep results from earlier successful attempts of this same run on resume."""
    paths = []
    for log in sorted(directory.glob('review*.log')):
        paths.extend(re.findall(r'^Scored artifact: (.+)$', log.read_text(), re.M))
    jobs = {}
    used = []
    for name in dict.fromkeys(paths):
        path = Path(name)
        if not path.is_file():
            continue
        payload = json.loads(path.read_text())
        used.append(str(path))
        for row in payload.get('jobs', []):
            key = row.get('url') or (row.get('company', ''), row.get('role_title', ''))
            jobs[key] = row
    target = directory / 'publication-scored.json'
    atomic_json(target, {'jobs': list(jobs.values()), 'source_scored_artifacts': used})
    return target


def supervise(stages, *, directory, minutes, resume=False, renew_budget=False):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'state.json'
    state = json.loads(path.read_text()) if resume and path.exists() else {'stages': {}}
    signature = hashlib.sha256((ROOT/'shared/discovery_search_policy.py').read_bytes()).hexdigest()
    policy_changed = state.get('policy_signature') not in {None, signature}
    state['policy_signature'] = signature
    finish = state.get('deadline_epoch', time.time()+minutes*60) if resume and not renew_budget else time.time()+minutes*60
    reserve = min(60, minutes*60*.15)
    state.update(status='running', deadline_epoch=finish)
    state.pop('completed_at',None)
    atomic_json(path, state)
    try:
        inputs_changed = policy_changed
        for name, command, cap in stages:
            previous = state['stages'].get(name, {})
            dependent = name in {'hydrate', 'review'} and inputs_changed
            if previous.get('returncode') == 0 and previous.get('command') == list(map(str, command)) and not dependent and not (policy_changed and name=='linkedin'):
                continue
            end = min(finish-reserve, time.time()+cap)
            state['stages'][name] = {'status': 'running', 'command': list(map(str, command))}
            atomic_json(path, state)
            try:
                code = execute(command, deadline=end, log_path=directory/f'{name}.log')
            except OSError as exc:
                code = 127
                state['stages'][name]['error'] = str(exc)
            state['stages'][name].update(returncode=code, status='completed' if code==0 else 'deferred_or_failed')
            inputs_changed = True
            atomic_json(path, state)
    finally:
        # Discovery's report is independent of resume generation and outbound work.
        command = [PYTHON, 'discovery/scripts/build_daily_action_queue.py', '--report-stage', 'post_score']
        exact = publication_scores(directory)
        command += ['--scored-artifact',exact]
        code = execute(command, deadline=finish, log_path=directory/'publish.log')
        state['publication_returncode'] = code
        gaps = any(s.get('returncode') != 0 for s in state['stages'].values())
        state['coverage'] = 'Bounded source scope only; retained candidates have review outcomes or explicit gaps. This does not certify exhaustive market coverage.'
        state['status'] = 'publication_failed' if code else 'finished_with_gaps'if gaps else'finished'
        state['completed_at'] = datetime.now().isoformat()
        atomic_json(path, state)
    return state

def source_metric(name, row, run_directory):
    """Report a source as failed only when it produced nothing usable.

    The LinkedIn stream exits 2 for "finished_with_gaps": every search ran but
    some descriptions could not be fetched. That is a run with gaps, not a
    failure; keep status "ran" (downstream readers know ran/failed/skipped)
    and expose the gap counts.
    """
    code = row.get('returncode')
    if code == 0 and name == 'jobspy':
        # The JobSpy wrapper exits 0 even when queries hit their hard timeout;
        # the per-query checkpoint manifest is the truth.
        try:
            manifest = json.loads((Path(run_directory) / 'jobspy-checkpoints' / 'manifest.json').read_text())
        except (OSError, ValueError):
            manifest = {}
        queries = manifest.get('queries') or []
        completed = sum(q.get('status') == 'completed' for q in queries)
        if queries and completed < len(queries):
            return {'status': 'ran' if completed else 'failed', 'returncode': code, 'gaps': True,
                    'queries_completed': completed, 'queries_incomplete': len(queries) - completed}
    if code == 0 and name == 'startup':
        # Outreach turns these finds into companies to review.
        log = Path(run_directory) / 'startup.log'
        found = re.findall(r'Run artifact: (.+\.json)', log.read_text()) if log.exists() else []
        return {'status': 'ran', 'returncode': code, 'artifact': found[-1].strip() if found else ''}
    if code == 0:
        return {'status': 'ran', 'returncode': code}
    if name == 'linkedin' and code == 2:
        try:
            stream = json.loads((Path(run_directory) / 'linkedin' / 'stream-state.json').read_text())
        except (OSError, ValueError):
            stream = {}
        saved = int(stream.get('jds_saved') or 0)
        if stream.get('status') == 'finished_with_gaps' and saved:
            return {'status': 'ran', 'returncode': code, 'gaps': True, 'jds_saved': saved,
                    'jds_missing': max(0, int(stream.get('admitted') or 0) - saved)}
    return {'status': 'failed', 'returncode': code}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--window', choices=['24h','7d'], default='24h')
    p.add_argument('--lookback-hours', type=int, choices=[24,48,168], help='Posting recency override; preserves the selected daily/weekly budget and query pack.')
    p.add_argument('--exclude-artifact', action='append', type=Path, default=[], help='Previously reviewed jobs/cards to exclude before LinkedIn JD collection.')
    p.add_argument('--run-id', default=datetime.now().strftime('%Y%m%d-%H%M%S'))
    p.add_argument('--resume', action='store_true')
    p.add_argument('--renew-budget', action='store_true', help='With --resume, explicitly grant a fresh bounded recovery budget.')
    p.add_argument('--minutes', type=float, help='Parent-supplied remaining discovery budget.')
    p.add_argument('--saved-only', action='store_true', help='Publish saved inputs without new source calls.')
    p.add_argument('--include-twelvetwenty',action='store_true',help='Opt in to the repeatedly blocked campus portal.')
    p.add_argument('--legacy-linkedin',action='store_true',help='Use the prior split capture/hydration path for comparison.')
    for source in ['linkedin','handshake','jobspy','startup-apply']:
        p.add_argument('--skip-'+source,action='store_true')
    args = p.parse_args()
    if args.renew_budget and not args.resume:
        p.error('--renew-budget requires --resume')
    if args.legacy_linkedin and (args.lookback_hours is not None or args.exclude_artifact):
        p.error('--lookback-hours and --exclude-artifact require the streamed LinkedIn collector')
    if any(not path.is_file() for path in args.exclude_artifact):
        p.error('Every --exclude-artifact must exist')
    if args.minutes is not None and args.minutes <= 0:p.error('minutes must be positive')
    if not args.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in args.run_id):
        p.error('run-id must contain letters, digits, hyphens or underscores')
    weekly = args.window == '7d'
    lookback_hours = args.lookback_hours or (168 if weekly else 24)
    handshake_window = '48h' if lookback_hours == 48 else '7d' if lookback_hours == 168 else '24h'
    run_directory=ROOT/'discovery/auto/checkpoints'/args.run_id
    stages = [] if args.saved_only else [
        ('linkedin', [PYTHON,'discovery/scripts/run_linkedin_streamed.py','--window',args.window,'--lookback-hours',str(lookback_hours),'--run-dir',run_directory/'linkedin','--minutes','43'if weekly else'15','--max-new-jds','75'if weekly else'25','--resume'], 2585 if weekly else 930),
        ('handshake', ['./discovery/scripts/run_handshake_discovery.sh',handshake_window,run_directory/'handshake.json'],360 if weekly else 180),
        ('handshake-campus', ['./discovery/scripts/run_handshake_discovery.sh',handshake_window,run_directory/'handshake-campus.json','C'],360),
        ('jobspy', [PYTHON,'discovery/scripts/fetch_jobspy_breadth.py','--hours-old',str(lookback_hours),'--results','30','--query-index','39','--query-index','41','--query-index','51','--query-timeout','90','--run-timeout','270','--checkpoint-dir',run_directory/'jobspy-checkpoints'],285),
        ('startup', [PYTHON,'discovery/auto/startup_apply_pipeline.py','--limit-companies','10','--limit-jobs','15'],180 if weekly else 60),
    ]
    if not args.saved_only:
        if args.renew_budget:
            stages.insert(0, ('review-recovered', [PYTHON, 'discovery/scripts/review_run_discovery.py',
                '--run-dir', run_directory, '--minutes', '3'], 185))
        for name,command,_ in stages:
            if name == 'linkedin':
                if args.renew_budget:
                    command.append('--renew-budget')
                for artifact in args.exclude_artifact:
                    command.extend(['--exclude-artifact',str(artifact.resolve())])
        if args.include_twelvetwenty:
            stages.append(('twelvetwenty',['/usr/bin/env','TWELVETWENTY_SCORE=0','./discovery/scripts/run_twelvetwenty_discovery.sh',args.window],60))
        if args.legacy_linkedin:
            stages[0]=('linkedin',[PYTHON,'discovery/scripts/run_linkedin_targeted.py','--window',args.window,'--capture-only','--pages','1','--limit-per-search','25'],1080 if weekly else 480)
            stages.append(('hydrate',[PYTHON,'discovery/scripts/hydrate_saved_discovery.py','--window',args.window],1500 if weekly else 600))
            stages.append(('review',[PYTHON,'discovery/scripts/review_saved_discovery.py','--window',args.window],480 if weekly else 300))
        else:
            stages.append(('review',[PYTHON,'discovery/scripts/review_run_discovery.py','--run-dir',run_directory,'--minutes','8'if weekly else'5'],490 if weekly else 310))
    skipped={name for name,flag in [('linkedin',args.skip_linkedin),('handshake',args.skip_handshake),('jobspy',args.skip_jobspy),('startup',args.skip_startup_apply)]if flag}
    stages=[s for s in stages if s[0]not in skipped and not(s[0]=='handshake-campus'and args.skip_handshake) and not(s[0]=='hydrate'and args.skip_linkedin)]
    lock_path = ROOT/'discovery/auto/checkpoints/.bounded-discovery.lock'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a') as lock, prevent_idle_sleep() as awake:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('Another bounded discovery run is already active.')
            return 75
        print('Idle sleep prevention: ' + ('active' if awake else 'unavailable on this host'), flush=True)
        state = supervise(stages, directory=ROOT/'discovery/auto/checkpoints'/args.run_id,
                          minutes=args.minutes or (90 if weekly else 30), resume=args.resume,
                          renew_budget=args.renew_budget)
    print(json.dumps(state, indent=2))
    # Compatibility contract consumed by the existing combined nightly runner.
    publication=run_directory/'publish.log'
    outputs=re.findall(r'^Wrote JSON: (.+)$',publication.read_text(),re.M)if publication.exists()else[]
    metrics=ROOT/'discovery/source_validation'/f'{args.run_id}-source-run-metrics.json'
    atomic_json(metrics,{'run_id':args.run_id,'sources':{name:source_metric(name,row,run_directory)for name,row in state['stages'].items()}})
    atomic_json(ROOT/'discovery/source_validation'/f'{args.run_id}-daily-engine-run-manifest.json',{'run_id':args.run_id,'status':state['status'],'source_metrics':str(metrics),'action_queue':outputs[-1]if outputs else'','bounded_state':str(run_directory/'state.json')})
    return 0 if state['status']=='finished' else 2

if __name__ == '__main__':
    raise SystemExit(main())

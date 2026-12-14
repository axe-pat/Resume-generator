"""Track only discovery-created CDP targets so a supervisor can clean up after kills."""
import json
import os
from pathlib import Path
import re
from urllib.request import urlopen

REGISTRY_ENV = 'DISCOVERY_TAB_REGISTRY'


def _record(info, port):
    directory = os.environ.get(REGISTRY_ENV)
    if not directory:
        return
    target = info['targetInfo']['targetId']
    if not re.fullmatch(r'[A-Za-z0-9_-]+', target):
        raise ValueError('Invalid CDP target ID')
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{target}.json'
    temporary = path.with_suffix(f'.{os.getpid()}.tmp')
    temporary.write_text(json.dumps({'target_id': target, 'port': int(port)}))
    temporary.replace(path)


def new_page(context):
    page = context.new_page()
    if os.environ.get(REGISTRY_ENV):
        session = None
        try:
            session = context.new_cdp_session(page)
            _record(session.send('Target.getTargetInfo'), os.environ.get('LINKEDIN_DEBUG_PORT', '9222'))
        except Exception:
            page.close()
            raise
        finally:
            if session is not None:
                session.detach()
    return page


async def new_page_async(context, cdp_url):
    from urllib.parse import urlsplit
    page = await context.new_page()
    if os.environ.get(REGISTRY_ENV):
        session = None
        try:
            session = await context.new_cdp_session(page)
            _record(await session.send('Target.getTargetInfo'), urlsplit(cdp_url).port or 9222)
        except Exception:
            await page.close()
            raise
        finally:
            if session is not None:
                await session.detach()
    return page


def cleanup_owned_tabs(directory):
    """Close exact registered targets only. Never close the context or the browser."""
    if not directory:
        return
    for path in Path(directory).glob('*.json'):
        try:
            item = json.loads(path.read_text())
            target = item['target_id']
            if not re.fullmatch(r'[A-Za-z0-9_-]+', target):
                continue
            endpoint = f"http://127.0.0.1:{int(item['port'])}"
            with urlopen(endpoint + '/json/list', timeout=2) as response:
                active = json.load(response)
            if any(row.get('id') == target for row in active):
                with urlopen(endpoint + '/json/close/' + target, timeout=2) as response:
                    response.read()
            path.unlink(missing_ok=True)
        except Exception as exc:
            # Retain ownership evidence if Chrome temporarily cannot be reached.
            print(f'Discovery tab cleanup deferred: {path.name}: {exc}', flush=True)

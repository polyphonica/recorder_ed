#!/usr/bin/env python3
"""
Capture help-centre screenshots from staging into static/help/screens/.

    python scripts/help_screenshots.py                 every shot in docs/help/screenshots.yml
    python scripts/help_screenshots.py --only pupil-dashboard,parent-children
    python scripts/help_screenshots.py --list          show the shots and stop

Needs Playwright (requirements-dev.txt; then `python -m playwright install chromium`)
and the demo data on staging (`manage.py seed_help_demo` there). It logs in as
the demo accounts with two-hour sessions from `manage.py help_demo_sessions`,
fetched over ssh, so no passwords are involved. It mostly only reads pages, but
shots that answer a question (the aural ones) save that answer: see the note in
screenshots.yml.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).resolve().parent.parent
SHOTS_FILE = ROOT / 'docs' / 'help' / 'screenshots.yml'
OUT_DIR = ROOT / 'static' / 'help' / 'screens'
DEFAULT_BASE_URL = 'http://82.165.193.247'
DEFAULT_SESSIONS_CMD = ("ssh recorder-staging 'cd /var/www/recorder_ed && source venv/bin/activate && "
                        "DJANGO_SETTINGS_MODULE=recordered.settings_staging python manage.py help_demo_sessions'")
# Hide things that shouldn't be in help screenshots
HIDE_CSS = """
#cookie-notice, [x-data*="cookie"], .cookie-notice { display: none !important; }
/* The aural pages' "The sound has stopped" bar: headless Chrome's audio can stall. */
.alert:has(> [data-restart]) { display: none !important; }
*, *::before, *::after { animation: none !important; transition: none !important; caret-color: transparent !important; }
"""

# Staging is plain HTTP, where browsers hide the microphone, so recording screens would
# show only "Choose a recording". This makes the page believe a microphone exists (it is
# never used: shots don't record) so they look as they do on the live site.
FAKE_MICROPHONE = """
// Staging is plain HTTP; the live site is https, where pages are a secure context.
Object.defineProperty(window, 'isSecureContext', {value: true});
if (!navigator.mediaDevices) {
  Object.defineProperty(navigator, 'mediaDevices', {value: {
    getUserMedia: () => Promise.reject(new Error('screenshot')), addEventListener() {} }});
}
"""


def load_shots():
    data = yaml.safe_load(SHOTS_FILE.read_text(encoding='utf-8')) or {}
    shots = data.get('shots') or []
    ids = [s['id'] for s in shots]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        sys.exit(f'Duplicate shot ids in {SHOTS_FILE.name}: {", ".join(sorted(duplicates))}')
    return data.get('defaults') or {}, shots


def fetch_sessions(command):
    result = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=120)
    if result.returncode:
        sys.exit(f'Could not get demo sessions:\n{result.stderr.strip()}')
    line = next((l for l in result.stdout.splitlines()[::-1] if l.startswith('{')), None)
    if line is None:
        sys.exit(f'No sessions in the output:\n{result.stdout.strip()}')
    return json.loads(line)


def run_steps(page, steps):
    for step in steps or []:
        if 'click' in step:
            page.click(step['click'])
        elif 'scroll_to' in step:
            page.locator(step['scroll_to']).first.scroll_into_view_if_needed()
        elif 'wait' in step:
            page.wait_for_timeout(int(step['wait']))
        else:
            raise ValueError(f'Unknown step {step!r}')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--only', default='', help='Comma-separated shot ids')
    parser.add_argument('--base-url', default=DEFAULT_BASE_URL)
    parser.add_argument('--sessions-cmd', default=DEFAULT_SESSIONS_CMD,
                        help='Command printing the help_demo_sessions JSON')
    parser.add_argument('--list', action='store_true', help='List the shots and stop')
    args = parser.parse_args()

    defaults, shots = load_shots()
    only = {s.strip() for s in args.only.split(',') if s.strip()}
    if only - {s['id'] for s in shots}:
        sys.exit(f'Unknown shot ids: {", ".join(sorted(only - {s["id"] for s in shots}))}')
    shots = [s for s in shots if not only or s['id'] in only]
    if args.list:
        for s in shots:
            print(f"{s['id']:45} {s['role']:8} {s['url']}")
        return

    from playwright.sync_api import sync_playwright

    data = fetch_sessions(args.sessions_cmd)
    sessions, placeholders = data['sessions'], data.get('placeholders', {})
    host = urlparse(args.base_url).hostname
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    failures = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        contexts = {}

        def context_for(role, mobile):
            key = (role, mobile)
            if key not in contexts:
                options = dict(p.devices['iPhone 13']) if mobile else {
                    'viewport': {'width': defaults.get('width', 1280), 'height': defaults.get('height', 800)},
                    'device_scale_factor': 2}
                ctx = browser.new_context(**options, locale='en-GB', timezone_id='Europe/London')
                if role != 'public':  # 'public' = signed out
                    ctx.add_cookies([{'name': 'sessionid', 'value': sessions[role], 'domain': host, 'path': '/'}])
                ctx.add_init_script("localStorage.setItem('cookieNoticeAccepted', 'true');"
                                    "localStorage.setItem('theme', 'light');")
                contexts[key] = ctx
            return contexts[key]

        for shot in shots:
            sid = shot['id']
            try:
                url = shot['url'].format(**placeholders)
            except KeyError as exc:
                failures.append(f'{sid}: no value for {exc} (is the demo data seeded?)')
                continue
            if shot['role'] != 'public' and shot['role'] not in sessions:
                failures.append(f"{sid}: unknown role {shot['role']}")
                continue
            page = context_for(shot['role'], bool(shot.get('mobile'))).new_page()
            if shot.get('fake_microphone'):
                page.add_init_script(FAKE_MICROPHONE)
            try:
                response = page.goto(args.base_url + url, wait_until='networkidle')
                if response is None or response.status >= 400:
                    raise RuntimeError(f'HTTP {response.status if response else "?"}')
                if '/accounts/login' in page.url:
                    raise RuntimeError('redirected to login (session expired? run again)')
                page.add_style_tag(content=HIDE_CSS)
                run_steps(page, shot.get('steps'))
                page.wait_for_timeout(300)
                path = OUT_DIR / f'{sid}.png'
                if shot.get('crop'):
                    page.locator(shot['crop']).first.screenshot(path=str(path))
                else:
                    page.screenshot(path=str(path), full_page=bool(shot.get('full_page')))
                print(f'  ok  {sid}  ({url})')
            except Exception as exc:  # report and carry on with the rest
                failures.append(f'{sid}: {exc}'.splitlines()[0])
            finally:
                page.close()
        browser.close()

    for f in failures:
        print(f'  !!  {f}')
    print(f'{len(shots) - len(failures)} of {len(shots)} screenshots saved to {OUT_DIR.relative_to(ROOT)}')
    sys.exit(1 if failures else 0)


if __name__ == '__main__':
    main()

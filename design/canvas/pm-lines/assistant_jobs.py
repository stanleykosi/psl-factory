"""T pages: every PM job done from the chat with Tola, in the A2 style.

Each jobs_tNN.py file defines GROUP (the page name) and JOBS, a list of
conversations. This script writes project/<id>-desktop.dc.html and
-phone.dc.html for each job, then sizes every board to its content.

  python3 assistant_jobs.py            # all jobs_t*.py files
  python3 assistant_jobs.py t03 t04    # only these groups
  python3 assistant_jobs.py t03 --png  # also render PNGs to the scratch dir

A job:
  dict(id='T01-1-log-bid', title='Log a received bid', user='kosi' | 'camala' | 'tunde' | 'ojowa',
       chat='Log the Harbourline bid', project='Harbourline Fleet Tracker' (or None),
       tag=('you', 'WAITING ON YOU') | ('work', 'WORKING') | ('ok', 'DONE') | ('wait', 'WAITING ON CLIENT') | None,
       composer='placeholder text', typed=False,
       turns=[('you', 'text', [('file.pdf', 'PDF · 14 pages')]),
              ('ai', [blocks]),
              ('sys', 'YOU PRESSED CONFIRM · 10:44')])
Blocks: ('p', html) · ('steps', [(label, meta)]) · ('fold', text[, link]) · ('replies', [labels][, picked])
        ('card', {title, k, tag, rows: [(label, value, source[, why_open])], buttons: [(kind, label)], note})
        ('box', {icon, tag, title, k, lines: [(label, text)], buttons})  · ('table', head, rows)
        ('opts', [(initials, name, sub[, suggested][, button])])  · ('done', html[, link]) · ('note', text)
        ('wait', html) · ('stop', html)
Button kinds: pri (blue), ok (green confirm), sec (outline), ret (return, red outline), link.
"""
import importlib
import assistant_kit as kit
import re
import subprocess
import sys
from pathlib import Path

from assistant_kit import ROOT, page, render_job

HERE = Path(__file__).parent
SCRATCH = Path('/private/tmp/claude-501/-Users-Hunchoo-psl-factory/901fd746-f5ef-43b5-af21-3debcffe0aed/scratchpad/tjobs')
CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
AVATAR_FILE = HERE.parent.parent / 'mascots' / 'pmo' / 'pmo-avatar.png'


def localise(src: Path, dst: Path, measure=False):
    s = src.read_text().replace('/_blob/1edc867478209be5350f9ab937b5d1f3', 'av.png').replace('/_blob/61279614aa22644779933258650fcb2f', 'av-chidi.png')
    if measure:
        s = s.replace('</body>', "<script>addEventListener('load',()=>{const a=document.querySelector('.app');"
                                 "a.style.minHeight='0';document.title='H='+a.scrollHeight})</script></body>")
    dst.write_text(s)


PROFILE = SCRATCH / 'chrome-profile'


def size(path: Path, phone: bool):
    tmp = SCRATCH / ('m-' + path.name.replace('.dc.html', '.html'))
    localise(path, tmp, measure=True)
    out = subprocess.run([CHROME, f'--user-data-dir={PROFILE}', '--no-first-run', '--headless=new', '--disable-gpu', '--dump-dom', f'file://{tmp}'],
                         capture_output=True, text=True, timeout=180).stdout
    m = re.search(r'<title>H=(\d+)', out)
    h = max(844 if phone else 900, int(m.group(1)) + 24) if m else (1400 if phone else 1200)
    s = path.read_text()
    s = re.sub(r'("height":)\d+', rf'\g<1>{h}', s, count=1)
    s = re.sub(r'(class="app[^"]*" style="width:\d+px;min-height:)\d+px', rf'\g<1>{h}px', s, count=1)
    path.write_text(s)
    return h


def png(path: Path):
    w = int(re.search(r'"width":(\d+)', path.read_text()).group(1))
    h = int(re.search(r'"height":(\d+)', path.read_text()).group(1))
    tmp = SCRATCH / path.name.replace('.dc.html', '.html')
    localise(path, tmp)
    subprocess.run([CHROME, f'--user-data-dir={PROFILE}', '--no-first-run', '--headless=new', '--disable-gpu', '--hide-scrollbars', '--force-prefers-reduced-motion',
                    f'--window-size={w},{h}', f'--screenshot={SCRATCH / path.name.replace(".dc.html", ".png")}',
                    f'file://{tmp}'], capture_output=True, timeout=180)


DEFAULT_CHATS = kit.CHATS


def main(args):
    SCRATCH.mkdir(parents=True, exist_ok=True)
    (SCRATCH / 'av.png').write_bytes(AVATAR_FILE.read_bytes())
    (SCRATCH / 'av-chidi.png').write_bytes((HERE.parent.parent / 'mascots' / 'finance' / 'finance-avatar.png').read_bytes())
    want_png = '--png' in args
    groups = [a for a in args if not a.startswith('--')] or sorted(p.stem[5:] for p in HERE.glob('jobs_[tc]*.py'))
    for g in groups:
        mod = importlib.import_module(f'jobs_{g}')
        kit.set_assistant(getattr(mod, 'ASSISTANT', 'tola'))
        kit.CHATS = {**DEFAULT_CHATS, **getattr(mod, 'CHATS', {})}
        for job in mod.JOBS:
            for phone in (False, True):
                name = f'{job["id"]}-{"phone" if phone else "desktop"}.dc.html'
                title = f'{job["id"][:3]} {kit.NAME} · {job["title"]} · {"phone" if phone else "desktop"}'
                page(name, title, render_job(job, phone), 390 if phone else 1440, 1000, phone=phone)
                h = size(ROOT / name, phone)
                if want_png:
                    png(ROOT / name)
                print(f'{name} {h}')


if __name__ == '__main__':
    main(sys.argv[1:])

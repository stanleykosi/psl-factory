"""Builds project/canvas.json for the PM line stations canvas from the board files present.

The P01 boards (My work, the work page, Notifications) get page P1 after Overview. Each line gets its own page; its station boards sit in one row in station order. The F01 boards (Finance: Invoicing, i.e. the invoice line, Finance's Invoices page and a project's Money tab) get page F1 after the line pages. The A01 concept boards (Tola doing PM jobs from the chat) get page A1, desktop in a row with each phone under its concept. Run after adding boards.
"""
import json, re, pathlib, datetime

ROOT = pathlib.Path(__file__).parent / 'project'
LINES = {
    'L01': 'Log a received bid', 'L04': 'Engagement', 'L05': 'Planning', 'L06': 'Log an issue',
    'L07': 'Request a change', 'L08': 'Minutes', 'L09': 'Escalation', 'L10': 'Weekly report',
    'L11': 'Leadership report', 'L12': 'Emergency production fix', 'L13': 'Release readiness',
    'L14': 'Go-live acceptance', 'L15': 'Hypercare', 'L16': 'Support handover', 'L17': 'Project archive',
    'L18': 'Project closure',
}


HERE_JOBS = pathlib.Path(__file__).parent


def preview(path):
    m = re.search(r'"\$preview"\s*:\s*\{\s*"width"\s*:\s*(\d+)\s*,\s*"height"\s*:\s*(\d+)', path.read_text())
    return (int(m.group(1)), int(m.group(2))) if m else (1440, 1200)


def title(path):
    m = re.search(r'<title>(.*?)</title>', path.read_text(), re.S)
    return m.group(1).strip() if m else path.stem



# A canvas shows at most 40 pages. Merge related pages: the second page's boards go below the first's.
MERGES = [('a1', 'a2', 'A1 \u00b7 Assistant: concepts and AI-first chat'),
          ('c1', 'c2', 'C1 \u00b7 Chidi: Invoicing and collections'),
          ('c4', 'c5', 'C4 \u00b7 Chidi: Accounts, assets and schedules')]


def merge_pages(canvas):
    for keep, drop, name in MERGES:
        ids = [p['id'] for p in canvas['pages']]
        if drop not in ids or keep not in ids:
            continue
        kb = [b for b in canvas['boards'].values() if b.get('page') == keep]
        bottom = max((b['y'] + b['h'] for b in kb), default=0) + 400
        for b in canvas['boards'].values():
            if b.get('page') == drop:
                b['page'] = keep
                b['y'] += bottom
        canvas['pages'] = [dict(p, name=name) if p['id'] == keep else p for p in canvas['pages'] if p['id'] != drop]
    return canvas

def main():
    old = json.loads((ROOT / 'canvas.json').read_text()) if (ROOT / 'canvas.json').exists() else {}
    pages = [{'id': 'overview', 'name': 'Overview'}]
    boards, order = {}, []
    w, h = preview(ROOT / 'Main.dc.html')
    boards['Main.dc.html'] = {'x': 0, 'y': 0, 'w': w, 'h': h, 'page': 'overview', 'title': 'Overview', 'expand': 'fill'}
    order.append('Main.dc.html')
    p01 = sorted(ROOT.glob('P01-*.dc.html'))
    if p01:
        pages.append({'id': 'p1', 'name': 'P1 \u00b7 My work and the work page'})
        groups = {}
        for f in p01:
            groups.setdefault(f.name.split('-')[1].replace('mywork', 'a').replace('work', 'b').replace('notifications', 'c'), []).append(f)
        y = 0
        for g in sorted(groups):
            fs = sorted(groups[g], key=lambda p: p.name)
            desk = [f for f in fs if not f.name.endswith('-phone.dc.html')]
            x, xs, tallest = 0, {}, 0
            for f in desk:
                w, h = preview(f)
                boards[f.name] = {'x': x, 'y': y, 'w': w, 'h': h, 'page': 'p1', 'title': title(f), 'expand': 'fill'}
                order.append(f.name); xs[f.name.replace('-desktop.dc.html', '')] = x
                x += w + 80; tallest = max(tallest, h)
            py, ptall = y + tallest + 160, 0
            for f in fs:
                if f.name.endswith('-phone.dc.html'):
                    w, h = preview(f)
                    boards[f.name] = {'x': xs[f.name.replace('-phone.dc.html', '')], 'y': py, 'w': w, 'h': h, 'page': 'p1', 'title': title(f)}
                    order.append(f.name); ptall = max(ptall, h)
            y = py + ptall + 240
    for code, name in LINES.items():
        files = sorted(ROOT.glob(f'{code}-*.dc.html'), key=lambda p: (int(re.match(rf'{code}-[a-z]+-(\d+)', p.name).group(1)) if re.match(rf'{code}-[a-z]+-(\d+)', p.name) else 99, p.name))
        if not files:
            continue
        pid = code.lower()
        pages.append({'id': pid, 'name': f'{code[1:]} · {name}'})
        desk = [f for f in files if not f.name.endswith('-phone.dc.html')]
        x, xs, tallest = 0, {}, 0
        for f in desk:
            w, h = preview(f)
            boards[f.name] = {'x': x, 'y': 0, 'w': w, 'h': h, 'page': pid, 'title': title(f), 'expand': 'fill'}
            order.append(f.name); xs[f.name.replace('-desktop.dc.html', '')] = x
            x += w + 80; tallest = max(tallest, h)
        for f in files:
            if not f.name.endswith('-phone.dc.html'):
                continue
            w, h = preview(f)
            key = f.name.replace('-phone.dc.html', '')
            boards[f.name] = {'x': xs.get(key, x), 'y': tallest + 160, 'w': w, 'h': h, 'page': pid, 'title': title(f)}
            order.append(f.name)
            if key not in xs:
                x += w + 80
    f01 = sorted(ROOT.glob('F01-*.dc.html'), key=lambda p: (int(re.match(r'F01-[a-z]+-(\d+)[a-z]?-', p.name).group(1)) if re.match(r'F01-[a-z]+-(\d+)[a-z]?-', p.name) else 99, p.name))
    if f01:
        pages.append({'id': 'f1', 'name': 'F1 · Invoicing'})
        desk = [f for f in f01 if not f.name.endswith('-phone.dc.html')]
        x, xs, tallest = 0, {}, 0
        for f in desk:
            w, h = preview(f)
            boards[f.name] = {'x': x, 'y': 0, 'w': w, 'h': h, 'page': 'f1', 'title': title(f), 'expand': 'fill'}
            order.append(f.name); xs[f.name.replace('-desktop.dc.html', '')] = x
            x += w + 80; tallest = max(tallest, h)
        for f in f01:
            if f.name.endswith('-phone.dc.html'):
                w, h = preview(f)
                boards[f.name] = {'x': xs.get(f.name.replace('-phone.dc.html', ''), x), 'y': tallest + 160, 'w': w, 'h': h, 'page': 'f1', 'title': title(f)}
                order.append(f.name)
    a01 = sorted(ROOT.glob('A01-concept-*.dc.html'))
    if a01:
        pages.append({'id': 'a1', 'name': 'A1 \u00b7 Assistant: four concepts'})
        x, xs, tallest = 0, {}, 0
        for f in [f for f in a01 if f.name.endswith('-desktop.dc.html')]:
            w, h = preview(f)
            boards[f.name] = {'x': x, 'y': 0, 'w': w, 'h': h, 'page': 'a1', 'title': title(f), 'expand': 'fill'}
            order.append(f.name); xs[f.name.split('-')[2]] = x
            x += w + 80; tallest = max(tallest, h)
        for f in [f for f in a01 if f.name.endswith('-phone.dc.html')]:
            w, h = preview(f)
            boards[f.name] = {'x': xs.get(f.name.split('-')[2], x), 'y': tallest + 160, 'w': w, 'h': h, 'page': 'a1', 'title': title(f)}
            order.append(f.name)
    a02 = sorted(ROOT.glob('A02-assistant-*.dc.html'))
    if a02:
        pages.append({'id': 'a2', 'name': 'A2 \u00b7 Assistant: AI-first chat'})
        x, xs, tallest = 0, {}, 0
        for f in [f for f in a02 if f.name.endswith('-desktop.dc.html')]:
            w, h = preview(f)
            boards[f.name] = {'x': x, 'y': 0, 'w': w, 'h': h, 'page': 'a2', 'title': title(f), 'expand': 'fill'}
            order.append(f.name); xs[f.name.split('-')[2]] = x
            x += w + 80; tallest = max(tallest, h)
        for f in [f for f in a02 if f.name.endswith('-phone.dc.html')]:
            w, h = preview(f)
            boards[f.name] = {'x': xs.get(f.name.split('-')[2], x), 'y': tallest + 160, 'w': w, 'h': h, 'page': 'a2', 'title': title(f)}
            order.append(f.name)

    for code, pid, pname in (('O01', 'o1', 'O1 \u00b7 Overview: revenue, four concepts'), ('S01', 's1', 'S1 \u00b7 Setup: QuickBooks')):
        files = sorted(ROOT.glob(f'{code}-*.dc.html'))
        if not files:
            continue
        pages.append({'id': pid, 'name': pname})
        x, xs, tallest = 0, {}, 0
        for f in [f for f in files if f.name.endswith('-desktop.dc.html')]:
            w, h = preview(f)
            boards[f.name] = {'x': x, 'y': 0, 'w': w, 'h': h, 'page': pid, 'title': title(f), 'expand': 'fill'}
            order.append(f.name); xs[f.name[:-len('-desktop.dc.html')]] = x
            x += w + 80; tallest = max(tallest, h)
        for f in [f for f in files if f.name.endswith('-phone.dc.html')]:
            w, h = preview(f)
            boards[f.name] = {'x': xs.get(f.name[:-len('-phone.dc.html')], x), 'y': tallest + 160, 'w': w, 'h': h, 'page': pid, 'title': title(f)}
            order.append(f.name)

    for jf in sorted(HERE_JOBS.glob('jobs_[tc]*.py'), key=lambda f: (f.stem[5] == 'c', int(f.stem[6:]))):
        n = int(jf.stem[6:]); L = jf.stem[5].upper()
        gm = re.search(r"^GROUP = '(.*?)'", jf.read_text(), re.M)
        files = sorted(ROOT.glob(f'{L}{n:02d}-*.dc.html'), key=lambda f: (int(f.name.split('-')[1]), f.name))
        if not files or not gm:
            continue
        pid = f'{L.lower()}{n}'
        pages.append({'id': pid, 'name': gm.group(1).replace('\\u00b7', '\u00b7')})
        x, xs, tallest = 0, {}, 0
        for f in [f for f in files if f.name.endswith('-desktop.dc.html')]:
            w, h = preview(f)
            boards[f.name] = {'x': x, 'y': 0, 'w': w, 'h': h, 'page': pid, 'title': title(f), 'expand': 'fill'}
            order.append(f.name); xs[f.name.split('-')[1]] = x
            x += w + 80; tallest = max(tallest, h)
        for f in [f for f in files if f.name.endswith('-phone.dc.html')]:
            w, h = preview(f)
            boards[f.name] = {'x': xs.get(f.name.split('-')[1], x), 'y': tallest + 160, 'w': w, 'h': h, 'page': pid, 'title': title(f)}
            order.append(f.name)

    canvas = {
        'v': 3,
        'createdOnFiles': old.get('createdOnFiles', {'v': 1, 'at': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}),
        'title': 'PSL Factory · PM line stations',
        'launch': {'view': 'canvas', 'page': 'overview'},
        'pages': pages, 'boards': boards, 'order': order, 'notes': old.get('notes', {}),
        'designSystems': [{'title': 'PSL Factory', 'namespace': 'pslfactory', 'artifact': 'https://claude.ai/artifact/ALgwhfGiFdPVHCgfUQWNP6', 'version': '1794451525-fa9e', 'copiedAt': '2026-12-09T22:30:00Z'}],
    }
    merge_pages(canvas)
    (ROOT / 'canvas.json').write_text(json.dumps(canvas, indent=1, ensure_ascii=False))
    print(len(boards), 'boards on', len(pages), 'pages')


if __name__ == '__main__':
    main()

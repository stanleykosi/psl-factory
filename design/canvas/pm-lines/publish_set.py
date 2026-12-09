"""Rebuild canvas.json with only the given line codes (plus Main) and print the publish_files list for them."""
import json, pathlib, subprocess, sys
codes = sys.argv[1].split(',')
subprocess.run([sys.executable, 'build_canvas.py'], check=True)
c = json.load(open('project/canvas.json'))
keep = lambda k: k == 'Main.dc.html' or k[:3] in codes
c['boards'] = {k: v for k, v in c['boards'].items() if keep(k)}
c['order'] = [k for k in c['order'] if keep(k)]
used = {v['page'] for v in c['boards'].values()}
c['pages'] = [p for p in c['pages'] if p['id'] in used]
json.dump(c, open('project/canvas.json', 'w'), indent=1, ensure_ascii=False)
new = sys.argv[2].split(',') if len(sys.argv) > 2 else codes
root = pathlib.Path('project').resolve()
files = [{'as': 'project/canvas.json', 'path': str(root / 'canvas.json')}] + [
    {'as': 'project/' + k, 'path': str(root / k)} for k in c['order'] if k[:3] in new]
print(json.dumps(files))

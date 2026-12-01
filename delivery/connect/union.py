#!/usr/bin/env python3
"""Resolve append-only conflicts by keeping both sides (ours then theirs).
If the lines right after the conflict are a mock block's tail (drop/send/}), side ours gets its own copy of that tail,
because git aligns the shared tail of two adjacent mock blocks and drops one."""
import re, sys
ARR = re.compile(r"^(\s*const (\w+) = \[)(.*)(\];.*)$")
def merge_arrays(ours, theirs):
    oa = [l for l in ours if ARR.match(l)]; ta = [l for l in theirs if ARR.match(l)]
    if len(oa) != 1 or len(ta) != 1 or ARR.match(oa[0]).group(2) != ARR.match(ta[0]).group(2): return None
    mo, mt = ARR.match(oa[0]), ARR.match(ta[0])
    items = [x.strip() for x in mo.group(3).split(',') if x.strip()]
    items += [x.strip() for x in mt.group(3).split(',') if x.strip() and x.strip() not in items]
    line = mo.group(1) + ', '.join(items) + mo.group(4)
    rest = [l for l in ours if l is not oa[0]] + [l for l in theirs if l is not ta[0] and l not in ours]
    return rest + [line]
TAIL = ["// a dropped connection: the answer never arrives", "if (reply[0] === 'drop') return req.socket.destroy();", "return send(res, ...reply);", "}"]
for path in sys.argv[1:]:
    lines = open(path).read().split('\n')
    out = []; i = 0
    while i < len(lines):
        if lines[i].startswith('<<<<<<< '):
            j = lines.index('=======', i); k = next(n for n in range(j, len(lines)) if lines[n].startswith('>>>>>>> '))
            ours, theirs = lines[i+1:j], lines[j+1:k]
            after = [l.strip() for l in lines[k+1:k+5]]
            # tail may be missing the comment line
            if any(l.strip().startswith('if (') and l.strip().endswith('{') for l in ours):
                if after[:4] == TAIL:
                    ours = ours + lines[k+1:k+5]
                elif after[:3] == TAIL[1:]:
                    ours = ours + lines[k+1:k+4]
            merged = merge_arrays(ours, theirs)
            out += merged if merged is not None else ours + theirs; i = k + 1
        else:
            out.append(lines[i]); i += 1
    open(path, 'w').write('\n'.join(out))
    print('resolved', path)

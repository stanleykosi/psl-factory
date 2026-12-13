import json, re
from apps.policy.models import Configuration, RegisteredReference
from apps.core.models import Case
SEC = re.compile(r'(@[A-Za-z0-9.-]+\.[a-z]{2,}|://[^/\s]*:[^/\s]*@|\bsk-[A-Za-z0-9]{8,}|\b(?:\+?\d[\d\s().-]{8,}\d)\b|[A-Za-z0-9_\-]{40,})')
KEYSEC = re.compile(r'(secret|token_value|password|api_key|credential|authorization)', re.I)
redacted = []
def clean(v, path=''):
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if k in ('artifact_ref','ref','sha256','schema_ref'):
                out[k] = x
            elif KEYSEC.search(k):
                out[k] = '<REDACTED>'; redacted.append(path + '/' + k)
            else:
                out[k] = clean(x, path + '/' + k)
        return out
    if isinstance(v, list):
        return [clean(x, path) for x in v]
    if isinstance(v, str) and SEC.search(v) and not re.fullmatch(r'\d{4}-\d\d-\d\dT[\d:.+Z-]+', v) and not re.fullmatch(r'[0-9a-f]{64}', v) :
        redacted.append(path + ' :: ' + v[:0]); return '<REDACTED>'
    return v
res = []
cases = {c.pk: c for c in Case.objects.all()}
seen = {}
for cfg in Configuration.objects.all().order_by('case_id', 'component', 'revision'):
    seen.setdefault((cfg.case_id, cfg.component), []).append(cfg)
for (cid, comp), cfgs in seen.items():
    last = cfgs[-1]
    state = last.states.order_by('-pk').first().state
    active = None
    for c in reversed(cfgs):
        if c.states.order_by('-pk').first().state == 'active':
            active = c; break
    case = cases[cid]
    shown = active or last
    env = shown.envelope
    refs = []
    v = env.get('value')
    rr = []
    if isinstance(v, dict) and 'artifact_ref' in v: rr = [(v['artifact_ref'], v.get('artifact_version', 1))]
    elif isinstance(v, str) and comp.split('.')[0] in ('OPS',) and False: rr = []
    for ref, ver in rr:
        r = RegisteredReference.objects.filter(case_id=cid, ref=ref, version=ver).first()
        refs.append({'ref': ref, 'version': ver, 'content': clean(r.content, comp+'/ref') if r else None})
    res.append({'case': str(cid), 'case_kind': case.kind, 'synthetic': case.synthetic, 'component': comp,
        'latest_revision': last.revision, 'latest_state': state,
        'active_revision': active.revision if active else None,
        'effective_from': env.get('effective_from'), 'effective_until': env.get('effective_until'),
        'value': clean(env.get('value'), comp), 'refs': refs, 'slot_id': env.get('slot_id')})
cs = [{'id': str(c.pk), 'kind': c.kind, 'synthetic': c.synthetic} for c in cases.values()]
print('@@JSON@@' + json.dumps({'cases': cs, 'configs': res, 'redacted_paths': sorted(set(redacted))}, default=str) + '@@END@@')

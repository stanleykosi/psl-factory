import json, os
from collections import Counter
from apps.policy.models import Configuration, RegisteredReference
from apps.workflows.factory_models import FactoryWork, FactoryProgress
out = {}
out['env_presence'] = {k: (k in os.environ and bool(os.environ[k])) for k in ['OPENROUTER_MODEL','OPENROUTER_API_KEY','PSL_OPENROUTER_COORDINATION','PSL_INTEGRATION_PROFILE','PSL_NATIVE_FINANCE_PROFILE','PSL_STATION_SUITE','PSL_CONTACT_DELIVERY_V1','PSL_DJANGO_UI','PSL_UPLOAD_','PSL_PILOT_RUNTIME_IDENTITIES']}
hist = []
for cfg in Configuration.objects.filter(component__startswith='OPS.').order_by('case_id','component','revision'):
    states = [s.state for s in cfg.states.order_by('pk')]
    v = cfg.envelope.get('value')
    content = None
    if isinstance(v, dict) and 'artifact_ref' in v:
        r = RegisteredReference.objects.filter(case_id=cfg.case_id, ref=v['artifact_ref'], version=v.get('artifact_version',1)).first()
        content = r.content if r else None
    elif isinstance(v, dict):
        content = v
    if not isinstance(content, dict): continue
    keep = {k: content[k] for k in ('enabled','max_tokens','tokens_per_call','review_role','definition','max_steps','max_children','max_age_seconds','required_evidence_kinds','provider','finance_import_checks','coordinate_specialists','model','extraction_provider','mode') if k in content}
    if 'processes' in content: keep['n_processes'] = len(content['processes']); keep['processes'] = content['processes']
    if 'source_kinds' in content: keep['source_kinds'] = content['source_kinds']
    if 'roles' in content: keep['roles'] = content['roles']
    hist.append({'case': str(cfg.case_id), 'component': cfg.component, 'revision': cfg.revision, 'states': states, 'created': cfg.created_at.isoformat(), 'content': keep})
out['ops_history'] = hist
w = FactoryWork.objects.all()
out['works'] = {
 'total': w.count(),
 'by_status': dict(Counter(w.values_list('status', flat=True))),
 'by_definition_status': dict(Counter(f"{d}|{s}" for d, s in w.values_list('definition', 'status'))),
 'budget_limit_dist': dict(Counter(w.values_list('budget_limit', flat=True))),
 'near_budget': [{'id': x.pk, 'definition': x.definition, 'status': x.status, 'limit': x.budget_limit, 'used': x.budget_used, 'case': str(x.case_id)} for x in w.filter(budget_limit__gt=0) if x.budget_used >= 0.8 * x.budget_limit][:30],
 'finding_counts': dict(Counter(w.exclude(finding='').values_list('finding', flat=True)).most_common(25)),
}
out['progress_by_status'] = dict(Counter(FactoryProgress.objects.values_list('status', flat=True)))
print('@@JSON@@' + json.dumps(out, default=str) + '@@END@@')

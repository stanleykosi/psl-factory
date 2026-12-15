"""O01 dispatch for Finance reports. No document, identifier or amount leaves the workspace."""
import json
import os
from http.client import HTTPException
from urllib.error import HTTPError

from django.core.exceptions import PermissionDenied, ValidationError

from adapters import openrouter
from apps.documents.contracts import digest
from . import specialist_coordination, specialist_memory, specialists

PROCESSES = {'accounts':'F03', 'units':'F14', 'receivables':'F32', 'forecast':'F39'}


def route(job, checklist, *, local_only=False, expired=False):
    """Order typed tool calls using a closed vocabulary, never provider-supplied calculations."""
    process = PROCESSES[job.kind]
    roles = ['A03','A05']
    for role in roles:
        specialists.validate_selection([process],[role])
    statuses = {x['source']: x['status'] for x in checklist}
    model = None if local_only else specialist_coordination.enabled_model(job, os.getenv('OPENROUTER_MODEL'))
    local = dict(coordinator='O01', process=process, order=roles, source='local', receipts=[])
    if not model:
        return local
    try:
        for role in roles:
            specialist_memory.permission(job,role,process,'plan',model)
    except PermissionDenied:
        return local
    if expired:
        # The old worker might have paid for a call. Do not replay it or silently
        # turn the local checks into a completed, model-reviewed report.
        return dict(local, source='local_after_unverified_reply', failed_role='O01', unconfirmed=True)
    if not os.getenv('OPENROUTER_API_KEY'):
        return dict(local, source='local_after_unverified_reply', failed_role='O01', missing_credentials=True)
    receipts = []
    stage = 'O01'

    def consult(role, task, facts):
        answer, receipt, actual = openrouter.completion(model,task,json.dumps(facts),temperature=0,
            timeout=18,with_receipt=True)
        receipts.append({'role':role,'generation':receipt,'model':actual})
        if (not isinstance(answer,dict) or not receipt or not actual
                or any(row['generation'] == receipt for row in receipts[:-1])):
            raise ValueError()
        return answer

    try:
        plan = consult('O01',
            'Return JSON {"order":["A03","A05"]} or the reverse. Prioritise A03 investigation when '
            'sources are missing or incomplete. Otherwise prioritise A05 arithmetic verification.',
            {'report':job.kind,'sources':statuses})
        order = plan.get('order')
        if set(plan) != {'order'} or not isinstance(order,list) or sorted(order)!=roles:
            raise ValueError()
        ranked = {}
        for role in order:
            stage = role
            investigation = role=='A03'
            required = [s for s,state in statuses.items() if (state!='received')==investigation]
            task = ('Rank the eligible inputs by investigation priority.' if investigation
                    else 'Rank the eligible inputs in calculation order, prerequisites first.')
            advice = consult(role, task+' Return one JSON object with a single field "keys". '
                             'Its value must be a permutation of eligible_keys with every string copied exactly '
                             'once. Use an empty array only if eligible_keys is empty. Do not infer other inputs.',
                             {'report':job.kind,'eligible_keys':required,
                              'statuses':{key:statuses[key] for key in required}})
            keys = advice.get('keys')
            if (set(advice) != {'keys'} or not isinstance(keys,list) or not all(isinstance(key,str) for key in keys)
                    or sorted(keys)!=sorted(required)):
                raise ValueError()
            ranked[role] = keys
        return dict(local,order=order,priority=ranked,source='openrouter',receipts=receipts)
    except HTTPError as exc:
        # Keep only the status, never response content or authorization headers.
        exc.close()
        return dict(local,source='local_after_unverified_reply',receipts=receipts,provider_status=exc.code,failed_role=stage)
    except (ValueError,TypeError,KeyError,HTTPException,OSError,ConnectionError,RuntimeError):
        # A missing provider receipt is never a reason to repeat the same paid operation.
        return dict(local,source='local_after_unverified_reply',receipts=receipts,failed_role=stage)


def investigate(run, routing):
    inputs = run.checklist()
    gaps = {x['source']: x['gaps'] for x in inputs if x['status']!='received'}
    priority = routing.get('priority',{}).get('A03',[])
    names = {x['source']:x['title'] for x in inputs}
    return [dict(source=s,title=names[s],actions=gaps[s]) for s in
            dict.fromkeys(priority+list(gaps)) if s in gaps]


def verify(run, routing):
    """Reconcile the completed tool outputs locally. Do not treat absent balances as zero."""
    if routing['process']!=PROCESSES[run.kind] or sorted(routing['order'])!=['A03','A05']:
        raise ValidationError('The report routing changed. Start preparation again.')
    checks = run.result['checks']
    inputs = run.checklist()
    receipts = []
    for role in routing['order']:
        if role=='A03':
            findings = investigate(run,routing)
            result = findings
        else:
            order = routing.get('priority',{}).get('A05',[])
            versions = {k:b.pk for k,b in run.batches.items() if b}
            if any(k not in versions for k in order):
                raise ValidationError('Check which files are current.')
            result = {'versions': [(k,versions[k]) for k in dict.fromkeys(order+list(versions))],
                      'figures': [(f['key'],f['amount']) for f in run.result['figures']], 'checks':checks}
        receipts.append({'role':role,'result':digest(result),'pin':run.pin})
    discrepancies = [c for c in checks if not c['passed'] and c['difference'] is not None]
    if {x['source'] for x in findings}!={x['source'] for x in inputs if x['status']!='received'}:
        raise ValidationError('Source coverage changed. Check the latest files.')
    return dict(routing=routing, tools=receipts, gaps=findings, differences=discrepancies,
                checks=len(checks),passed=sum(c['passed'] for c in checks),pin=run.pin)

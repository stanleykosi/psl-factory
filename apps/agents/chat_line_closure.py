"""Closure exceptions, exact report review and Finance notification inventory."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.core.factory_api import closure, delivery, documents, reviews
from apps.identity.factory_access import role_managed
from apps.identity.services import can
from apps.pmo import delivery as native_delivery
from apps.workflows import factory_closure

from .chat_line_actions import VERDICTS, recorded
from .chat_line_inputs import source_rows
from .chat_line_reviews import decision, show
from .chat_line_tools import Unavailable, invoke
from .chat_types import Reply

LINE = factory_closure.DEFINITION
ACTIONS = {
    'preview': r'(?:show|check|review|read) (?:me )?(?:the |this )?(?:project )?closure',
    'replace': r'(?:replace|correct|revise|supply|record|add) (?:the |a |this )?(?:project )?closure report',
    'inputs': r'(?:update|select|correct|supply|choose|change) (?:the |this )?(?:project )?closure (?:inputs|sources|template|retrospective)',
    'restart': r'restart (?:the |this )?(?:project )?closure',
    **{f'{v}_document': rf'{v} (?:the |this )?(?:project )?closure (?:report|document)' for v in VERDICTS},
    **{f'{v}_closure': rf'{v} (?:the |this )?(?:project )?closure' for v in VERDICTS},
}
LABELS = {'template_id': 'Closure template', 'retrospective_id': 'Retrospective', 'report_evidence_id': 'PM report'}
FINANCE = 'closure_finance'
FINANCE_CHECK = 'closure_finance_check'
FINANCE_TITLE = {FINANCE: 'Confirm milestone inventory', FINANCE_CHECK: 'Check milestone inventory'}


def proof(f, items):
    rows = [(r['id'], f"{r['kind'].replace('_', ' ')} · v{r['version']} · #{r['id']}") for r in items]
    if can(f.actor, f.case, 'evidence.add'):
        rows.insert(0, (None, 'Use my note as evidence', 'note', 'my note'))
    return f.choose('evidence_id', 'Evidence', rows, auto=False)


def finance(f):
    """This also works before the PM starts closure. Require live Finance authority."""
    cid = f.state['case_id']
    panel = f.read(delivery.overview, cid)
    choices = [(row['id'], row['reference']) for row in panel['support_dossiers']]
    dossier = f.choose('dossier_id', 'Project delivery', choices)
    details = f.read(closure.finance_options, cid, dossier)
    facts = [(f"Milestone #{m['milestone_id']}", f"Finance receipt #{m['receipt_id']}") for m in details['milestones']]
    f.facts.extend(facts)
    if not facts and not details['finding']:
        f.facts.append(('Milestones', 'No milestone notifications on record'))
    blocked = details['finding']
    if details['confirmation_id']:
        blocked = 'The complete inventory already has a current Finance confirmation.'
    if not blocked:
        try:
            native_delivery.ensure_open(native_delivery.dossier_for(f.case, dossier))
        except (PermissionDenied, ValidationError):
            blocked = 'I can’t confirm this inventory on a closed or superseded delivery.'
    if f.state['action'] == FINANCE_CHECK or blocked:
        rows = [f'{k} · {v}' for k, v in f.facts]
        rows.append(blocked or 'The Finance confirmation covers the complete inventory. It doesn’t waive debt or close the project.')
        return Reply('\n'.join(rows), title=f.title, status='Inventory check', links=f.links, state=f.state,
                     suggestions=[] if blocked else [FINANCE_TITLE[FINANCE]])
    body = dict(revision=details['revision'], milestone_ids=[r['milestone_id'] for r in details['milestones']],
                inventory_complete=True, evidence_id=proof(f, details['proofs']),
                note=f.field('note', 'Finance note', 'How did you verify that every milestone and its notification are included?'))
    f.confirm('Confirm complete inventory', [body, details], 'You’re attesting to the entire inventory shown below, including any '
              'absence of milestones. This does not confirm payment, waive debt or close the project.')
    invoke(f.actor, closure.finance_confirmation, cid, dossier, body=body)
    return Reply('I recorded the Finance confirmation. PMO still needs to complete the closure checks.', status='Recorded',
                 title=f.title, links=f.links, state=dict(flow='project', case_id=cid, action=FINANCE),
                 suggestions=[FINANCE_TITLE[FINANCE_CHECK]])


def available(f, row, panel, station):
    options = {}
    if station['can_restart']:
        options['restart'] = 'Restart closure'
    if station['can_correct'] and row.status not in ('cancelled', 'followup_needed'):
        options['replace'] = 'Replace closure report'
        if can(f.actor, f.case, 'factory.start'):
            options['inputs'] = 'Update closure inputs'
    version = station['document']
    if not version:
        return options
    try:
        doc = f.read(documents.preview, f.state['case_id'], version.pk)
    except (PermissionDenied, Http404):
        return options
    f.facts.append(('Document', f"{doc['title']} · v{doc['version']} · {doc['audience']}"))
    f.facts.extend((s['field'], s['text']) for s in doc['preview'])
    if not doc['current']:
        return options
    for v in station['review_verdicts']:
        if panel.get('review') and panel['review']['version_id'] == version.pk:
            options[v+'_document'] = v.title() + ' closure report'
    choice = panel.get('decision')
    if choice and choice['version_id'] == version.pk and (choice['proofs'] or can(f.actor, f.case, 'evidence.add')):
        for v in station['verdicts']:
            if v not in choice['verdicts']:
                continue
            if v == 'approve' and version.created_by_id == f.actor.pk and role_managed(f.actor):
                continue
            options[v+'_closure'] = v.title() + ' project closure'
    return options


def update(f, station, body, action):
    work_id = f.state['work_id']
    inputs = station['data']['inputs']
    if action == 'restart':
        reason = f.field('reason', 'Instruction', 'What has changed since this closure work stopped?')
        f.confirm('Confirm closure restart', [body, inputs, reason], 'I’ll restart this stopped closure instruction with its existing sources.')
        factory_closure.restart(f.actor, work_id, body['expected_revision'], body['case_revision'], reason)
        return recorded(f, 'I restarted the closure checks.', suggestions=['Show closure checklist'])
    if action == 'replace':
        endpoint = closure.replace_report
        previous = inputs['report_evidence_id']
        if previous:
            f.facts.append(('Replaces', f'PM report #{previous}'))
        body.update(previous_evidence_id=previous,
                    report_text=f.field('report_text', 'New report', 'Paste the corrected PM report for a fresh review.', max_len=16000),
                    source_reference=f.field('source_ref', 'Source reference', 'Where is the source copy recorded?', max_len=160))
    else:
        endpoint = closure.update_inputs
        names = [(key, label) for key, label in LABELS.items()]
        field = f.choose('kind', 'Closure input', names, auto=False)
        choices = [(r['id'], r['label']) for r in source_rows(f, 'inputs.' + field) if r['id'] != inputs[field]]
        body[field] = f.choose(field, LABELS[field], choices, auto=False)
    body['reason'] = f.field('reason', 'Reason', 'Why should I record this correction?')
    f.confirm('Confirm closure correction', [body, inputs], 'I’ll keep the existing history and request fresh checks on the corrected source.')
    invoke(f.actor, endpoint, work_id, body=body)
    return recorded(f, 'I saved the correction. The updated report needs a fresh check before approval.', suggestions=['Show closure checklist'])


def apply(f, action, row):
    station = factory_closure.projection(f.actor, row, include_execution=False)
    dossier = station['dossier']
    panel = f.read(closure.checklist, f.state['case_id'], dossier.pk)
    f.state['closure_head'] = row.source_head_id
    body = dict(expected_revision=row.revision, case_revision=panel['revision'])
    options = available(f, row, panel, station)
    for check in panel['checks']:
        f.facts.append((check['title'], check['finding'] or check['summary']))
    debt = panel.get('debt')
    if debt:
        for item in debt['items']:
            amount = item['owed'] if item['owed'] is not None else 'Unknown'
            f.facts.append((item['reference'], f"{item['currency']} {amount} owed · {item['basis']}"))
        if debt['limited']:
            f.facts.append(('Balances', 'Partial list. Check project billing for the rest.'))
    if action == 'preview':
        rows = [f'{k} · {v}' for k, v in f.facts]
        if station['needs_correction']:
            rows.append('The earlier decision requires a corrected report before approval.')
        if station['finding']:
            rows.append(station['finding'])
        rows.append('Closing a project leaves its debts and payment controls in place.')
        status = 'Closure recorded' if panel['recorded_closure_id'] else 'Closure checks'
        suggestions = list(options.values())
        if not panel['recorded_closure_id'] and can(f.actor, f.case, 'meeting.read'):
            if panel.get('retrospective_url'):
                suggestions.append('Show project retrospective')
            elif can(f.actor, f.case, 'meeting.record'):
                suggestions.append('Record a project retrospective')
        return show(f, '\n'.join(rows), status=status, suggestions=suggestions)
    if action in VERDICTS:
        action += '_document' if station['pending_review'] else '_closure'
    if action not in options:
        if station['needs_correction']:
            raise Unavailable('This version was returned. A corrected report and fresh review are required before approval.')
        raise Unavailable(station['finding'] or 'I can’t record this step. Check the closure checklist and your current role.')
    if action in ('replace', 'inputs', 'restart'):
        return update(f, station, body, action)
    verdict, _, target = action.partition('_')
    body.update(kind=target, version_id=station['document'].pk, verdict=verdict)
    if target == 'closure':
        f.facts.append(('Decision scope', 'Project closure. Outstanding debts and payment controls remain in place.'))
        body['evidence_id'] = proof(f, panel['decision']['proofs'])
    else:
        f.facts.append(('Decision scope', 'Report review only. Project closure requires a separate decision.'))
    body['note'] = f.field('note', 'Rationale', 'What did you verify, and why are you making this decision?')
    decision(f, verdict, body, f.state['reads'])
    invoke(f.actor, reviews.review, row.pk, body=body)
    return recorded(f, 'I recorded your decision on this closure report.' if target == 'document' else
                    'Your closure decision is recorded. Check progress for the final project state.',
                    suggestions=['Show closure checklist'])

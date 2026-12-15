"""Human emergency decisions, past implementation evidence and review through P61/P62."""
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.factory_api import emergency, reviews
from apps.identity.services import can, require
from apps.pmo import emergencies
from apps.policy.services import decision_authority
from apps.workflows import factory_emergency

from . import chat_line_followups
from .chat_line_actions import VERDICTS, recorded
from .chat_line_reviews import decision, show, versions
from .chat_line_tools import Unavailable, flag, invoke, normal, past
from .chat_types import link

LINE = 'pmo-emergency/v1'
ACTIONS = {
    **chat_line_followups.ACTIONS,
    'preview': r'(?:show|review|check|download|read) (?:me )?(?:the |this )?(?:emergency|incident report|retrospective)',
    'authorize': r'(?:pre ?)?authori[sz]e (?:this |the )?emergency',
    'capture_outcome': r'(?:record|log|capture) (?:the |this )?(?:actual )?(?:emergency|incident) (?:outcome|implementation)',
    'record_review': r'(?:record|log) (?:the |an? )?(?:emergency|post implementation) review',
    'reconcile_retrospective': r'reconcile (?:this |the )?(?:emergency )?retrospective',
    **{f'{v}_{target}': rf'{v} (?:the |this )?{pattern}' for v in VERDICTS for target, pattern in [
        ('retrospective', '(?:emergency )?retrospective'), ('report', 'emergency report'),
        ('incident', 'emergency(?: request| pre ?authori[sz]ation)?')]},
}


def affected(text):
    if not text.isdecimal() or not 0 <= int(text) <= 2**31 - 1:
        raise ValueError
    return int(text)


def proof(f, panel, action):
    kind = emergency.HUMAN_ACTIONS[action][1]
    rows = [(p['id'], f"{kind.replace('_', ' ')} · v{p['version']} · #{p['id']}")
            for p in panel['evidence'] if p['kind'] == kind]
    if can(f.actor, f.case, 'evidence.add'):
        rows.append((None, 'Use my note as evidence', 'my note', 'note'))
    return f.choose('evidence_id', 'Evidence', rows, auto=not rows or rows[0][0] is None,
                    prompt='What supports this entry?', empty='This step needs evidence for the selected incident.')


def allowed(f, panel, row):
    """Intersect the live station controls with the selected profile and current authority."""
    result, actions = {}, panel['actions']
    if panel['report']:
        for v in panel['review_verdicts']:
            result[v+'_report'] = v.title() + ' emergency report'
    if panel['stage'] == 'preauthorization' and not panel['recorded_authorizations'] and not panel['recorded_outcomes']:
        if 'preauthorization_decision' in actions:
            for v in VERDICTS:
                if any(v in r['verdicts'] for r in panel['options']):
                    result[v+'_incident'] = v.title() + ' emergency request'
        if 'authorize' in actions and not panel['options']:
            try:
                emergencies.preauthorization_inputs(f.case, factory_emergency.source(row, f.actor)[0])
                result['authorize'] = 'Authorise emergency'
            except (ValidationError, PermissionDenied):
                pass
    if 'capture_outcome' in actions and not panel['recorded_outcomes']:
        result['capture_outcome'] = 'Record emergency outcome'
    roles = {}
    if panel['stage'] == 'retrospective' and panel['outcome_id']:
        outcome = emergencies.outcome_for(f.case, panel['outcome_id'])
        if 'record_review' in actions:
            result['record_review'] = 'Record emergency review'
        if 'retrospective_decision' in actions and outcome.reviews.exists():
            for v in VERDICTS:
                for role in ('Product', 'Engineering Lead'):
                    try:
                        decision_authority(f.actor, f.case, role, v)
                    except (PermissionDenied, ValidationError):
                        continue
                    result[v+'_retrospective'] = v.title() + ' retrospective'
                    roles.setdefault(v, []).append((role, role))
        if 'reconcile_retrospective' in actions:
            try:
                emergencies.retrospective_inputs(f.case, outcome)
                result['reconcile_retrospective'] = 'Reconcile retrospective'
            except (ValidationError, PermissionDenied):
                pass
    return result, roles


def apply(f, action, row):
    panel = f.read(emergency.detail, row.pk)
    require(f.actor, f.case, 'emergency.read')
    options, roles = allowed(f, panel, row)
    f.facts.extend([('Service', panel['module']), ('Incident', panel['incident'] or 'No public incident description'),
                    ('Plan', panel['plan']), ('Critical production', flag(panel['critical_production'])), ('P1', flag(panel['p1']))])
    f.facts.extend((d['role'], d['verdict'].title()) for d in panel['decisions'])
    if panel['outcome_id']:
        impact = panel['outcome_impact'] or {}
        customers = impact.get('customers_affected')
        f.facts.extend([('Implemented', panel['implemented_at'] or 'Unknown'), ('Outcome', panel['outcome_note'] or 'Unknown'),
                        ('Customers affected', customers if customers is not None else 'Unknown'),
                        ('Side effects', impact.get('side_effects') or 'Unknown')])
    if action in chat_line_followups.ACTIONS:
        return chat_line_followups.apply(f, action, panel['outcome_id'])
    if panel['outcome_id']:
        options['list_followups'] = chat_line_followups.LIST
    report = panel['report']
    if report:
        f.links.append(link('Download emergency report', report['pdf_url'], True))
        f.facts.extend((s['heading'], s['text']) for s in report['sections'])
    if action == 'preview':
        text = [f'{k} · {v}' for k, v in f.facts]
        if panel['options']:
            text.append('Available decisions · ' + ', '.join(d['role'] for d in panel['options']))
        if panel['finding']:
            text.append(panel['finding'])
        text.append('An emergency decision records authority only. Deployment is separate.')
        return show(f, '\n'.join(text), suggestions=options.values(), status=panel['stage'].title())
    if action in VERDICTS:
        action += {'preauthorization': '_incident', 'retrospective': '_retrospective', 'report': '_report'}.get(panel['stage'], '')
    if action not in options:
        raise Unavailable(panel['finding'] or 'I can’t record that step for this incident with your current role.')
    body = dict(**versions(panel), profile_id=panel['profile_id'])
    verdict, _, target = action.partition('_')
    effect = options[action]
    operation = emergency.command
    if verdict in VERDICTS:
        body['verdict'] = verdict
        if target == 'incident':
            step = 'preauthorization_decision'
            choice = f.choose('role', 'Decision role', [
                (r['role'], f"{r['role']} · acting as {r['authority_role']}", r['role'])
                for r in panel['options'] if verdict in r['verdicts']])
            body.update(role=choice, authority_role=next(r['authority_role'] for r in panel['options'] if r['role'] == choice))
        elif target == 'retrospective':
            step = 'retrospective_decision'
            body['role'] = f.choose('role', 'Retrospective role', roles[verdict])
        else:
            operation, step = reviews.review, 'document'
            body.pop('profile_id')
            body.update(version_id=panel['document_version_id'], kind='document')
    else:
        step = action
    if operation == emergency.command:
        body['action'] = step
    if action == 'capture_outcome':
        body.update(
            implemented_at=f.field('implemented_at', 'Implemented at', 'When did it actually happen? Give the date and time in WAT.', parse=past),
            customers_affected=f.field('customers_affected', 'Customers affected', 'How many customers were affected? Say “unknown” if you don’t know.', skip=True, parse=affected, max_len=10),
            side_effects=f.field('side_effects', 'Side effects', 'What side effects were observed? Say “unknown” to leave this open.',
                                 parse=lambda text: None if normal(text) in ('unknown', 'skip') else text))
        effect = 'Record the actual implementation. This cannot grant retrospective authorisation'
    if step != 'document' and emergency.HUMAN_ACTIONS[step][1]:
        body['evidence_id'] = proof(f, panel, step)
    if step not in ('authorize', 'reconcile_retrospective'):
        body['note'] = f.field('note', 'Note', 'What should I record under your name for this step?', max_len=4000)
    if verdict in VERDICTS:
        f.facts.append(('Step', options[action]))
        decision(f, verdict, body, panel)
    else:
        f.confirm({'authorize': 'Confirm emergency authorisation', 'capture_outcome': 'Confirm outcome',
                   'record_review': 'Confirm review', 'reconcile_retrospective': 'Confirm retrospective'}[step],
                  [body, panel], effect + '. This will not deploy a change.')
    invoke(f.actor, operation, row.pk, body=body)
    return recorded(f, 'I recorded your emergency decision.' if verdict in VERDICTS else {
        'authorize': 'Emergency preauthorisation is recorded. No deployment was dispatched.',
        'capture_outcome': 'I recorded the implementation and impact. The post-implementation review is separate.',
        'record_review': 'The post-implementation review is recorded. Retrospective decisions are separate.',
        'reconcile_retrospective': 'The retrospective has been reconciled. Check progress for the report and its receipts.',
    }[step], suggestions=['Show emergency'])

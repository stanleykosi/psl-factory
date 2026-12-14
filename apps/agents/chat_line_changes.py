"""P56–P60. Impact, human authority, receipts and signatures stay separate."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.utils import timezone

from apps.core.factory_api import changes, commercial, corrections, delivery
from apps.documents import design_review
from apps.identity.services import can, require
from apps.pmo import change_deciders, change_execution, change_impacts, changes as domain
from apps.pmo import commercial as pricing
from apps.pmo.models import DeliveryDossier
from apps.workflows import factory_change

from .chat_line_actions import VERDICTS, recorded
from .chat_line_attestations import collect
from .chat_line_reviews import decision, evidence, show, versions
from .chat_line_tools import Unavailable, flag, invoke, normal

LINE = 'pmo-change/v1'
ACTIONS = {
    'preview': r'(?:show|check|review|read) (?:me )?(?:the |this )?change(?: impact| request| decisions| notice| execution)?',
    'assess': r'assess (?:the |this )?change|(?:record|submit) (?:the |my )?change (?:impact|assessment)',
    'authorize': r'authori[sz]e (?:the |this )?change',
    'select_auth': r'(?:use|select|attach) (?:the |this )?change authori[sz]ation',
    'execution': r'(?:record|update|add) (?:the |this )?change (?:execution|implementation|progress|evidence)',
    'close': r'close (?:this |the )?change|record (?:the |signed )?change closure',
    'restart': r'restart (?:this |the )?change',
    'operate_delivery': r'retry (?:the |this )?change (?:delivery|notice)',
    **{f'{v}_document': rf'{v} (?:the |this )?change (?:notice|document|go live)' for v in VERDICTS},
    **{f'{v}_change': rf'{v} (?:the |this )?change' for v in VERDICTS},
}
EXECUTION = {
    'plan_updated': ('Updated plan', 'change.manage', 'plan', ''),
    'implemented': ('Implementation', 'change.progress:Engineering', 'change_implementation', 'plan_updated'),
    'testing_validated': ('Testing validated', 'change.progress:QA', 'change_validation', 'implemented'),
    'documentation_updated': ('Documentation updated', 'change.manage', 'document', ''),
}
IMPACT = {'discipline': 'Team impact', 'timeline': 'Timeline', 'cost_resource': 'Cost and resources',
          'risk': 'Risks', 'dependency': 'Dependencies'}


def describe(f, panel, source):
    f.facts.extend([('Change', f"{source['reference']} · v{source['number']} · {source['category']}"),
                    ('Module', source['module']), ('Request', source['description'])])
    for item in panel['impact']:
        value = item['status']
        if item['assessment_id']:
            value += (f" · {item['summary'] or 'No team summary'} · cost {flag(item['cost_impact'])}"
                      f" · timeline {flag(item['timeline_impact'])} · client facing {flag(item['client_facing'])}")
            if item['effort']:
                value += f" · {item['effort']} person-days"
        f.facts.append((item['team'], value))
    f.facts.extend((item['role'] + ' decision', item['status']) for item in panel['decisions'])
    if panel['repricing_note']:
        f.facts.append(('Price', panel['repricing_note']))
    if panel['authorization_id']:
        f.facts.append(('Selected authorisation', f"#{panel['authorization_id']}"))
    for doc in panel['documents']:
        status = 'Delivery recorded' if doc['receipt_ids'] else 'No delivery receipt'
        f.facts.append((doc['purpose'].replace('_', ' ').title(), f"Version #{doc['id']} · {status}"))


def controlled_document(actor, row, purpose, pk):
    require(actor, row.case, 'document.read')
    version = factory_change.document(row, purpose)
    if not version or version.pk != pk or version.document.case_id != row.case_id:
        raise PermissionDenied
    design_review.sources_for(row.case, version)
    return version


def present_document(f, row, doc):
    version = controlled_document(f.actor, row, doc['purpose'], doc['id'])
    f.state['change_document'] = [doc['purpose'], version.pk, version.payload_sha256]
    f.facts.append(('Document', f'{version.document.title} · v{version.number} · {version.audience}'))
    f.facts.extend((s['heading'], s['text']) for s in version.payload['sections'])


def scope_items(f, *, implemented=False):
    def parse(value):
        if normal(value) in ('unknown', 'skip'):
            return None
        values = [x.strip() for x in re.split(r'[\n,]', value) if x.strip()]
        try:
            if values:
                return change_impacts.inventory(values)
        except ValidationError:
            pass
        raise ValueError
    label = 'Actually implemented' if implemented else 'Proposed scope'
    return f.field('scope_items', label, f'{label} · enter the item references separated by commas, or say “unknown”.', parse=parse)


def effort(value):
    try:
        return change_impacts.effort_value(value)
    except ValidationError:
        raise ValueError from None


def assess(f, panel):
    name = f.choose('contributor', 'Team', [(n, n) for n in panel['assessors']])
    body = dict(contributor=name, outputs=None, effort_person_days=None, scope_items=None, production_impact=None, proof_upload=None)
    questions = [('cost_impact', 'Cost impact'), ('timeline_impact', 'Timeline impact'), ('client_facing', 'Client facing')]
    if name == 'Infra':
        questions.append(('production_impact', 'Production impact'))
    for field, label in questions:
        body[field] = f.choose(field, label, [(True, 'Yes'), (False, 'No'), (None, 'Unknown')],
                               prompt=f'{name} · {label.lower()}? Leave this unknown if the team hasn’t confirmed it.')
    if panel['category'] == 'Normal':
        if name == 'Engineering':
            body['scope_items'] = scope_items(f)
        body['outputs'] = {key: f.field(key, label, f'{name} · {label}. What did the owner report? Say “unknown” to leave this open.',
                                        parse=lambda text: None if normal(text) in ('unknown', 'skip') else text)
                           for key, label in IMPACT.items()}
        body['effort_person_days'] = f.field('effort_person_days', 'Person-days', 'How many person-days? You can say “unknown”.',
                                            skip=True, parse=effort)
    body['evidence'] = evidence(f, panel['evidence'])
    upload = panel['category'] == 'Normal' and can(f.actor, f.case, 'evidence.add')
    prompt = 'What should accompany the assessment?' + (' You can attach a private PDF with the note.' if upload else '')
    body['note'] = f.field('note', 'Assessment note', prompt, upload=upload)
    if f.state.get('attachments'):
        if not upload:
            raise Unavailable('Only a Normal change can include a private owner assessment PDF.')
        body['proof_upload'] = f.uploaded('proof_upload', 'Assessment proof', ('.pdf',), 'Attach the assessment PDF.').pk
    return body


def decision_rows(panel, verdict):
    return [(r['role'], r['role']) for r in panel['decisions']
            if verdict in r['verdicts'] and r['status'] not in ('Approved', 'Rejected')]


def decide(f, panel, verdict):
    role = f.choose('role', 'Deciding as', decision_rows(panel, verdict))
    roles = change_deciders.roles_to_record(f.actor, f.case, role, verdict, [r['role'] for r in panel['decisions']])
    f.facts.append(('Roles covered by this decision', ', '.join(roles)))
    return dict(role=role, verdict=verdict, evidence=evidence(f, panel['evidence']),
                note=f.field('note', 'Rationale', 'What did you check, and why are you making this decision?'))


def commercial_input(f, panel, source):
    if not panel['commercial_required']:
        return None
    revision_id = f.read(commercial.desk, f.state['case_id'])['current_revision_id']
    if revision_id:
        revision = pricing.current_revision(f.case, revision_id)
        if revision.context_id == source['evidence_id'] and not pricing.terminal(revision):
            pricing.valid_approvals(revision)
            return revision_id
    raise Unavailable('Cost has changed. I need the approved, current commercial revision that cites this change request.')


def select_authorisation(f, row, panel):
    version, data = factory_change.source(row, f.actor)
    selected = f.choose('authorization_id', 'Authorisation', [
        (pk, f'Authorisation #{pk}') for pk in panel['authorization_choices'] if pk != panel['authorization_id']])
    values = dict(data['inputs'], authorization_id=selected)
    body = dict(line=LINE, **versions(panel), source=dict(version_id=version.pk, inputs=values),
                reason=f.field('reason', 'Reason', 'Why should I use this authorisation?'))
    f.confirm('Confirm selection', body, 'I’ll bind this exact authorisation to the change and retain the current report template.')
    invoke(f.actor, corrections.correct, row.pk, body=body)
    return recorded(f, 'I selected this authorisation. The coordinator can now check the change notice.',
                    suggestions=['Show change impact'])


def executions(f, panel):
    if panel['stage'] != 'execution' or not panel['authorization_id']:
        return []
    auth = change_execution.get_authorization(f.case, panel['authorization_id'])
    prior = set(auth.execution.values_list('kind', flat=True))
    kinds = {item['kind'] for item in panel['evidence']}
    return [(key, label, key, proof) for key, (label, grant, proof, previous) in EXECUTION.items()
            if (not previous or previous in prior) and proof in kinds and can(f.actor, f.case, grant)
            and (key != 'plan_updated' or panel['category'] != 'Normal' or can(f.actor, f.case, 'evidence.add'))]


def execution(f, panel):
    kind = f.choose('kind', 'Execution step', executions(f, panel), auto=False)
    proof = EXECUTION[kind][2]
    body = dict(kind=kind, evidence=evidence(f, panel['evidence'], kind=proof), scope_items=None, dossier_id=None, candidate_id=None)
    if kind == 'implemented' and panel['category'] == 'Normal':
        body['scope_items'] = scope_items(f, implemented=True)
        auth = change_execution.get_authorization(f.case, panel['authorization_id'])
        if change_impacts.authorized_details(auth)['Infra'].impact_details['production_impact']:
            dossiers = f.read(delivery.overview, f.state['case_id'])['support_dossiers']
            pk = f.choose('dossier_id', 'Production release', [(r['id'], r['reference']) for r in dossiers], auto=False,
                          optional=True, prompt='Which release covers this implementation? Skip if unknown. Readiness will remain open.')
            if pk:
                candidate = DeliveryDossier.objects.get(case=f.case, pk=pk).candidate_id
                body.update(dossier_id=pk, candidate_id=candidate)
    body['note'] = f.field('note', 'Evidence note', 'What did you verify with this evidence?')
    return body


def close(f, panel):
    receipts = [(pk, f"Receipt #{pk} · go-live document #{doc['id']}") for doc in panel['documents']
                if doc['purpose'] == 'go_live' for pk in doc['receipt_ids']]
    body = dict(receipt_id=f.choose('receipt_id', 'Delivered version', receipts),
                operation_key=f.state['request_key'], mode='signed')
    body.update(collect(f, panel['evidence']))
    body['note'] = f.field('note', 'PM attestation', 'What should accompany your attestation of both signatures on this delivered version?')
    return body


def options(f, panel, row, source):
    result = {}
    if panel['can_restart'] and source['current'] and not panel['closure_id']:
        result['restart'] = 'Restart change'
    if any(j['can_retry'] for j in panel['jobs']):
        result['operate_delivery'] = 'Retry change delivery'
    if (not source['current'] or row.status in ('verified', 'cancelled', 'followup_needed') or row.cancel_requested
            or panel['closure_id'] or row.lease_until and row.lease_until > timezone.now()):
        return result
    if panel['stage'] in ('impact', 'authorization') and not panel['authorization_id']:
        if panel['assessors'] and panel['evidence']:
            result['assess'] = 'Assess change'
        for v in VERDICTS:
            if decision_rows(panel, v) and panel['evidence']:
                result[v+'_change'] = v.title() + ' change'
        if panel['can_authorize'] and not panel['authorization_choices'] and panel['stage'] == 'authorization':
            try:
                version, _ = factory_change.source(row, f.actor)
                domain.authorization_inputs(f.case, version)
                revision = commercial_input(f, panel, source)
                if revision:
                    f.facts.append(('Approved commercial revision', f'#{revision}'))
                    f.state['commercial'] = revision
                result['authorize'] = 'Authorise change'
            except (PermissionDenied, ValidationError, Http404, Unavailable):
                if panel['commercial_required']:
                    f.facts.append(('Cost impact', 'I can’t verify a current approved commercial revision and all required decisions.'))
        if (panel['authorization_choices'] and can(f.actor, f.case, 'factory.manage') and can(f.actor, f.case, 'evidence.add')
                and not any(j['status'] in ('pending', 'unknown', 'leased', 'held') for j in panel['jobs'])):
            result['select_auth'] = 'Use change authorisation'
    if panel['stage'] == 'execution' and executions(f, panel):
        result['execution'] = 'Record change execution'
    if panel['can_close'] and len([e for e in panel['evidence'] if e['kind'] == 'signature']) >= 2:
        result['close'] = 'Record change closure'
    if panel['documents']:
        doc = panel['documents'][-1]
        try:
            present_document(f, row, doc)
        except (PermissionDenied, Http404):
            f.facts.append(('Document', 'The document or one of its sources isn’t available to you.'))
        else:
            for v in doc['verdicts']:
                result[v+'_document'] = v.title() + ' change document'
    return result


STEPS = {
    'authorize': ('Confirm change authorisation', 'I’ll record authority for this scope. This does not authorise a deployment.',
                  'The authorisation was recorded. Select it separately to use it in the change.'),
    'assess': ('Confirm assessment', 'I’ll save this team’s assessment. Open questions will still need clarification.',
               'I recorded your assessment against this version.'),
    'execution': ('Confirm execution evidence', 'I’ll record this evidence against the approved change.',
                  'I recorded the execution evidence. The coordinator will check the remaining steps.'),
    'close': ('Confirm signed closure', 'You’re attesting to actual PM and client signatures on this exact delivered version.',
              'I recorded the signed closure. The coordinator still checks the delivery receipts.'),
    'restart': ('Confirm change restart', 'I’ll restart preparation with a new instruction and keep the earlier history.',
                'I restarted preparation.'),
    'operate_delivery': ('Confirm delivery retry', 'I’ll return this held delivery to the queue for another attempt.',
                         'The held delivery was queued. A receipt is still needed.'),
}


def apply(f, action, row):
    panel = f.read(changes.detail, row.pk)
    source = f.read(changes.version, f.state['case_id'], panel['change_version_id'])
    f.state.pop('change_document', None)
    f.state.pop('commercial', None)
    describe(f, panel, source)
    available = options(f, panel, row, source)
    if action == 'preview':
        text = [f'{k} · {v}' for k, v in f.facts]
        text.extend(value for value in (panel['finding'], panel['next_action']) if value)
        return show(f, '\n'.join(text), suggestions=available.values(), status=panel['stage'].replace('_', ' ').title())
    if action in VERDICTS:
        action += '_document' if action+'_document' in available else '_change'
    if action not in available:
        raise Unavailable(panel['finding'] or panel['next_action'] or 'I can’t record that step for this change.')
    if action == 'select_auth':
        return select_authorisation(f, row, panel)
    body = dict(**versions(panel), change_version_id=source['id'], action=action)
    verdict, _, target = action.partition('_')
    if verdict in VERDICTS:
        if target == 'document':
            body.update(action='document_review', verdict=verdict, version_id=panel['documents'][-1]['id'],
                        note=f.field('note', 'Review note', 'Why are you making this decision on the displayed document?'))
        else:
            body.update(action='decide', **decide(f, panel, verdict))
        decision(f, verdict, body, panel)
        message = 'I recorded your decision on this document.' if target == 'document' else 'I recorded your decision on this change.'
    else:
        if action == 'authorize':
            body['commercial'] = f.state.get('commercial')
        elif action == 'assess':
            body.update(assess(f, panel))
        elif action == 'execution':
            body.update(execution(f, panel))
        elif action == 'close':
            body.update(close(f, panel))
        elif action in ('restart', 'operate_delivery'):
            if action == 'operate_delivery':
                body.update(operation='retry', job_id=f.choose('job_id', 'Delivery', [
                    (j['id'], f"Held delivery #{j['id']}") for j in panel['jobs'] if j['can_retry']], auto=False))
            body['reason'] = f.field('reason', 'Reason', 'What prompted this new instruction?')
        phrase, effect, message = STEPS[action]
        f.confirm(phrase, [panel, body], effect, durable=bool(body.get('proof_upload')))
    invoke(f.actor, changes.command, row.pk, body=body)
    return recorded(f, message, suggestions=['Show change impact'])

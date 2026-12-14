"""Post-release observations, controlled go-live review and actual signed acceptance."""
import math
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.utils import timezone

from apps.core.factory_api import delivery, hypercare, reviews
from apps.documents import design_review
from apps.identity.services import can, require
from apps.workflows import factory_go_live, factory_hypercare

from . import chat_line_responses
from .chat_line_actions import VERDICTS, recorded
from .chat_line_attestations import collect
from .chat_line_inputs import date_input
from .chat_line_reviews import decision, evidence, show, versions
from .chat_line_tools import Unavailable, flag, invoke, normal, past

GO_LIVE, STABILITY = factory_go_live.DEFINITION, factory_hypercare.DEFINITION
ACTIONS = {
    STABILITY: {
        'preview': r'(?:show|check|review) (?:me )?(?:the |this )?(?:hypercare|stability)',
        'observation': r'(?:record|capture|enter|log|update) (?:the |a |an )?(?:hypercare|stability) (?:metrics?|observations?|measurements?)',
        'release': r'(?:record|capture|log) (?:the |an? )?(?:actual release|release outcome|observed release)',
        'acceptance': r'(?:record|attach) (?:the )?hypercare (?:acceptance|signatures)',
        'reassess': r'reassess (?:the )?(?:hypercare|stability)',
    },
    GO_LIVE: {
        **chat_line_responses.ACTIONS,
        'preview': r'(?:show|review|check|read) (?:me )?(?:the |this )?go live',
        'sent': r'record (?:the )?go live (?:delivery|send|sent)',
        'proof': r'(?:attach|upload|add) (?:a |the )?(?:signed )?go live (?:signature|proof|pdf)',
        'acceptance': r'(?:record|attest) (?:the )?go live (?:acceptance|signatures|sign off)',
        **{v: rf'{v} (?:the |this )?go live (?:report|document)' for v in VERDICTS},
    },
}


def supplied(value):
    if normal(value) in ('unknown', 'skip'):
        return None
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def observation(f, panel):
    owner = f.choose('owner_id', 'Source owner', [(name, name) for name in panel['observation_owners']])
    body = dict(**versions(panel), owner=owner, configuration_id=panel['configuration_id'],
                observed_at=f.field('observed_at', 'Observed at', 'When was this measured? Give a past day and time in WAT.', parse=past),
                reference=f.field('reference', 'Source reference', 'Which source or monitoring record did you check?', max_len=240),
                confirmed=f.choose('confirmed', 'Stability confirmed', [(True, 'Yes'), (False, 'No'), (None, 'Unknown')],
                                   prompt='Has the owner confirmed stability?'), metrics={})
    supplied_metrics = f.raw.pop('metrics', '')
    if supplied_metrics:
        for item in re.split(r'[,\n]', supplied_metrics):
            match = re.fullmatch(r'\s*(.+?)\s*[:=]\s*(.+?)\s*', item)
            if match:
                name = 'metric_' + owner + '_' + normal(match[1])
                f.clear(name)
                f.raw[name] = match[2]
    for metric in panel['criteria']['metrics']:
        if metric['owner'] != owner:
            continue
        label = f"{metric['key'].replace('_', ' ').capitalize()} ({metric['unit']})"
        field = 'metric_' + owner + '_' + normal(metric['key'])
        body['metrics'][metric['key']] = f.field(field, label, f'What was the measured {label}? Use “unknown” for a missing reading.',
                                                parse=supplied, max_len=40)
        f.facts.append(('Criterion', criterion(metric)))
    rows = [(r['id'], f"{r['kind'].replace('_', ' ')} · v{r['version']} · #{r['id']}") for r in panel['proofs']]
    if can(f.actor, f.case, 'evidence.add'):
        rows.insert(0, (None, 'Use this observation as evidence', 'this observation'))
    body['evidence_id'] = f.choose('evidence_id', 'Evidence', rows, auto=False)
    if f.case.synthetic and can(f.actor, f.case, 'delivery.verify'):
        body['verify_sample'] = f.choose('verify_sample', 'Verify sample', [(False, 'No'), (True, 'Yes')],
                                         prompt='This is a sample project. Run the isolated sample verification as well?')
    return body


def criterion(metric):
    op = {'lte': '≤', 'gte': '≥', 'eq': '='}[metric['operator']]
    return f"{metric['owner']} · {metric['key'].replace('_', ' ')} {op} {metric['threshold']} {metric['unit']}"


def actual_release(f, panel):
    readiness = f.choose('readiness_id', 'Readiness', [(pk, f'Readiness record #{pk}') for pk in panel['readiness_ids']],
                         optional=True, auto=False, prompt='Which readiness record preceded this release? Skip if none is known.')
    body = dict(**versions(panel), action='release', readiness_id=readiness,
                released_at=f.field('released_at', 'Actual release', 'When did the release actually happen? Give the date and time in WAT.', parse=past),
                reference=f.field('reference', 'External reference', 'What is the actual release reference?', max_len=240),
                evidence_id=evidence(f, panel['release_evidence']),
                environment=f.field('environment', 'Environment', 'Where was it deployed? Say “unknown” if needed.', skip=True, max_len=160),
                private_log_id=None)
    upload = can(f.actor, f.case, 'evidence.add')
    body['note'] = f.field('note', 'Release note', 'What happened?' + (' Attach the private PDF release log if available.' if upload else ''),
                           upload=upload)
    if f.state.get('attachments'):
        if not upload:
            raise PermissionDenied
        body['private_log_id'] = f.uploaded('private_log_id', 'Private log', ('.pdf',), 'Attach a readable private PDF release log.').pk
    return body


def stability(f, action, row):
    panel = f.read(hypercare.detail, row.pk)
    events = f.read(hypercare.events, row.pk)
    options = {}
    if panel['criteria'] and panel['observation_owners'] and (panel['proofs'] or can(f.actor, f.case, 'evidence.add')):
        options['observation'] = 'Record stability observation'
    if events['can_record_release'] and events['release_evidence']:
        options['release'] = 'Record actual release'
    if events['acceptance_packet'] and events['receipts'] and len(events['signatures']) >= 2:
        options['acceptance'] = 'Record hypercare acceptance'
    if (row.status == 'verified' and not panel['verified'] and not row.cancel_requested and
            not (row.lease_until and row.lease_until > timezone.now()) and can(f.actor, f.case, 'factory.manage')):
        options['reassess'] = 'Reassess stability'
    if action == 'preview':
        lines = ['Qualified · ' + flag(panel['qualified'])]
        if panel['due_at']:
            lines.append('Evidence due · ' + panel['due_at'])
        lines.extend(f"{c['name'].title()} · {c['finding'] or c['status']}" for c in panel['checks'])
        if panel['criteria']:
            lines.extend(criterion(c) for c in panel['criteria']['metrics'])
        else:
            lines.append('I can’t verify an active stability rule for this project.')
        lines.extend(f"{c['key'].replace('_', ' ')} · {c['status'].replace('_', ' ')}" for c in panel['criterion_results'])
        lines.extend(panel['findings'])
        return show(f, '\n'.join(dict.fromkeys(lines)), status='Verified' if panel['verified'] else 'Hypercare', suggestions=options.values())
    if action not in options:
        raise Unavailable('I can’t record that step with the current release, rule and your permissions. Check the stability findings.')
    if action == 'reassess':
        reason = f.field('reason', 'Reason', 'Why should the existing assessment be checked again?')
        f.confirm('Confirm reassessment', [panel, reason], 'I’ll return this changed assessment for a fresh stability check.')
        factory_hypercare.reassess(f.actor, row.pk, panel['expected_revision'], reason)
        return recorded(f, 'I reopened the stability assessment for a fresh check.', suggestions=['Show stability'])
    if action == 'observation':
        endpoint, body = hypercare.observe, observation(f, panel)
        phrase = 'Confirm observation'
        effect = 'I’ll record the readings against the current criteria. The station checks verification and qualification separately.'
        answer = 'The observation was recorded. I’ll keep unknown measurements open.'
    elif action == 'release':
        endpoint, body = hypercare.record_event, actual_release(f, events)
        phrase = 'Confirm actual release'
        effect = 'I’ll record the release you witnessed. This cannot authorise or dispatch a deployment.'
        answer = 'I recorded the release. Acceptance and stability are separate checks.'
    else:
        endpoint = hypercare.record_event
        receipt = f.choose('receipt_id', 'Delivery receipt', [(r['id'], f"Version #{r['version_id']} · {r['at']}") for r in events['receipts']])
        body = dict(**versions(events), action='acceptance', receipt_id=receipt, packet=events['acceptance_packet'],
                    **collect(f, events['signatures'], nested=True),
                    note=f.field('note', 'Attestation', 'What did you check on this signed version?'))
        phrase = 'Confirm acceptance'
        effect = 'You’re attesting to actual PM and client signatures on the exact delivered go-live report.'
        answer = 'I recorded the signed acceptance. Hypercare qualification still needs its own checks.'
    f.confirm(phrase, body, effect, durable=bool(body.get('private_log_id')))
    invoke(f.actor, endpoint, row.pk, body=body)
    return recorded(f, answer, suggestions=['Show stability'])


def document(actor, row, pk):
    require(actor, row.case, 'document.read')
    version = factory_go_live.document(row)
    if not version or version.pk != pk or version.document.case_id != row.case_id:
        raise PermissionDenied
    design_review.sources_for(row.case, version)
    return version


def delivery_source(f, panel):
    sent = panel['sent_record']
    choices = [(r['id'], f"Receipt #{r['id']} · {r['recorded_at']}") for r in panel['receipts']]
    if sent:
        choices.append((None, f"Sent to {sent['sent_to']} · {sent['sent_on']}"))
    pk = f.choose('receipt_id', 'Delivery', choices)
    return dict(receipt_id=pk, sent_record_id=sent['id'] if pk is None else None)


def go_live(f, action, row):
    if action in chat_line_responses.ACTIONS:
        return chat_line_responses.apply(f, action, row)
    panel = f.read(delivery.go_live, row.pk)
    version_id = panel['version_id']
    options = {}
    if version_id:
        f.facts.append(('Go-live report', f'Version #{version_id}'))
        try:
            version = document(f.actor, row, version_id)
        except (PermissionDenied, Http404):
            f.facts.append(('Document', 'The document or one of its sources isn’t available to you.'))
        else:
            f.state['go_live_document'] = [version.pk, version.payload_sha256]
            f.facts.extend((s['heading'], s['text']) for s in version.payload['sections'])
            options.update({v: v.title()+' go-live report' for v in panel['review_verdicts']})
        if panel['can_record_sent']:
            options['sent'] = 'Record go-live delivery'
        if panel['ready'] and (panel['receipts'] or panel['sent_record']):
            try:
                delivery.current_signoff(f.actor, row)
            except (PermissionDenied, ValidationError):
                pass
            else:
                if can(f.actor, f.case, 'evidence.add'):
                    options['proof'] = 'Attach signed go-live PDF'
                if len(panel['proofs']) >= 2:
                    options['acceptance'] = 'Record go-live acceptance'
    if action == 'preview':
        if panel['receipts']:
            options['replies'] = chat_line_responses.CHECK
        lines = [f'{k} · {v}' for k, v in f.facts]
        lines.append('Delivery recorded · ' + flag(panel['sent']))
        if panel['finding']:
            lines.append(panel['finding'])
        return show(f, '\n'.join(lines), suggestions=options.values(), status='Go-live')
    if action not in options:
        raise Unavailable(panel['finding'] or 'I can’t record that step for this version. Check delivery and the signature evidence.')
    if action in VERDICTS:
        body = dict(kind='document', **versions(panel), version_id=version_id, verdict=action,
                    note=f.field('note', 'Review note', 'What did you check on this exact go-live report?'))
        decision(f, action, body, panel)
        endpoint, message = reviews.review, 'I recorded your review on this version.'
    elif action == 'sent':
        body = dict(case_revision=panel['case_revision'], version_id=version_id, operation_key=f.state['request_key'],
                    sent_to=f.field('sent_to', 'Sent to', 'Who received this report?', max_len=160),
                    how=f.choose('how', 'Channel', [('email', 'Email'), ('portal', 'Portal'), ('by_hand', 'By hand'),
                                                    ('whatsapp', 'WhatsApp'), ('other', 'Other')], auto=False),
                    where=f.field('where', 'Destination', 'Where did you send it? Give the destination or delivery reference.', max_len=300),
                    sent_on=f.field('sent_on', 'Sent on', 'When was this report delivered?', parse=date_input))
        f.confirm('Confirm delivery record', body, 'I’ll record a delivery you already made. Nothing will be sent now.')
        endpoint, message = delivery.record_go_live_sent, 'I recorded this go-live delivery. Signatures still need their own evidence.'
    elif action == 'proof':
        body = dict(case_revision=panel['case_revision'], **delivery_source(f, panel),
                    role=f.choose('role', 'Signed by', [('PM', 'PM'), ('Client', 'Client')], auto=False),
                    upload_id=f.uploaded('proof', 'Proof', ('.pdf',), 'Attach the checked, signed PDF for the selected role.').pk, checked=True)
        f.confirm('Confirm checked PDF', body, 'You’re confirming that you checked this signed proof. Acceptance stays separate.', durable=True)
        endpoint, message = delivery.go_live_proof, 'I attached the signature evidence to this delivery.'
    else:
        body = dict(**versions(panel), version_id=version_id, **delivery_source(f, panel),
                    **collect(f, panel['proofs'], nested=True), mode='fresh_signatures',
                    prior_acceptance_id=panel['prior_acceptance_id'],
                    note=f.field('note', 'Attestation', 'What did you check on the signed version?'))
        f.confirm('Confirm acceptance', body, 'You’re attesting to actual PM and client signatures on this delivered go-live report.')
        endpoint, message = delivery.record_go_live, 'I recorded the signed go-live acceptance.'
    invoke(f.actor, endpoint, row.pk, body=body)
    return recorded(f, message, suggestions=['Show go-live report'])

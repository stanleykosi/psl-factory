"""Private F33 progress intake, PM attestation, Finance receipt and disposition."""
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max

from apps.core.models import Case
from apps.documents.contracts import digest
from apps.finance import recognition as native
from apps.finance.models import ProgressPacket
from apps.identity.services import MissingGrant, can, require

from .chat_line_inputs import project
from .chat_line_tools import Flow, Stop, Unavailable, parse_day
from .chat_types import Reply


OPEN = re.compile(r'(?:please )?(?:(?:start|open|show|run|review|check) (?:f33|(?:revenue )?progress packets?)'
                  r'(?: #?([1-9]\d{0,15}))?|(?:capture|create|prepare) (?:a )?(?:revenue )?progress packet)', re.I)
CAPTURE = 'Capture progress packet'
CONFIRM = 'Confirm progress action'
ACTIONS = {
    'Attest progress': ('attest', None),
    'Request Finance review': ('request', None),
    'Receive progress packet': ('receive', None),
    'Mark reviewed': ('review', 'reviewed'),
    'Return to PM': ('review', 'return'),
    'Dispute progress': ('review', 'disputed'),
}
ERRORS = (PermissionDenied, ValidationError, ObjectDoesNotExist, Unavailable)


def matches(question, state):
    q = question.strip().rstrip('?.')
    return bool(OPEN.fullmatch(q) or state.get('case_id') and q.casefold() in {
        s.casefold() for s in [*ACTIONS, CONFIRM, 'Cancel']} or state.get('asking'))


def needs_worker(*args, **kwargs):
    return False


def _projects(c):
    from .assistant import open_cases
    if c.persona not in ('chidi', 'tola') or not c.actor.is_active:
        raise PermissionDenied
    rows = open_cases(c.actor, c.persona) if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    return rows.filter(kind='project', tenant=c.case.tenant, synthetic=c.case.synthetic)


def _scope(actor, case):
    require(actor, case, 'case.read')
    require(actor, case, 'recognition.read')


def current(c, state):
    try:
        if not state:
            return True
        rows = _projects(c)
        if not state.get('case_id'):
            keys = state.get('option_cases', [])
            return rows.filter(pk__in=keys).count() == len(keys)
        case = rows.get(pk=state['case_id'])
        _scope(c.actor, case)
        if state.get('action') == 'capture':
            require(c.actor, case, 'recognition.prepare')
        if state.get('action') in ACTIONS:
            require(c.actor, case, 'recognition.' + ACTIONS[state['action']][0])
        return case.revision == state['revision']
    except ERRORS:
        return False


def _number(raw):
    if not re.fullmatch(r'#?[1-9]\d{0,15}', raw):
        raise ValueError
    return int(raw.lstrip('#'))


def _ids(raw):
    return [_number(s.strip()) for s in raw.split(',')]


def _facts(raw):
    result = []
    for row in re.split(r'[\n|]', raw):
        parts = row.strip().split(maxsplit=2)
        if len(parts) != 3 or parts[0].lower() not in native.CATEGORIES:
            raise ValueError
        result.append(dict(category=parts[0].lower(), evidence_id=_number(parts[1]), description=parts[2]))
    return result


def _capture(f):
    require(f.actor, f.case, 'recognition.prepare')
    reference = f.field('packet_ref', 'Reference', 'Give this progress packet a short reference. '
                        'Use an existing reference only to replace its current version.', max_len=100)
    native.validate(native.KEY, reference)
    prior = ProgressPacket.objects.filter(case=f.case, reference=reference).order_by('-version').first()
    if prior:
        f.facts.append(('Replaces', f'Packet #{prior.pk} · v{prior.version}. A fresh attestation is required.'))
    payload = {}
    for key, label in [('period_start', 'Period start'), ('period_end', 'Period end'), ('as_of', 'Evidence date')]:
        payload[key] = f.field(key, label, f'{label} · which date?', parse=lambda raw: parse_day(raw).isoformat())
    payload['statement'] = f.field('statement', 'Progress', 'What was completed or estimated by that date?')
    payload['access_context'] = f.field('access_context', 'Source access', 'How was progress checked? Mention any access limits.')
    payload['contact_context'] = f.field('contact_context', 'Contact', 'Who can clarify this project’s progress?')
    payload['facts'] = f.field('facts', 'Source facts', 'Give each fact with its category, evidence number and '
                               'description. For example “completion #12 Milestone accepted”. Separate facts with |. '
                               'Categories are estimate, completion, acceptance, price and cash. Say Skip for none.',
                               parse=_facts, skip=True, suggestions=['Skip']) or []
    if payload['facts']:
        f.facts[-1] = ('Source facts', ' · '.join(
            f"{row['category']} #{row['evidence_id']} · {row['description']}" for row in payload['facts']))
    for field, label in [('milestone_ids', 'Completed milestones'), ('source_ids', 'F33 discovery sources')]:
        payload[field] = f.field(field, label, f'{label} · give the record numbers separated by commas, or Skip.',
                                 skip=True, parse=_ids, suggestions=['Skip']) or []
    for field in ('gaps', 'conflicts'):
        item = f.field(field, field.title(), f'Any {field} to flag? Say Skip if there are none.',
                       skip=True, suggestions=['Skip'])
        payload[field] = [item] if item else []
    evidence = f.field('source_proof', 'Packet evidence', 'Which project evidence number supports the packet?', parse=_number)
    source = native.subject(f.case, evidence)
    manifest = native.manifest(f.case, payload)
    f.confirm(CONFIRM, [payload, manifest, source.sha256, f.case.revision],
              'Save this dated packet for PM attestation? This does not recognise revenue.')
    return native.prepare(f.actor, f.case.pk, reference, payload, evidence, f.case.revision)


def _record(f, packet):
    action = f.state['action']
    kind, verdict = ACTIONS[action]
    require(f.actor, f.case, 'recognition.' + kind)
    key = f.state['operation_key']
    evidence = f.field('record_evidence', 'Evidence', 'Which project evidence number supports this step?', parse=_number)
    note = f.field('statement', 'Statement', 'What did you check? Give the reason for this action.')
    decision = None
    if verdict == 'reviewed':
        decision = f.field('decision', 'Finance decision evidence', 'Give the Finance decision evidence number. '
                           'Say Skip only if the configured rules allow it.', skip=True, parse=_number)
    args = f.actor, f.case, packet.pk, kind, key, evidence, note
    _, source, _, _, authority, snapshot = native.guard_record(*args, verdict, decision)
    f.confirm(CONFIRM, [packet.sha256, source.sha256, authority, snapshot, f.case.revision, kind, verdict],
              f'{action} · packet #{packet.pk} · {packet.reference} v{packet.version}. '
              'Your name will be recorded. No revenue or journal entry will be posted.')
    record = native.record(f.actor, f.case.pk, packet.pk, kind, key, evidence, note, f.case.revision, verdict, decision)
    native.record_current(record)
    return record


def _packet(actor, packet, prefix=''):
    p = packet.payload
    position = native.position(packet)
    current_rows = [r for r in position['records'] if r['current']]
    last = current_rows[-1] if current_rows else None
    step = last['kind'] if last else ''
    status = {'': 'Awaiting PM attestation', 'attest': 'Attested', 'request': 'Requested',
              'receive': 'Received', 'review': last['payload']['intent']['verdict'].title() if step == 'review' else ''}[step]
    lines = [f"{packet.case.title} · {packet.reference} v{packet.version}",
             f"{p['period_start']} to {p['period_end']} · checked {p['as_of']}", p['statement']]
    lines += [f"{r['category'].title()} · evidence #{r['evidence_id']} · {r['description']}" for r in p['facts'][:10]]
    if len(p['facts']) > 10:
        lines.append(f"Showing 10 of {len(p['facts'])} facts. Check every source before deciding.")
    lines += [f'Unresolved · {hold}' for hold in position['holds'][:8]]
    if last:
        lines.append(f"Record #{last['id']} · {status} · {last['payload']['intent']['note']}")
    lines.append('Recognised revenue remains unknown. No accounting entry was posted.')
    kinds = {'': ['attest'], 'attest': ['request'], 'request': ['receive'], 'receive': ['review'],
             'review': ['attest'] if status in ('Return', 'Disputed') else []}[step]
    options = [label for label, (kind, verdict) in ACTIONS.items() if kind in kinds
               and (verdict != 'reviewed' or not position['holds']) and can(actor, packet.case, 'recognition.' + kind)]
    state = dict(case_id=str(packet.case_id), revision=packet.case.revision, packet=packet.pk, options=options)
    return Reply(prefix + '\n'.join(lines), state=state, title=f'Progress packet #{packet.pk}', status=status,
                 kind='lines', suggestions=options + [CAPTURE] if can(actor, packet.case, 'recognition.prepare') else options)


def _inbox(f):
    latest = ProgressPacket.objects.filter(case=f.case).values('reference').annotate(last=Max('pk')).values('last')
    rows = list(ProgressPacket.objects.filter(pk__in=latest).order_by('-pk')[:12])
    lines = [f'{f.case.title} · project progress for Finance review']
    lines += [f"#{p.pk} · {p.reference} v{p.version} · through {p.payload['as_of']}" for p in rows]
    can_prepare = can(f.actor, f.case, 'recognition.prepare')
    if not rows:
        lines.append('There are no progress packets here yet.' if can_prepare else
                     'The project team needs to supply a dated progress packet before Finance can review it.')
    else:
        lines.append('Showing up to 12 latest packets. Say “Show progress packet” followed by its number.')
    options = ([CAPTURE] if can_prepare else []) + [f'Show progress packet #{row.pk}' for row in rows[:4]]
    return Reply('\n'.join(lines), state=f.state, title='Revenue progress', kind='lines', status='Checked',
                 suggestions=options)


def handle(c, question, previous, key, *, hint=None):
    q = question.strip().rstrip('?.')
    if q.casefold() == 'cancel':
        return Reply('I discarded the progress proposal.')
    opening = OPEN.fullmatch(q)
    try:
        with transaction.atomic():
            rows = _projects(c)
            if opening and opening[1]:
                packet = ProgressPacket.objects.select_related('case').get(case__in=rows, pk=int(opening[1]))
                _scope(c.actor, packet.case)
                return _packet(c.actor, packet)
            if opening:
                state = dict(action='capture' if q.lower().removeprefix('please ').startswith(('capture', 'prepare', 'create')) else 'list')
            elif previous.get('asking'):
                state = previous
            else:
                action = next((s for s in previous.get('options', []) if s.casefold() == q.casefold()), None)
                if not action:
                    raise Unavailable('Open the current progress packet and choose a permitted next step.')
                state = dict(previous, action=action, operation_key='chat-' + digest(str(key)))
            f = Flow(c, question, state, key)
            f.title = 'Revenue progress'
            project(f, None, rows=rows)
            _scope(c.actor, f.case)
            if f.state.setdefault('revision', f.case.revision) != f.case.revision:
                raise Unavailable('The project changed. Reopen the packet before deciding.')
            if f.state['action'] == 'list':
                return _inbox(f)
            prefix = ''
            if f.state['action'] == 'capture':
                packet = _capture(f)
            else:
                packet = ProgressPacket.objects.get(case=f.case, pk=f.state['packet'])
                record = _record(f, packet)
                prefix = f'Recorded {f.state["action"].lower()} · #{record.pk}.\n'
            packet = ProgressPacket.objects.select_related('case').get(pk=packet.pk)
            return _packet(c.actor, packet, prefix)
    except Stop as stop:
        reply = stop.args[0]
        reply.kind = 'lines'
        return reply
    except MissingGrant as exc:
        step = {'recognition.read': 'view progress packets', 'recognition.prepare': 'prepare a dated packet',
                'recognition.attest': 'attest as the PM', 'recognition.request': 'request a review',
                'recognition.receive': 'acknowledge the handoff', 'recognition.review': 'record a Finance decision'}
        if exc.action in step:
            return Reply(f'This project requires permission to {step[exc.action]}. '
                         'Ask the project access owner to check the assigned role. No changes were saved.',
                         status='Access required', kind='lines')
        return Reply('This project isn’t available to your current account.', status='Access required', kind='lines')
    except ERRORS as exc:
        return Reply(exc.message if isinstance(exc, Unavailable) else
                     'I couldn’t verify the packet, evidence or authority for this step. Check the dated sources '
                     'and the configured PM and Finance reviewer.', kind='lines', status='Check required')

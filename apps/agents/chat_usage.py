"""F28 scoped delivery, reconciliation and acceptance into native usage partitions."""
import json
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.documents.contracts import digest, validate
from apps.finance import usage_intake as usage
from apps.finance.models import UsageIntakeAcceptance, UsageIntakeSource, UsageIntakeWithdrawal
from apps.identity.services import can, require

from .chat_line_inputs import project
from .chat_line_tools import Flow, Stop, Unavailable, file_for
from .chat_types import Reply


OPEN = re.compile(r'(?:please )?(?:(?:start|open|begin|launch|run|show) (?:process )?f28|'
                  r'(?:(?:start|open|show|check|review) )?(?:client usage intake|baas monthly client[- ]usage report handoff)|'
                  r'(?:open|show|check) usage source #?([1-9]\d{0,15})|'
                  r'(?:record|receive) (?:a )?(?:client )?usage delivery|find usage receipt|'
                  r'record actual delivery or reconcile retry)', re.I)
RECEIVE = 'Record usage delivery'
LOOKUP = 'Find usage receipt'
ACCEPT = 'Accept reconciled usage'
INVESTIGATE = 'Investigate usage'
WITHDRAW = 'Withdraw usage source'
CORRECT = 'Correct usage source'
CONFIRM = 'Confirm usage action'
CAPTURE = 'finance.billing.capture'
ERRORS = (PermissionDenied, ObjectDoesNotExist, ValidationError, Unavailable)


def matches(question, state):
    q = question.strip().rstrip('?.')
    return bool(OPEN.fullmatch(q) or state.get('asking') or state.get('usage_id') and q.casefold() in {
        s.casefold() for s in (ACCEPT, INVESTIGATE, WITHDRAW, CORRECT, CONFIRM, 'Cancel')})


def needs_worker(c, question, state):
    return bool(state.get('attachments'))


def _projects(c):
    from .assistant import open_cases
    if c.persona != 'chidi' or not c.actor.is_active:
        raise PermissionDenied
    rows = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    return rows.filter(tenant=c.case.tenant, synthetic=c.case.synthetic)


def current(c, state):
    try:
        rows = _projects(c)
        if not state.get('case_id'):
            keys = state.get('option_cases', [])
            return rows.filter(pk__in=keys).count() == len(keys)
        case = rows.get(pk=state['case_id'])
        usage.access(c.actor, case)
        if state.get('attachments'):
            require(c.actor, case, 'evidence.add')
        return case.revision == state['revision']
    except ERRORS:
        return False


def _inbox(f):
    rows = list(UsageIntakeSource.objects.filter(case=f.case).order_by('-pk').only(
        'pk', 'report_ref', 'source_version', 'period')[:12])
    lines = [f'{f.case.title} · client usage intake']
    options = [LOOKUP]
    if can(f.actor, f.case, CAPTURE):
        options.insert(0, RECEIVE)
        lines.append('Record the Data team’s delivery with the usage file and its matching controls. '
                     'If a previous attempt timed out, check its receipt first.')
    else:
        lines.append('You can check delivery receipts here. Recording or accepting a delivery requires '
                     'billing capture access for this project.')
    if rows:
        lines.append('Latest sources · up to 12, including corrections')
        lines += [f'#{s.pk} · {s.report_ref} · {s.source_version} · {s.period}' for s in rows]
        options += [f'Show usage source #{s.pk}' for s in rows[:3]]
    else:
        lines.append('No usage deliveries were found here.')
    return Reply('\n'.join(lines), title='Client usage intake', status='Checked', kind='lines',
                 suggestions=options, state=f.state)


def _show(actor, source, prefix=''):
    usage.access(actor, source.case)
    result = usage.inspect(source)
    lines = [f'{source.report_ref} · {source.source_version} · {source.period} · controls {result["controls_version"]}']
    original = source.receipts.filter(duplicate_of__isnull=True).only('pk', 'operation_key').first()
    if original and not prefix.startswith('Receipt #'):
        lines.append(f'Original receipt #{original.pk} · lookup key {original.operation_key}')
    if source.predecessor_id:
        lines.append(f'Corrects source #{source.predecessor_id}.')
    lines += [f"{' / '.join(row['dimensions'])} · {row['quantity'] if row['quantity'] is not None else 'unknown'} "
              f"· {row['row_count']} rows" for row in result['population'][:10]]
    if len(result['population']) > 10:
        lines.append(f"Showing 10 of {len(result['population'])} groups.")
    issues = result['findings']
    lines.extend(issues[:8])
    if len(issues) > 8:
        lines.append(f'Showing 8 of {len(issues)} issues.')
    options = []
    status = result['status'].title()
    accepted = UsageIntakeAcceptance.objects.filter(source=source).first()
    if accepted and not issues:
        partition = accepted.partitions.first()
        if not partition:
            raise Unavailable('The acceptance has no billing partitions. Reconcile it before invoicing.')
        usage.origin(partition)
        ids = list(accepted.partitions.order_by('pk').values_list('pk', flat=True))
        lines.append(f'Acceptance #{accepted.pk} · verified {len(ids)} billing batches · '
                     + ', '.join(f'#{pk}' for pk in ids[:12]))
        status = 'Accepted'
        options.append('Prepare a usage invoice')
    elif not issues and can(actor, source.case, CAPTURE):
        options.append(ACCEPT)
    if can(actor, source.case, 'agent.billing'):
        options.append(INVESTIGATE)
    if can(actor, source.case, CAPTURE) and not UsageIntakeSource.objects.filter(predecessor=source).exists():
        options.append(CORRECT)
        if not UsageIntakeWithdrawal.objects.filter(source=source).exists():
            options.append(WITHDRAW)
    options.append(LOOKUP)
    lines.append('These checks cover supplied records only. No Finance approval or invoice is implied.')
    state = dict(case_id=str(source.case_id), revision=source.case.revision, usage_id=source.pk,
                 reading=digest(result), options=options)
    return Reply(prefix + '\n'.join(lines), title=f'Usage source #{source.pk}', status=status, kind='lines',
                 suggestions=options, state=state)


def _receipt(actor, receipt):
    source = UsageIntakeSource.objects.select_related('case').get(pk=receipt.source_id)
    suffix = f' · redelivery of receipt #{receipt.duplicate_of_id}' if receipt.duplicate_of_id else ''
    return _show(actor, source, f'Receipt #{receipt.pk} · {receipt.delivery_ref}{suffix}\n'
                 f'Lookup key · {receipt.operation_key}\n')


def _proof(f, field, kind, label, upload=False):
    rows = f.case.evidence.filter(kind=kind).order_by('-pk').values_list('pk', 'version')[:100]
    return f.choose(field, label, [(pk, f'Evidence #{pk} · v{version}') for pk, version in rows], auto=False,
                    upload=upload, prompt=f'Which {label.lower()}? Showing up to 100 latest records.',
                    empty=('Attach a UTF-8 .txt file containing one JSON object with source and controls. '
                           'Use the Data team’s collective usage and matching controls formats.' if upload else
                           f'Add the missing {label.lower()} to this project first.'))


def _upload(f):
    upload = f.uploaded('file', 'Usage file', {'.txt'}, 'Attach the usage and controls JSON as a .txt file.')
    if upload.size > 800000:
        raise Unavailable('Use up to 100,000 characters each for usage and controls.')
    try:
        obj = json.loads(file_for(upload).read().decode('utf-8-sig'))
        validate(usage.obj({'source': usage.SOURCE, 'controls': usage.CONTROLS}), obj)
    except (ValueError, RecursionError, ValidationError):
        raise Unavailable('I need one UTF-8 JSON object containing the collective source and controls envelopes.') from None
    if obj['source']['scope']['case_id'] != str(f.case.pk):
        raise Unavailable('The upload belongs to a different project.')
    return upload, obj['source'], obj['controls']


def _reference(raw):
    if not re.fullmatch(usage.KEY['pattern'], raw):
        raise ValueError
    return raw


def _receive(f, predecessor=None):
    actor, case = f.actor, f.case
    usage.access(actor, case, CAPTURE)
    upload = None
    if f.state.get('attachments'):
        upload, source, controls = _upload(f)
    else:
        sid = _proof(f, 'source_id', 'usage_intake_source', 'Usage source', can(actor, case, 'evidence.add'))
        cid = _proof(f, 'controls_id', 'usage_intake_controls', 'Matching usage controls')
        _, source = usage.parsed(case, sid, 'usage_intake_source', usage.SOURCE)
        _, controls = usage.parsed(case, cid, 'usage_intake_controls', usage.CONTROLS)
    usage.validate_delivery(case, source, controls)
    if predecessor:
        prior = usage.exact(case, predecessor)
        if (source['scope'] != prior.payload['scope'] or source['report_ref'] != prior.report_ref
                or source['period'] != prior.period or source['source_version'] == prior.source_version):
            raise Unavailable('Use the same provider, report and period with a new source version for a correction.')
    delivery = f.field('delivery', 'Delivery reference', 'Give the Data team’s delivery reference. Reuse it only '
                       'for the same delivery. Use letters, numbers, dots, hyphens, underscores or colons.',
                       parse=_reference, max_len=100)
    key = 'chat-' + digest([source['scope'], delivery])
    sha = digest(dict(source=source, controls=controls))
    existing = usage.lookup(actor, case.pk, key)
    if existing:
        if existing.intent_sha256 != digest(dict(source_sha256=sha, delivery_ref=delivery, predecessor=predecessor)):
            raise Unavailable('That delivery reference already identifies different facts. Check its original receipt.')
        return _receipt(actor, existing)
    summary = (f"Record {source['report_ref']} · {source['source_version']} · {source['period']} · "
               f"{len(source['rows'])} rows against {controls['version']}?\n"
               f"Receipt lookup key · {key}. This records delivery only.")
    if predecessor:
        summary += f' This replaces source #{predecessor} for dependent billing checks.'
    f.confirm(CONFIRM, [case.revision, sha, predecessor, key], summary)
    expected = case.revision
    if upload:
        ids = []
        for kind, obj in [('usage_intake_source', source), ('usage_intake_controls', controls)]:
            proof = add_evidence(actor, case.pk, kind, json.dumps(obj, separators=(',', ':')),
                                 f'Private usage upload #{upload.pk}', expected)
            ids.append(proof.pk)
            expected += 1
        sid, cid = ids
    receipt = usage.receive(actor, case.pk, sid, cid, delivery, key, expected, predecessor)
    return _receipt(actor, receipt)


def _action(f):
    actor, case, action = f.actor, f.case, f.state['action']
    if action == LOOKUP:
        key = f.field('lookup_key', 'Lookup key', 'What is the original receipt lookup key?', parse=_reference)
        receipt = usage.lookup(actor, case.pk, key)
        if not receipt:
            raise Unavailable('No receipt was found for this key in this project. Check the original reference.')
        return _receipt(actor, receipt)
    if action == RECEIVE:
        return _receive(f)
    if action == 'inbox':
        return _inbox(f)
    source = usage.exact(case, f.state['usage_id'])
    result = usage.inspect(source)
    if digest(result) != f.state['reading']:
        raise Unavailable('The usage checks changed. Reopen the source before deciding.')
    if action == CORRECT:
        return _receive(f, source.pk)
    usage.access(actor, case, 'agent.billing' if action == INVESTIGATE else CAPTURE)
    f.facts.append(('Usage source', f'#{source.pk} · {source.report_ref} · {source.source_version} · {source.period}'))
    if action == WITHDRAW:
        proof = _proof(f, 'withdrawal', 'usage_intake_withdrawal', 'Withdrawal evidence')
        reason = f.field('reason', 'Reason', 'Why must this source be withdrawn?', max_len=1000)
        effect = 'Withdraw this source? Dependent pricing and release checks will be held.'
    elif action == ACCEPT:
        effect = 'Accept the reconciled usage into separate billing batches? No invoices will be issued.'
    else:
        effect = 'Save a usage investigation with the source and control findings?'
    f.confirm(CONFIRM, [case.revision, action, result], effect)
    if action == WITHDRAW:
        row = usage.withdraw(actor, case.pk, source.pk, proof, reason, case.revision)
        prefix = f'Withdrawal #{row.pk} recorded.\n'
    elif action == ACCEPT:
        usage.accept(actor, case.pk, source.pk, case.revision)
        prefix = ''
    elif action == INVESTIGATE:
        run = usage.investigate(actor, case.pk, source.pk, case.revision)
        prefix = f'Investigation #{run.pk} · evidence #{source.evidence_id} and #{source.control_evidence_id}.\n'
    else:
        raise PermissionDenied
    return _show(actor, UsageIntakeSource.objects.select_related('case').get(pk=source.pk), prefix)


def handle(c, question, previous, key, *, hint=None):
    q = question.strip().rstrip('?.')
    if q.casefold() == 'cancel':
        return Reply('I discarded the usage proposal.')
    opening = None if previous.get('attachments') and (hint or {}).get('attached') else OPEN.fullmatch(q)
    try:
        with transaction.atomic():
            rows = _projects(c)
            if opening and opening[1]:
                source = UsageIntakeSource.objects.select_related('case').get(case__in=rows, pk=int(opening[1]))
                return _show(c.actor, source)
            if opening:
                label = q.casefold().removeprefix('please ')
                action = LOOKUP if label == LOOKUP.lower() else (
                    RECEIVE if label.startswith(('receive', 'record')) else 'inbox')
                state = dict(action=action)
            elif previous.get('asking'):
                state = previous
            else:
                action = next((a for a in previous.get('options', []) if a.casefold() == q.casefold()), None)
                if not action:
                    raise Unavailable('Open the current usage source first.')
                state = dict(previous, action=action)
            f = Flow(c, question, state, key)
            f.title = 'Client usage intake'
            project(f, None, rows=rows)
            usage.access(c.actor, f.case)
            if f.state.setdefault('revision', f.case.revision) != f.case.revision:
                raise Unavailable('The project changed. Check the original receipt or reopen the usage source.')
            return _action(f)
    except Stop as stop:
        reply = stop.args[0]
        reply.kind = 'lines'
        return reply
    except ERRORS as exc:
        if isinstance(exc, Unavailable):
            answer = exc.message
        elif isinstance(exc, PermissionDenied):
            answer = 'The selected project or usage action isn’t available with your current permissions.'
        else:
            answer = 'Check the source, control version, delivery reference and current project coverage. No changes were saved.'
        return Reply(answer, status='Check required', kind='lines', suggestions=[LOOKUP, 'Client usage intake'])

"""F04 reporting-only adjustments. The human supplies each line, proof and decision."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Max
from django.http import Http404

from apps.core.evidence_access import public_evidence
from apps.core.factory_api import accounting
from apps.core.models import Case
from apps.finance import analysis
from apps.finance.models import FinanceAdjustment, FinanceSource
from apps.finance.rules import decimal, number, total
from apps.identity.services import can, require
from apps.policy.services import active_component, reference_values

from .chat_line_inputs import project
from .chat_line_tools import Flow, Stop, Unavailable, cache_read, command_text, invoke, normal
from .chat_types import Reply

OPEN = re.compile(r'(?:(?:please|can you|help me) )?(capture|add|record|create|show|list|review|open|check) '
                  r'(?:(?:a|an|the|my|our) )?(?:reporting|accounting|finance|f04) adjustments?(?: ([1-9]\d{0,17}))?')
CREATE = 'Capture a reporting adjustment'
CANCEL = {'cancel', 'stop', 'never mind', 'start over'}


def matches(question, state):
    if OPEN.fullmatch(normal(command_text(question))):
        return True
    if state.get('asking'):
        q = normal(question)
        return q in CANCEL or not (question.endswith('?') or q.startswith(('show me ', 'how ', 'why ', 'what ')))
    return False


def needs_worker(*args, **kwargs):
    return False


def _projects(c):
    from .assistant import open_cases
    if c.persona != 'chidi' or not c.actor.is_active:
        raise PermissionDenied
    rows = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    return rows.filter(tenant=c.case.tenant, synthetic=c.case.synthetic)


def current(c, state):
    try:
        rows = _projects(c)
        key = state.get('case_id')
        if not key:
            ids = state.get('option_cases', [])
            return rows.filter(pk__in=ids).count() == len(ids)
        if not cache_read(c, ('adjustment-scope', key), lambda: rows.filter(pk=key).exists()):
            return False
        case = cache_read(c, ('adjustment-case', key), lambda: accounting.case_for(c.actor, key))
        if state.get('action') == 'create':
            require(c.actor, case, 'finance.adjust')
        if state.get('action') == 'review':
            require(c.actor, case, 'finance.review')
        return state.get('revision') == case.revision
    except (PermissionDenied, ValidationError, Http404):
        return False


def _lines(text):
    rows = []
    for item in re.split(r'[|\n]', text):
        account, _, amount = item.rpartition('=')
        if not account.strip() or len(account) > 200 or not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', amount.strip()):
            raise ValueError
        try:
            value = number(decimal(amount.strip()))
        except ValidationError:
            raise ValueError from None
        rows.append(dict(account=account.strip(), amount=value))
    if not 1 <= len(rows) <= 100:
        raise ValueError
    return rows


def _proof(f, kind):
    rows = public_evidence(f.case.evidence.filter(kind=kind)).order_by('-pk').values_list('pk', 'version', 'source')[:120]
    return f.choose('evidence_id', 'Evidence', [(pk, f'Evidence #{pk} · v{v} · {s}', f'Evidence {pk}') for pk, v, s in rows],
                    empty='I need supporting evidence in this project before you can confirm. '
                          f'Add a {kind.replace("_", " ")} record, then check again.')


def _create(f):
    require(f.actor, f.case, 'finance.adjust')
    latest = FinanceSource.objects.filter(case=f.case).values('batch_id').annotate(last=Max('pk')).values('last')
    sources = FinanceSource.objects.filter(pk__in=latest).order_by('-pk')[:120]
    source_id = f.choose('source', 'Accounting source', [
        (s.pk, f'Source #{s.pk} · {s.entity} · {s.accounting_basis} · {s.extracted_at.date()}', f'Source {s.pk}') for s in sources],
        empty='I need a current accounting source. Submit a trial balance first.')
    analysis.source_for(f.case, source_id)
    ref = f.field('reference', 'Reference', 'Give the adjustment a reference. Reuse one only to create a revised version.',
                  max_len=100)
    if not re.fullmatch(accounting.REFERENCE['pattern'], ref):
        f.clear('reference')
        f.ask('reference', 'Start the reference with a letter or number. Use only letters, numbers, dots, colons, underscores and hyphens.')
    previous = FinanceAdjustment.objects.filter(source_id=source_id, reference=ref).order_by('-number').first()
    if previous:
        f.facts.append(('Revises', f'Adjustment #{previous.pk} · v{previous.number}'))
    kind = f.choose('kind', 'Treatment', [('additive', 'Additive'), ('reclassification', 'Reclassification')],
                    prompt='Does this change the total (additive) or move an amount between accounts (reclassification)?')
    lines = f.field('lines', 'Account lines', 'Give up to 100 account names and signed amounts, for example '
                    'direct_cost = 10 | shared_opex = -10. Separate accounts with | or a new line.',
                    max_len=12000, parse=_lines)
    change = number(total(line['amount'] for line in lines))
    if kind == 'reclassification' and decimal(change) != 0:
        f.clear('lines')
        f.ask('lines', f'Those lines change the total by {change}. A reclassification must net to zero. '
                       'Send the corrected account = amount lines together.')
    f.facts.pop()
    f.facts.extend((line['account'], line['amount']) for line in lines)
    f.facts.append(('Net change', change))
    proof = _proof(f, 'finance_adjustment')
    note = f.field('note', 'Reason', 'What does this change correct, and how does the evidence support it?')
    body = dict(source_id=source_id, reference=ref, kind=kind, lines=lines, evidence_id=proof,
                note_text=note, expected=f.case.revision)
    f.confirm('Confirm reporting adjustment', body, 'I’ll save this for review. This will not post anything to the ledger.')
    row = analysis.adjustment(f.actor, f.case.pk, **body)
    return _receipt(f, row.pk, f'Saved {ref} v{row.number} as reporting adjustment #{row.pk}. '
                    'It needs a separate review before mapping. The ledger is unchanged.', 'Awaiting review')


def _receipt(f, pk, text, status):
    f.case.refresh_from_db(fields=['revision'])
    return Reply(text, title=f.title, status=status, suggestions=[f'Show reporting adjustment #{pk}', f'Review reporting adjustment #{pk}'],
                 state=dict(case_id=str(f.case.pk), revision=f.case.revision, action='show'))


def _mapping_step(f, row, reply):
    if can(f.actor, f.case, 'finance.calculate'):
        reply.answer += (f"\nFor the next mapping, choose source #{row['source_id']} and "
                         f"{row['reference']} v{row['version']}. The source and approvals will be checked again.")
        reply.suggestions = ['Map the reviewed source', f"Show reporting adjustment #{row['id']}"]
    return reply


def _inspect(f):
    review = f.state['action'] == 'review'
    if review:
        require(f.actor, f.case, 'finance.review')
    latest = FinanceAdjustment.objects.filter(source__case=f.case).values('source_id', 'reference').annotate(last=Max('pk')).values('last')
    rows = FinanceAdjustment.objects.filter(pk__in=latest).order_by('-pk')
    if f.state.get('target'):
        rows = rows.filter(pk=f.state['target'])
        if not rows.exists():
            raise Unavailable('That adjustment is missing or superseded here. Check the latest reporting adjustments.')
    pk = f.choose('adjustment', 'Adjustment', [(r.pk, f'Adjustment #{r.pk} · {r.reference} · v{r.number} · source #{r.source_id}')
                                               for r in rows[:120]], empty='No current adjustments here. You can capture a reporting adjustment.')
    row = f.read(accounting.adjustment, str(f.case.pk), pk)
    details = [f"{row['kind'].capitalize()} · evidence #{row['evidence_id']} · {row['review_verdict'] or 'awaiting review'}"]
    details.extend(f"{line['account']} · {line['amount']}" for line in row['lines'])
    if not review:
        reply = _receipt(f, pk, '\n'.join([f.facts[-1][1], *details]), 'Checked')
        return _mapping_step(f, row, reply) if row['review_verdict'] == 'approve' else reply
    detail = '\n'.join(details)
    f.facts.append(('Details', detail))
    matrix = reference_values(active_component('D05.decision_action_matrix', f.case))[0]
    rules = [r for r in matrix.get('finance', []) if r['purpose'] == 'adjustment']
    if not rules:
        raise Unavailable('No adjustment review authority is configured here.')
    role = f.choose('role', 'Review role', [(name, name) for name in sorted({r['role'] for r in rules})])
    verdicts = {a for r in rules if r['role'] == role for a in r['actions']}
    verdict = f.choose('verdict', 'Decision', [(a, a.capitalize()) for a in ('approve', 'return', 'reject') if a in verdicts],
                       auto=False, prompt=detail + '\nHow should this adjustment be reviewed?')
    proof = _proof(f, 'finance_review')
    note = f.field('note', 'Review note', 'What did you verify, or what needs to change?')
    body = dict(case_revision=row['case_revision'], role=role, verdict=verdict, evidence_id=proof, note=note)
    f.confirm('Confirm adjustment review', body, 'I’ll record your decision for this exact version.')
    receipt = invoke(f.actor, accounting.review_adjustment, str(f.case.pk), pk, body=body)
    reply = _receipt(f, pk, f"Review #{receipt['id']} recorded for adjustment #{pk} · {verdict}. The ledger is unchanged.", 'Recorded')
    return _mapping_step(f, row, reply) if verdict == 'approve' else reply


def handle(c, question, previous, key, *, hint=None):
    if normal(question) in CANCEL:
        return Reply('I set the draft aside.', status='Cancelled')
    opening = OPEN.fullmatch(normal(command_text(question)))
    state = previous
    if opening:
        verb, target = opening.groups()
        action = 'review' if verb == 'review' else 'create' if verb in ('add', 'capture', 'record', 'create') else 'show'
        if target and action == 'create':
            return Reply('To revise an adjustment, use its original source and reference.', suggestions=[CREATE])
        state = dict(flow='adjustments', action=action, target=int(target) if target else None)
    try:
        f = Flow(c, question, state, key)
        f.title = 'Reporting adjustment'
        project(f, None, rows=_projects(c))
        accounting.case_for(c.actor, f.case.pk)
        f.state['revision'] = f.case.revision
        return _create(f) if state['action'] == 'create' else _inspect(f)
    except Stop as stop:
        return stop.args[0]
    except (PermissionDenied, Http404):
        return Reply('Your current access or review authority does not allow this step.', status='Access required')
    except Unavailable as exc:
        return Reply(exc.message, status='Check required', suggestions=['List reporting adjustments'])
    except ValidationError:
        return Reply('I could not verify this source, evidence or review policy. Check the current version before retrying.',
                     status='Check required', suggestions=['List reporting adjustments'])

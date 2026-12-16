"""F27 keeps a replacement request, its review and the successor seal separate."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.finance import performance
from apps.finance.models import FinancePeriod, FinanceRestatement, FinanceRun
from apps.identity.services import require
from apps.policy.services import active_component, reference_values

from .chat_line_tools import Flow, Stop, cases, command_text
from .chat_types import Reply


OPEN = re.compile(r'(?:please )?(request|review|seal) (?:a |the )?(?:historical )?restatement', re.I)
GRANTS = {'request': 'finance.restatement', 'review': 'finance.review', 'seal': 'finance.seal'}
CONFIRM = {'request': 'Confirm restatement request', 'review': 'Confirm restatement decision',
           'seal': 'Confirm replacement seal'}


def matches(question, state):
    return bool(state.get('asking') or OPEN.fullmatch(command_text(question).strip().rstrip('.?')))


def needs_worker(*args, **kwargs):
    return False


def _scope(c, project, action):
    case = cases(c).filter(pk=project).first()
    if c.persona != 'chidi' or not case:
        raise PermissionDenied
    require(c.actor, case, 'finance.read')
    require(c.actor, case, GRANTS[action])
    return case


def current(c, state):
    try:
        if state.get('case_id'):
            case = _scope(c, state['case_id'], state['action'])
            return case.revision == state['revision']
        return c.persona == 'chidi'
    except (PermissionDenied, ValidationError):
        return False


def _proof(f, kind):
    rows = f.case.evidence.filter(kind=kind).order_by('-pk').values_list('pk', 'version')
    return f.choose('evidence_id', kind.replace('_', ' ').title(), [
        (pk, f'Evidence #{pk} · v{version}') for pk, version in rows], auto=False)


def _request(f):
    case = f.case
    periods = FinancePeriod.objects.filter(case=case, replacement__isnull=True).order_by('-pk')
    original_id = f.choose('period', 'Sealed period', [
        (row.pk, str(row)) for row in periods.only('pk', 'manifest')], auto=False)
    original = periods.get(pk=original_id)
    scope = original.manifest
    runs = FinanceRun.objects.filter(case=case, kind='formula', result__period=scope['period'],
                                     result__entity=scope['entity'], result__currency=scope['currency'],
                                     financeperiod__isnull=True).order_by('-pk')
    revised = f.choose('run', 'Proposed figures', [
        (pk, f'Run #{pk} · source #{source}') for pk, source in runs.values_list('pk', 'source_id')],
        auto=False, empty='I need a revised calculation for that same company, month and currency.')
    proof = _proof(f, 'finance_restatement')
    reason = f.field('reason', 'Reason', 'Why should these previously reported figures change?', max_len=4000)
    f.confirm(CONFIRM['request'], [case.revision, original_id, revised, proof, reason],
              'Request a review of the revised figures. The original period stays in place.')
    item = performance.request_restatement(f.actor, case.pk, original_id, revised, proof, reason, case.revision)
    return (f"Restatement #{item.pk} awaits review. {len(item.impact['performance_ids'])} comparison reports "
            "use the original period."), ['Review restatement']


def _review_or_seal(f, action):
    case = f.case
    requests = FinanceRestatement.objects.filter(
        case=case, original__replacement__isnull=True).select_related('original').order_by('-pk')
    key = f.choose('restatement', 'Request', [
        (r.pk, f'#{r.pk} · {r.original} → run #{r.proposed_id}') for r in requests], auto=False)
    item = requests.get(pk=key)
    impact = item.impact
    description = (f"Original evidence #{item.evidence_id}. Reason supplied by the requester · {item.rationale}\n"
                   f"Business units before · {', '.join(impact['old_bu_keys']) or 'none'}. "
                   f"After · {', '.join(impact['new_bu_keys']) or 'none'}.\n"
                   f"Comparison reports affected · {len(impact['performance_ids'])}.")
    if action == 'seal':
        if not performance.current_decision(case, 'restatement', restatement=item)['valid']:
            return ('I need a current approval for this exact request before sealing a replacement.',
                    ['Review restatement'])
        f.confirm(CONFIRM[action], [case.revision, key], 'Seal a successor and preserve the original.\n' + description)
        period = performance.seal_period(f.actor, case.pk, item.proposed_id, item.pk, case.revision)
        return f'Sealed period #{period.pk}. Original period #{period.predecessor_id} remains on record.', []
    verdict = f.choose('verdict', 'Decision', [(v, v.title()) for v in ('approve', 'return', 'reject')],
                       auto=False, prompt=description + '\nWhat is your decision?')
    matrix = active_component('D05.decision_action_matrix', case)
    roles = sorted({r['role'] for r in reference_values(matrix)[0].get('finance', [])
                    if r['purpose'] == 'restatement' and verdict in r['actions']})
    role = f.choose('role', 'Review role', [(r, r) for r in roles], auto=False)
    proof = _proof(f, 'finance_review')
    note = f.field('note', 'Review note', 'What supports your decision?', max_len=4000)
    f.confirm(CONFIRM[action], [case.revision, key, verdict, role, proof, note],
              'Record your decision on the request. Sealing is a separate step.\n' + description)
    decision = performance.decide(f.actor, case.pk, 'restatement', key, role, verdict, proof, note, case.revision)
    return (f'Decision #{decision.pk} · {decision.verdict} for restatement #{key}. The original remains in place.',
            ['Seal restatement'] if verdict == 'approve' else [])


def handle(c, question, previous, key, *, hint=None):
    if c.persona != 'chidi':
        raise PermissionDenied
    if question.strip().casefold() == 'cancel':
        return Reply('I discarded the restatement proposal.')
    opening = OPEN.fullmatch(command_text(question).strip().rstrip('.?'))
    state = dict(flow='restatement', action=opening[1].lower()) if opening else previous
    action = state.get('action')
    if action not in GRANTS:
        return Reply('Choose Request restatement, Review restatement or Seal restatement.', status='Check required')
    f = Flow(c, question, state, key)
    f.title = action.title() + ' restatement'
    try:
        with transaction.atomic():
            project = f.choose('project', 'Project', [
                (str(p.pk), f'{p.title} · {str(p.pk)[:8]}', p.title)
                for p in cases(c).only('pk', 'title').order_by('title', 'pk')])
            case = f.case = _scope(c, project, action)
            if state.get('case_id') == project and case.revision != state['revision']:
                return Reply('The project changed. Reopen this step to review the latest figures.',
                             suggestions=[f.title], status='Check required')
            f.state.update(case_id=project, revision=case.revision)
            text, suggestions = _request(f) if action == 'request' else _review_or_seal(f, action)
            case.refresh_from_db(fields=['revision'])
            return Reply(text, suggestions=suggestions, kind='lines', status='Checked',
                         state=dict(case_id=project, revision=case.revision, action=action))
    except Stop as stop:
        result = stop.args[0]
        result.kind = 'lines'
        return result
    except PermissionDenied:
        return Reply('Your current access or review authority does not allow this step.', status='Check required')
    except ValidationError as exc:
        return Reply('No change was saved. ' + ' '.join(exc.messages)[:400],
                     suggestions=[f.title], status='Check required')

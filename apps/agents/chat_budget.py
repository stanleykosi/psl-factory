"""Evidence-backed budget versions, independent decisions and first month seals."""
import csv
import re
from datetime import datetime

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from adapters.finance_budgets import COLUMNS, KEY, read_budget
from apps.core.evidence_access import public_evidence
from apps.core.services import add_evidence
from apps.core.workbench import granted
from apps.finance import performance
from apps.finance.models import FinanceBudget, FinancePeriod, FinanceRun
from apps.identity.services import require
from apps.policy.services import active_component, reference_values

from .chat_line_inputs import project
from .chat_line_tools import Flow, Stop, attachment, cases, command_text, file_for, normal, past
from .chat_types import Reply


CAPTURE = 'Capture budget version'
REVIEW = 'Review budget version'
SEAL = 'Seal monthly output'
GRANTS = {CAPTURE: 'finance.budget', REVIEW: 'finance.review', SEAL: 'finance.seal'}
CONFIRM = {CAPTURE: 'Confirm budget capture', REVIEW: 'Confirm budget decision', SEAL: 'Confirm first seal'}


def _opening(question):
    q = normal(command_text(question)).removeprefix('please ')
    if re.fullmatch(r'(?:start|run|open) (?:process )?f11|(?:capture|save|record) (?:a |an explicit )?budget(?: version)?', q):
        return CAPTURE
    if re.fullmatch(r'review (?:a |the )?budget version', q):
        return REVIEW
    if re.fullmatch(r'seal (?:a |the )?(?:reviewed )?monthly output', q):
        return SEAL


def matches(question, state):
    return bool(_opening(question) or state.get('asking') and not question.endswith('?'))


def needs_worker(*args, **kwargs):
    return False


def _projects(c, action):
    return cases(c).filter(pk__in=granted(c.actor, [GRANTS[action]])).order_by('title', 'pk')


def current(c, state):
    if c.persona != 'chidi':
        return False
    if not state:
        return True
    try:
        scope = _projects(c, state['action'])
        if not state.get('case_id'):
            options = state.get('option_cases', [])
            return scope.filter(pk__in=options).count() == len(options)
        case = scope.filter(pk=state['case_id']).first()
        if not case or case.revision != state['revision']:
            return False
        require(c.actor, case, 'finance.read')
        require(c.actor, case, GRANTS[state['action']])
        for pk in state.get('private_files', {}).values():
            attachment(c.actor, case, pk)
        return True
    except (PermissionDenied, ValidationError):
        return False


def _reference(text):
    if not KEY.fullmatch(text):
        raise ValueError
    return text


def _proof(f, kind, label, extension='', help_text=''):
    """Pin each file separately. The approval upload cannot displace the figures."""
    files = f.state.setdefault('private_files', {})
    if extension and f.waiting == kind and f.state.get('attachments'):
        ids = f.state.pop('attachments')
        if len(ids) != 1:
            f.ask(kind, f'Attach one {extension} file for {label.lower()}.', upload=True)
        upload = attachment(f.actor, f.case, ids[0])
        if not upload.name.lower().endswith(extension) or upload.size > 400000:
            f.ask(kind, f'Use one UTF-8 {extension} file of up to 100,000 characters.', upload=True)
        files[kind] = upload.pk
    if kind in files:
        upload = attachment(f.actor, f.case, files[kind])
        f.state.setdefault('files', {})[kind] = [upload.pk, upload.sha256]
        f.facts.append((label, upload.name))
        return None, upload
    records = public_evidence(f.case.evidence.filter(kind=kind)).order_by('-pk')
    prompt = f'Choose the {label.lower()}.' + (f' Or attach one {extension} file. {help_text}' if extension else '')
    pk = f.choose(kind, label, [(pk, f'Evidence #{pk} · v{v}') for pk, v in records.values_list('pk', 'version')],
                  auto=False, upload=bool(extension), prompt=prompt, empty=prompt if extension else '')
    return pk, None


def _read(upload):
    try:
        text = file_for(upload).read().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValidationError('Use UTF-8 text for the budget and the approval evidence.') from None
    if not text.strip() or len(text) > 100000 or '\0' in text:
        raise ValidationError('Provide a nonempty text file of at most 100,000 characters.')
    return text


def _capture(f):
    case = f.case
    reference = f.field('reference', 'Reference', 'What is the budget reference? Use letters and digits, '
                        'with optional dots, hyphens, underscores or colons.', parse=_reference, max_len=100)
    cadence = f.choose('cadence', 'Budget periods', [('monthly', 'Monthly'), ('annual', 'Annual')])
    stamp = f.field('effective', 'Effective from', 'When did the budget take effect? Give a date and time in Lagos '
                    'time or an ISO timestamp with offset. Future dates are unavailable.', parse=past)
    basis = f.field('basis', 'Accounting basis', 'What accounting basis was used? Say Skip if unknown.',
                    skip=True, suggestions=['Skip'], max_len=100)
    completeness = f.choose('completeness', 'Coverage', [(k, k.title()) for k in ('complete', 'partial', 'unknown')],
                            prompt='How much of the budget is included?')
    source, csv_upload = _proof(f, 'finance_budget', 'Budget CSV', '.csv', 'Use these columns in order. ' + ','.join(COLUMNS))
    approval, txt_upload = _proof(f, 'finance_budget_approval', 'Budget approval evidence', '.txt',
                                  'Use the existing approval record from the budget owner.')
    body = _read(csv_upload) if csv_upload else case.evidence.get(pk=source).body
    proof = _read(txt_upload) if txt_upload else None
    rows, findings = read_budget(body, cadence)
    version = FinanceBudget.objects.filter(case=case, reference=reference).count() + 1
    summary = f'Capture {reference} v{version} with {len(rows)} rows. This version will need a separate Finance decision.'
    if version > 1:
        summary += ' Earlier versions will no longer be current for comparisons.'
    if findings:
        summary += f"\n{len(findings)} checks need attention. " + ' · '.join(findings[:3])
    f.confirm(CONFIRM[CAPTURE], [case.revision, source, approval, version], summary)
    expected = case.revision
    if csv_upload:
        source = add_evidence(f.actor, case.pk, 'finance_budget', body, f'Private CSV #{csv_upload.pk}', expected).pk
        expected += 1
    if txt_upload:
        approval = add_evidence(f.actor, case.pk, 'finance_budget_approval', proof,
                                f'Private approval record #{txt_upload.pk}', expected).pk
        expected += 1
    item = performance.capture_budget(f.actor, case.pk, reference, cadence, datetime.fromisoformat(stamp),
                                      completeness, source, approval, expected, accounting_basis=basis)
    if findings or completeness != 'complete':
        return Reply(f'Saved {item}. Resolve coverage and row issues in a new version before approval.',
                     status='Needs attention', suggestions=[CAPTURE])
    return Reply(f'Saved {item}. A Finance reviewer can now decide on this version.',
                 status='Saved', suggestions=[REVIEW])


def _review(f):
    case = f.case
    budgets = FinanceBudget.objects.filter(case=case).order_by('-pk')
    key = f.choose('budget', 'Budget', [(row.pk, str(row)) for row in budgets.only('reference', 'number')], auto=False)
    item = budgets.get(pk=key)
    summary = (f'{item.cadence.title()} · {item.completeness} · {len(item.rows)} rows · {len(item.findings)} issues. '
               f'Budget evidence #{item.evidence_id} and owner approval #{item.approval_evidence_id}.')
    verdict = f.choose('verdict', 'Decision', [(v, v.title()) for v in ('approve', 'return', 'reject')],
                       auto=False, prompt=summary + '\nWhat is your decision?')
    matrix = active_component('D05.decision_action_matrix', case)
    roles = sorted({r['role'] for r in reference_values(matrix)[0].get('finance', [])
                    if r['purpose'] == 'budget' and verdict in r['actions']})
    role = f.choose('role', 'Review role', [(r, r) for r in roles], auto=False)
    proof, _ = _proof(f, 'finance_review', 'Review evidence')
    note = f.field('note', 'Review note', 'What supports this decision?', max_len=4000)
    f.confirm(CONFIRM[REVIEW], [case.revision, key, verdict, role, proof, note], summary)
    record = performance.decide(f.actor, case.pk, 'budget', key, role, verdict, proof, note, case.revision)
    return Reply(f'Decision #{record.pk} · {record.verdict} for {item}.', status='Recorded',
                 suggestions=['Build BU comparison'] if verdict == 'approve' else [CAPTURE])


def _seal(f):
    case = f.case
    closed = set(FinancePeriod.objects.filter(case=case).values_list('manifest__entity', 'manifest__period'))
    rows = FinanceRun.objects.filter(case=case, kind='formula').order_by('-pk').values_list(
        'pk', 'result__entity', 'result__period', 'result__currency')
    available = [(pk, f'Run #{pk} · {entity} · {month} · {currency}')
                 for pk, entity, month, currency in rows if (entity, month) not in closed]
    if not available:
        return Reply('I found no calculated month awaiting its first seal. To revise a sealed month, '
                     'request a restatement and preserve the original.', status='Check required',
                     suggestions=['Start accounting preparation', 'Request restatement'])
    key = f.choose('run', 'Monthly calculation', available, auto=False)
    run = FinanceRun.objects.get(case=case, pk=key)
    review = performance.output_review(run)
    f.confirm(CONFIRM[SEAL], [case.revision, key, review.pk],
              f'Seal the month using output review #{review.pk}. Later revisions require a restatement.')
    sealed = performance.seal_period(f.actor, case.pk, key, None, case.revision)
    return Reply(f'Sealed {sealed}. It is now available for comparison.', status='Sealed',
                 suggestions=['Build BU comparison'])


def handle(c, question, previous, key, *, hint=None):
    if c.persona != 'chidi':
        raise PermissionDenied
    if normal(question) in ('cancel', 'stop', 'never mind'):
        return Reply('I discarded the proposal.')
    opening = _opening(question)
    state = dict(flow='budget', action=opening) if opening else previous
    action = state.get('action')
    if action not in GRANTS:
        return Reply('Choose a Finance step.', suggestions=list(GRANTS))
    f = Flow(c, question, state, key)
    f.title = action
    try:
        with transaction.atomic():
            scope = _projects(c, action)
            if not scope.exists():
                return Reply(f'I need permission for “{action}” on a project in your scope. Nothing was saved.',
                             status='Check required', suggestions=['Show my latest reports'])
            project(f, None, rows=scope)
            case = f.case
            require(f.actor, case, 'finance.read')
            require(f.actor, case, GRANTS[action])
            if state.get('case_id') == str(case.pk) and state['revision'] != case.revision:
                return Reply('The project changed. Reopen this step to check the latest version.',
                             status='Check required', suggestions=[action])
            f.state['revision'] = case.revision
            reply = {CAPTURE: _capture, REVIEW: _review, SEAL: _seal}[action](f)
            case.refresh_from_db(fields=['revision'])
            reply.state.update(case_id=str(case.pk), revision=case.revision, action=action)
            reply.kind, reply.title = 'lines', f.title
            return reply
    except Stop as stop:
        result = stop.args[0]
        result.kind = 'lines'
        return result
    except PermissionDenied:
        return Reply('Your current Finance access or decision authority does not cover this step.', status='Check required')
    except (ValidationError, csv.Error) as exc:
        detail = ' '.join(exc.messages)[:400] if isinstance(exc, ValidationError) else 'Use a valid budget CSV.'
        return Reply('No change was saved. ' + detail, suggestions=[action], status='Check required')

"""Private, versioned year-to-date company and business-unit comparisons."""
import re
from decimal import Decimal, localcontext

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.evidence_access import public_evidence
from apps.finance import performance
from apps.finance.models import FinanceBudget, FinancePerformance, FinancePeriod
from apps.identity.services import MissingGrant, require
from apps.policy.services import active_component, reference_values

from .chat_line_inputs import project
from .chat_line_tools import Flow, Stop, cases, command_text, normal
from .chat_types import Reply


OPEN = re.compile(r'(?:please )?(?:(?:start|run|launch) f(?:10|24|25|26)|'
                  r'(build|compare|calculate|review|prepare|run) (?:a |the )?'
                  r'(?:bu|business unit|company|period) (?:performance|comparison)(?: comparison)?)', re.I)
BUILD = 'Build BU comparison'
REVIEW = 'Review BU comparison'
CONFIRM = 'Confirm comparison'
DECIDE = 'Confirm comparison decision'


def matches(question, state):
    q = normal(command_text(question))
    return bool(OPEN.fullmatch(q) or state.get('asking') and (
        not question.endswith('?') or q in ('cancel', 'check again')))


def needs_worker(*args, **kwargs):
    return False


def _access(actor, case, review):
    require(actor, case, 'finance.read')
    require(actor, case, 'finance.review' if review else 'finance.performance')


def current(c, state):
    if c.persona != 'chidi':
        return False
    try:
        scope = cases(c)
        if not state.get('case_id'):
            options = state.get('option_cases', [])
            return not options or scope.filter(pk__in=options).count() == len(options)
        case = scope.filter(pk=state['case_id']).first()
        if not case or case.revision != state['revision']:
            return False
        _access(c.actor, case, state['review'])
        if state.get('report_id'):
            report = FinancePerformance.objects.filter(case=case, pk=state['report_id']).first()
            if not report:
                return False
            performance.ensure_current(report)
        return True
    except (PermissionDenied, ValidationError):
        return False


def _describe(report):
    result = report.result
    actual = [item['period'] for item in result['actual_manifest']]
    missing = [month for month in result['included_periods'] if month not in actual]
    budget = (f"budget #{result['budget_id']} v{result['budget_version']}" if result['budget_id']
              else 'no budget selected')
    lines = [f"Comparison #{report.pk} · {result['entity']} · {result['year_key']} through {result['cutoff']}.",
             f"{len(actual)} of {len(result['included_periods'])} months included · {budget}."]
    if missing:
        lines.append('Missing months · ' + ', '.join(missing) + '. Year-to-date actuals are unknown.')
    if result['prior_manifest']:
        lines.append('Prior months · ' + ', '.join(i['period'] for i in result['prior_manifest']))
    if result['findings']:
        lines.append('Needs attention · ' + ' · '.join(result['findings'][:3]))
        if len(result['findings']) > 3:
            lines.append(f"{len(result['findings']) - 3} more checks remain.")
    chart = []
    for row in result['chart'][:12]:
        unit = result['currency'] if row['unit'] == 'major_currency' else row['unit']
        label = f"{row['bu'] or 'Company'} · {row['label']} ({unit or 'currency unknown'})"
        values = result['by_bu'][row['bu']] if row['scope'] == 'bu' else result['company']
        variance = values[row['metric']]['variance']
        numbers = [row['actual'], row['budget'], variance]
        text = ' · '.join(f"{k} {v if v is not None else 'unknown'}" for k, v in zip(
            ('actual', 'budget', 'difference'), numbers))
        if result['prior_manifest']:
            text += " · prior " + (row['prior'] if row['prior'] is not None else 'unknown')
        lines.append(label + ' · ' + text)
        if None not in numbers and len(chart) < 6:
            with localcontext() as ctx:
                ctx.prec = 512
                a, b = Decimal(row['actual']), Decimal(row['budget'])
                extent = max(abs(a), abs(b)) or Decimal(1)
                chart.append(dict(label=label, current=row['actual'], previous=row['budget'], change=variance,
                                  current_bar=round(1000 * a / extent), previous_bar=round(1000 * b / extent)))
    if len(result['chart']) > 12:
        lines.append(f"Showing 12 of {len(result['chart'])} measures.")
    return '\n'.join(lines), dict(current='Actual', previous='Budget', rows=chart) if chart else {}


def _build(f):
    case = f.case
    config, method = performance.method(case)
    months = method['periods']
    periods = FinancePeriod.objects.filter(case=case, manifest__entity=method['entity'],
                                          replacement__isnull=True).order_by('manifest__period', 'pk')
    available = list(periods.values_list('pk', 'manifest__period', 'manifest__currency'))
    if not any(m in months for _, m, _ in available):
        return Reply(f"I need a sealed monthly result for {method['entity']} in {method['year_key']}. "
                     "Prepare and review the accounts, then have an authorised person seal the month.",
                     suggestions=['Start accounting preparation'], status='Check required')
    cutoff = f.choose('period', 'Last month to include', [(m, m) for m in months],
                      prompt='Through which month should I compare the year so far?', auto=False)
    expected = months[:months.index(cutoff) + 1]
    selected = [(pk, month, currency) for pk, month, currency in available if month in expected]
    if not selected:
        f.clear('period')
        f.ask('period', 'There are no sealed figures through that month. Choose a later month.',
              suggestions=[m for _, m, _ in available if m in months][:6])
    actual = [pk for pk, _, _ in selected]
    f.facts.append(('Sealed results', ', '.join(f'{m} {currency} #{pk}' for pk, m, currency in selected)))
    prior = f.several('prior', 'Earlier months for comparison', [
        (pk, f'{m} {currency} #{pk}', m) for pk, m, currency in available if m < months[0]], limit=12)
    budgets = FinanceBudget.objects.filter(case=case).order_by('-pk').values_list(
        'pk', 'reference', 'number', 'cadence', 'completeness')
    budget = f.choose('budget', 'Budget version', [
        (pk, f'#{pk} · {ref} v{v} · {cadence} · {status}', f'Budget {pk}') for pk, ref, v, cadence, status in budgets],
        auto=False, optional=True, prompt='Which budget version should I compare against? Skip leaves the target unknown.')
    warnings = []
    missing = [m for m in expected if m not in {row[1] for row in selected}]
    if missing:
        warnings.append('Missing sealed months · ' + ', '.join(missing) + '. Year-to-date actuals will be unknown.')
    if not budget:
        warnings.append('Budget and variance will be unknown.')
    if (method['prior_required'] or prior) and len(prior) != len(expected):
        warnings.append('The earlier comparison needs the same number of months.')
    effect = f"Calculate {method['entity']} for {method['year_key']} through {cutoff}."
    if warnings:
        effect += '\n' + '\n'.join(warnings) + '\nConfirm only if you want a partial result.'
    f.confirm(CONFIRM, [case.revision, config.pk, cutoff, actual, prior, budget], effect)
    report = performance.build(f.actor, case.pk, cutoff, actual, budget, prior, case.revision)
    text, chart = _describe(report)
    complete = report.result['status'] == 'complete'
    return Reply(text, comparison=chart, status='Calculated' if complete else 'Needs attention',
                 suggestions=[REVIEW] if complete else [BUILD], state={'report_id': report.pk})


def _review(f):
    case = f.case
    reports = FinancePerformance.objects.filter(case=case).order_by('-pk')
    pk = f.choose('report', 'Comparison', [(key, f'#{key} · {entity} through {month} · {status}') for
        key, entity, month, status in reports.values_list('pk', 'result__entity', 'result__cutoff', 'result__status')],
        auto=False)
    report = reports.get(pk=pk)
    performance.ensure_current(report)
    f.state['report_id'] = pk
    summary, _ = _describe(report)
    verdict = f.choose('verdict', 'Decision', [(v, v.title()) for v in ('approve', 'return', 'reject')],
                       prompt=summary + '\nWhat is your decision?', auto=False)
    matrix = active_component('D05.decision_action_matrix', case)
    roles = sorted({r['role'] for r in reference_values(matrix)[0].get('finance', [])
                    if r['purpose'] == 'performance' and verdict in r['actions']})
    role = f.choose('role', 'Review role', [(r, r) for r in roles], auto=False)
    evidence = public_evidence(case.evidence.filter(kind='finance_review')).order_by('-pk')
    proof = f.choose('evidence_id', 'Review evidence', [
        (key, f'Evidence #{key} · v{v}') for key, v in evidence.values_list('pk', 'version')], auto=False)
    note = f.field('note', 'Reason', 'What supports this decision?', max_len=4000)
    f.confirm(DECIDE, [case.revision, pk, verdict, role, proof, note], summary + '\nRecord your decision.')
    decision = performance.decide(f.actor, case.pk, 'performance', pk, role, verdict, proof, note, case.revision)
    return Reply(f"Decision #{decision.pk} · {decision.verdict} for comparison #{pk}.",
                 status='Recorded', state={'report_id': pk})


def handle(c, question, previous, key, *, hint=None):
    if c.persona != 'chidi':
        raise PermissionDenied
    if normal(question) in ('cancel', 'stop', 'never mind'):
        return Reply('I discarded the comparison proposal.')
    opening = OPEN.fullmatch(normal(command_text(question)))
    state = dict(flow='performance', review=opening[1] == 'review') if opening else previous
    if state.get('flow') != 'performance':
        return Reply('Choose a comparison task.', suggestions=[BUILD, REVIEW])
    f = Flow(c, question, state, key)
    f.title = REVIEW if state['review'] else BUILD
    try:
        with transaction.atomic():
            project(f, None, rows=cases(c).order_by('title', 'pk'))
            case = f.case
            _access(f.actor, case, state['review'])
            if state.get('case_id') == str(case.pk) and state['revision'] != case.revision:
                return Reply('The project changed. Reopen the comparison to check the figures.',
                             suggestions=[f.title], status='Check required')
            f.state.update(revision=case.revision)
            reply = _review(f) if state['review'] else _build(f)
            case.refresh_from_db(fields=['revision'])
            reply.state.update(case_id=str(case.pk), revision=case.revision, review=state['review'])
            reply.kind, reply.title = 'lines', f.title
            return reply
    except Stop as stop:
        reply = stop.args[0]
        reply.kind = 'lines'
        return reply
    except MissingGrant as exc:
        if exc.action in ('finance.performance', 'finance.review'):
            step = 'calculate' if exc.action == 'finance.performance' else 'review'
            return Reply(f'Your project access does not include permission to {step} this comparison. '
                         'Ask the project administrator to check the Finance permissions.', status='Check required')
        return Reply('This step requires current Finance access and verified source permissions.', status='Check required')
    except PermissionDenied:
        return Reply('This step requires current Finance access and verified source permissions.', status='Check required')
    except ValidationError as exc:
        return Reply('No change was saved. ' + ' '.join(exc.messages)[:400],
                     suggestions=[f.title], status='Check required')

"""Offer authorised existing records for Finance steps that cannot start from a blank form."""
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.http import Http404

from apps.documents.contracts import digest
from apps.workflows.factory_views import visible
from .chat_line_tools import Unavailable, cache_read, cases, normal
from .chat_types import Reply

GROUPS = {
    'assets': ('Fixed assets', 'finance-ppe/v1', 'Fixed asset stations', 'Start with a verified asset register.'),
    'schedules': ('Schedules', 'finance-schedules/v1', 'Schedule stations', 'Start with the schedule inventory.'),
    'forecast_stations': ('Forecast stations', 'finance-forecast/v1', 'Forecast stations',
                          'Start with a saved forecast scenario.'),
    'payroll': ('Payroll', 'finance-payroll/v1', 'Payroll stations', 'HR must release payroll to its named recipient.'),
    'bu': ('Business units', 'finance-bu/v1', 'BU stations', 'A reviewed staff match or accepted accounting event is required.'),
    'forecast': ('Forecasts', 'finance-forecast/v1', 'Show forecast scenario', 'A saved scenario is needed before calculation and review.'),
}
PAGES = {'assets': 'Show fixed asset stations', 'schedules': 'Show schedule stations',
         'forecast_stations': 'Show forecast stations', 'payroll': 'Show my payroll work', 'bu': 'Show BU stations',
         'forecast': 'Show forecast runs', 'contracts': 'Show contract register'}
PROCESSES = {'F16': 'payroll', 'F17': 'payroll', 'F18': 'payroll', 'F21': 'bu', 'F44': 'bu',
             'F31': 'contracts', 'F45': 'contracts', 'F40': 'forecast', 'F41': 'forecast', 'F43': 'forecast'}


def page(question):
    q = normal(question)
    match = re.fullmatch(r'(?:start|track|open|run|show) (?:process )?(f[0-9]{2})', q)
    if match:
        return PROCESSES.get(match[1].upper())
    return next((k for k, label in PAGES.items() if q == normal(label)), None)


def matches(question, state):
    return bool(page(question))


def _contracts(c):
    from apps.core.models import Evidence
    from apps.finance.contract_coverage import CoverageTerms, CoveragePreparationRequest
    from .chat_contract_terms import _read

    scope = cases(c)
    sources = [
        ('terms', CoverageTerms.objects.filter(case__in=scope), 'Show contract terms'),
        ('draft', Evidence.objects.filter(case__in=scope, kind='coverage_terms'), 'Draft contract terms from evidence'),
        ('request', CoveragePreparationRequest.objects.filter(assessment__terms__case__in=scope), 'Show contract preparation'),
    ]
    for subject, rows, label in sources:
        for pk in rows.order_by('-pk').values_list('pk', flat=True)[:5]:
            try:
                terms = _read(c, dict(subject=subject, target=pk))
            except (PermissionDenied, ObjectDoesNotExist, ValidationError, Unavailable, Http404):
                continue
            yield f'{terms.case.title} · {label} #{pk}', f'{label} #{pk}'


def _read(c, group):
    if c.persona != 'chidi':
        raise PermissionDenied
    if group == 'contracts':
        return list(_contracts(c))
    _, definition, verb, _ = GROUPS[group]
    rows = visible(c.actor).filter(case__in=cases(c), definition=definition).exclude(
        status='cancelled').order_by('-updated_at', '-pk')[:8]
    return [(f"{w.case.title} · Work #{w.pk} · {w.status.replace('_', ' ')}", f'{verb} for work #{w.pk}')
            for w in rows]


def current(c, state):
    group = state['group']
    return cache_read(c, ('finance-index', group), lambda: digest(_read(c, group))) == state['pin']


def handle(c, question, previous, key, *, hint=None):
    from .chat_lines import choices
    group = page(question)
    rows = _read(c, group)
    if group == 'contracts':
        title = 'Contract coverage'
        need = 'I need a contract declaration with the service, billing period and register references before drafting terms.'
    else:
        title, _, _, need = GROUPS[group]
    options = [command for _, command in rows[:5]]
    if group in ('assets', 'schedules', 'forecast_stations'):
        options.extend(label for _, label in choices(c, (GROUPS[group][1],)))
    elif group in ('forecast', 'bu'):
        line = GROUPS[group][1]
        options.extend(label for _, label in choices(c, (line,)))
        options.append('Generate a cash forecast' if group == 'forecast' else 'Generate business unit financials')
    elif group == 'contracts':
        options.append('Show my invoices')
    else:
        options.append('Show HR disclosures')
    if rows:
        answer = 'Recent records in your scope\n\n' + '\n'.join('• ' + label for label, _ in rows)
    else:
        answer = 'I found no accessible match in the latest records I checked. ' + need
    return Reply(answer, title=title, status='Choose a record' if rows else 'Source needed',
                 state=dict(group=group, pin=digest(rows)), suggestions=options, kind='lines')

"""F19 staff-cost previews and F20 shared-service staff work, via scoped native services."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.core.factory_api import accounting, business_units, intake
from apps.core.models import Case
from apps.core.read_budget import ReadLimit
from apps.documents.contracts import digest
from apps.finance import analysis, bu
from apps.finance.allocation import POOLS
from apps.finance.coordinator_accounts import allocation_rows
from apps.finance.mapping import effective
from apps.finance.models import FinanceRun
from apps.finance.rules import total
from apps.identity.services import require
from apps.policy.bu_validators import STAFF
from apps.policy.services import reference_values
from apps.workflows import factory_bu

from .chat_line_inputs import project
from .chat_line_tools import Flow, Stop, Unavailable, cache_read, command_text, invoke, normal
from .chat_types import Reply, money

HEADCOUNT = 'Allocate staff costs by headcount'
SHARED = 'Prepare shared-service allocation'
CONFIRM = 'Confirm staff allocation'
CANCEL = {'cancel', 'never mind', 'stop', 'start over'}
OPEN = re.compile(
    r'(?:(?:please|can you|could you|help me) )?(?:start|run|launch|do|prepare|calculate|allocate|share|split|build) '
    r'(?:the )?(?:(?P<pool>f19|(?:other |pooled )?staff costs? by headcount|headcount allocation)'
    r'|(?P<shared>f20|(?:standard )?shared services? (?:staff )?(?:costs?|(?:cost )?allocation)))')


def matches(question, state):
    return bool(OPEN.fullmatch(normal(command_text(question))) or state.get('asking') and not question.endswith('?'))


def needs_worker(*args, **kwargs):
    return False


def _projects(c, shared):
    from .assistant import open_cases
    if c.persona != 'chidi' or not c.actor.is_active:
        raise PermissionDenied
    rows = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    if shared:
        rows = rows.filter(pk__in=intake.start_projects(c.actor, factory_bu.DEFINITION))
    return rows.filter(tenant=c.case.tenant, synthetic=c.case.synthetic)


def current(c, state):
    if not state:
        return True
    try:
        shared, key = state['shared'], state.get('case_id')
        rows = _projects(c, shared)
        if not key:
            ids = state.get('option_cases', [])
            return rows.filter(pk__in=ids).count() == len(ids)
        case = cache_read(c, ('allocation', key, shared), lambda: rows.filter(pk=key).first())
        if not case:
            return False
        if shared:
            for grant in ('bu.private.read', 'payroll.private.read', 'bu.read', 'payroll.read'):
                require(c.actor, case, grant)
            if state.get('work_id'):
                from apps.workflows.models import FactoryWork
                work = FactoryWork.objects.filter(case=case, pk=state['work_id'], definition=factory_bu.DEFINITION).first()
                return bool(work and factory_bu.source(work, c.actor, current=False))
        else:
            require(c.actor, case, 'finance.read')
            require(c.actor, case, 'finance.calculate')
            if state.get('hr_run') and state.get('revision') == case.revision:
                # Snapshot retention or recipient authorization can expire without a case edit.
                def basis_current():
                    run = FinanceRun.objects.filter(pk=state['hr_run'], case=case, actor=c.actor, kind='allocation').first()
                    return bool(run and analysis.ensure_current(run))
                return cache_read(c, ('allocation-basis', state['hr_run']), basis_current)
        return state.get('revision') == case.revision
    except (PermissionDenied, ValidationError, Http404, ReadLimit):
        return False


def _headcount(f):
    case = accounting.case_for(f.actor, f.case.pk)
    require(f.actor, case, 'finance.calculate')
    rows = FinanceRun.objects.filter(case=case, kind='mapping').order_by('-pk').values_list(
        'pk', 'source_id', 'result__entity', 'result__period', 'result__currency')[:120]
    pk = f.choose('mapping', 'Mapping', [
        (pk, f'Mapping #{pk} · source #{source} · {entity} · {period} · {currency}', f'Mapping {pk}')
        for pk, source, entity, period, currency in rows],
        empty='I need an accounting mapping before I can allocate staff costs. Map a reviewed source first.')
    parent = FinanceRun.objects.select_related('source__case').get(pk=pk, case=case, kind='mapping')
    data = parent.result
    pools = {row['pool'] for row in data['rows'] if row['metric'] == 'staff_cost' and row['treatment'] == 'pool'}
    if not pools:
        raise Unavailable('This mapping has no pooled staff costs. Check the account classifications or choose another mapping.')
    metrics = ['staff_cost']
    snapshot, configs = analysis.stage_snapshot(f.actor, parent.source, 'allocation', parent, dict(metrics=metrics))
    rules = effective(reference_values(configs[POOLS]), data['entity'], data['period']) if POOLS in configs else []
    headcount = {r['pool'] for r in rules if r['metric'] == 'staff_cost' and r['method'] == 'headcount_weighted'}
    if not pools & headcount:
        raise Unavailable('No headcount rule covers these staff pools for this period. Finance needs to check the pool rules.')
    f.facts.append(('Headcount pools', ', '.join(sorted(pools & headcount))))
    f.confirm(CONFIRM, [pk, case.revision, digest(snapshot)], 'I’ll prepare a staff-cost preview using the configured '
              'rules for every staff line. I’ll show the headcount share separately. This does not post to the ledger.')
    run = analysis.allocate(f.actor, case.pk, pk, metrics, case.revision)
    selected = allocation_rows('F19', run)
    balance = run.result['conservation']['staff_cost']
    currency = data['currency']
    complete = bool(selected and run.result['status'] == 'complete' and balance['conserved']
                    and all(r['status'] == 'allocated' for r in selected))
    lines = [f"Staff allocation preview #{run.pk} · {data['period']} · mapping #{pk}",
             f"Headcount pools · {len(selected)} lines · {money(currency, total(r['amount'] for r in selected))}"]
    for unit in run.result['bu_keys']:
        amounts = [r['allocations'][unit] for r in selected if unit in r['allocations']]
        if amounts:
            lines.append(f'{unit} · {money(currency, total(amounts))} allocated')
    for name in ('source', 'allocated', 'unallocated', 'residual', 'company_only'):
        lines.append('All staff · ' + name.replace('_', ' ') + ' · ' + money(currency, balance[name]))
    if not complete:
        lines.append('The preview needs review. Unresolved amounts are not final.')
        lines.extend(run.result['findings'][:6] or ['Check the parent mapping and allocation rules.'])
    lines.append('No ledger entry was posted.')
    case.refresh_from_db(fields=['revision'])
    return Reply('\n'.join(lines), title=f.title, status='Preview ready' if complete else 'On hold',
                 state=dict(shared=False, case_id=str(case.pk), revision=case.revision,
                            hr_run=run.pk if run.snapshot.get('hr_basis_access') else None))


def _shared(f):
    options = f.read(business_units.intake_options, str(f.case.pk))
    pk = f.choose('payroll_id', 'Payroll match', [
        (r['id'], f"Match #{r['id']} · {r['reference']}", f"Match {r['id']}") for r in options['payroll']],
        empty='No payroll match is available to you here. Finish the HR match and check your payroll access.')
    inputs = dict(mode='staff', payroll_id=pk, source_id=None, rule_ids=[], comparison=None)
    _, _, scope, _ = factory_bu.inputs_checked(f.actor, f.case, inputs)
    _, policy = bu.config(STAFF, f.case, scope)
    inventory = bu.exception_inventory(f.case, pk, policy['components'])
    rules = [r for r in inventory if r['verdict'] != 'revoke']
    inputs['rule_ids'] = [r['rule_id'] for r in rules]
    f.facts.extend([('Scope', f"{scope['entity']} · {scope['period']} · {scope['currency']}"),
                    ('Standard method', policy['standard_method'].replace('_', ' ')),
                    ('Exception rules', ', '.join(f"#{r['rule_id']} ({r['verdict']})" for r in rules) or 'None on file')])
    body = dict(case_id=str(f.case.pk), case_revision=options['case_revision'], line=factory_bu.DEFINITION,
                idempotency_key='staff-' + digest([str(f.case.pk), f.actor.pk, inputs]),
                intake=dict(inputs=inputs), background=True)
    f.confirm(CONFIRM, [body, inventory], 'I’ll start the business-unit allocation with all current exception rules. '
              'The calculation waits for required reviews. Publishing is a separate decision.')
    result = invoke(f.actor, intake.start, body=body)
    work = result['work_id']
    held = result.get('background') == 'held'
    text = 'Background processing is on hold.' if held else 'Check the stations for the calculation and required reviews.'
    return Reply(f'Shared-service allocation · work #{work}. {text}', title=f.title, work_id=work,
                 status='On hold' if held else 'Work recorded', suggestions=[f'Show BU stations for work #{work}'],
                 state=dict(shared=True, case_id=str(f.case.pk), work_id=work))


def handle(c, question, previous, key, *, hint=None):
    if normal(question) in CANCEL:
        return Reply('I discarded the allocation proposal.', status='Cancelled')
    opening = OPEN.fullmatch(normal(command_text(question)))
    state = dict(flow='allocations', shared=bool(opening['shared'])) if opening else previous
    try:
        shared = state['shared']
        f = Flow(c, question, state, key)
        f.title = 'Shared-service staff allocation' if shared else 'Staff costs by headcount'
        project(f, factory_bu.DEFINITION if shared else None, rows=_projects(c, shared))
        f.state['revision'] = f.case.revision
        return _shared(f) if shared else _headcount(f)
    except Stop as stop:
        return stop.args[0]
    except (PermissionDenied, Http404):
        return Reply('I can’t access this allocation with your current project permissions.', status='Access required')
    except Unavailable as exc:
        return Reply(exc.message, status='Check required', suggestions=[SHARED if shared else HEADCOUNT])
    except (ValidationError, ReadLimit):
        return Reply('Check the selected source, approvals and effective allocation policy before retrying.',
                     status='Check required', suggestions=[SHARED if shared else HEADCOUNT])

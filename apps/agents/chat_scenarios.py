"""Capture evidenced cash scenarios or advance a reviewed run from Chidi."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import OuterRef, Subquery

from adapters.forecast import scenario
from apps.core.services import add_evidence
from apps.core.workbench import granted
from apps.finance import forecast
from apps.finance.models import ForecastReview, ForecastRun
from apps.identity.services import require

from .chat_line_tools import Flow, Stop, cases, command_text, file_for
from .chat_types import Reply


OPEN = re.compile(r'(?:please )?(capture|roll[ -]forward) (?:a |the )?(?:cash )?forecast(?: scenario)?', re.I)
CONFIRM = 'Confirm scenario'


def matches(question, state):
    return bool(state.get('asking') or OPEN.fullmatch(command_text(question).strip().rstrip('.?')))


def needs_worker(*args, **kwargs):
    return False


def _current_parent(run):
    """A standalone scenario needs current approval. Station work also needs its release."""
    from apps.workflows import factory_forecast as native, finance_forecast_records
    from apps.workflows.models import FactoryWork
    # Rolling forward takes the strict check, not only that the approval still stands.
    try:
        forecast.approved(run)
    except (PermissionDenied, ValidationError):
        return False
    works = FactoryWork.objects.filter(case=run.case, definition=native.DEFINITION,
                                       request__scenario_reference=run.scenario.reference)
    for work in works.select_related('source_head'):
        try:
            scenario, selection = native.source(work, current=False)
        except (PermissionDenied, ValidationError):
            return False
        if selection['audience'] != 'group' and (
                scenario.pk != run.scenario_id or not finance_forecast_records.released(work, run)):
            return False
    return True


def _scope(c, pk):
    if c.persona != 'chidi':
        raise PermissionDenied
    case = cases(c).filter(pk=pk).first()
    if not case:
        raise PermissionDenied
    require(c.actor, case, 'finance.read')
    require(c.actor, case, 'finance.forecast.capture')
    return case


def current(c, state):
    try:
        if state.get('case_id'):
            case = _scope(c, state['case_id'])
            if state.get('attachments'):
                require(c.actor, case, 'evidence.add')
            return case.revision == state['revision']
        return c.persona == 'chidi'
    except (PermissionDenied, ValidationError):
        return False


def _reference(text):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}', text):
        raise ValueError
    return text


def _capture(f):
    c = f.conversation
    allowed = cases(c).filter(pk__in=granted(c.actor, ['finance.forecast.capture']))
    if not allowed.exists():
        return Reply('You can check a cash forecast here. Saving a new scenario needs forecast capture '
                     'access on a project. No scenario was saved. I can check the available figures and '
                     'show what is missing for your chosen month.',
                     title='Forecast access', status='Check required',
                     suggestions=['Generate a cash forecast', 'Show my latest reports'])
    project = f.choose('project', 'Project', [
        (str(p.pk), f'{p.title} · {str(p.pk)[:8]}', p.title)
        for p in allowed.only('pk', 'title').order_by('title', 'pk')])
    case = f.case = _scope(c, project)
    if f.state.get('case_id') == project and f.state['revision'] != case.revision:
        return Reply('The project changed. Reopen the scenario to check the latest figures.', status='Check required')
    f.state.update(case_id=project, revision=case.revision)
    parent = None
    if f.state['roll']:
        latest = ForecastReview.objects.filter(run_id=OuterRef('pk')).order_by('-pk')
        runs = ForecastRun.objects.filter(case=case).annotate(
            decision=Subquery(latest.values('verdict')[:1])).filter(decision='approve').order_by('-pk')
        parent = f.choose('parent', 'Approved forecast', [
            (run.pk, f'Run #{run.pk} · {run.scenario.reference} v{run.scenario.number}')
            for run in runs.select_related('case', 'scenario') if _current_parent(run)], auto=False,
            empty='I need an approved forecast for this project before I can roll it forward.')
    if f.state.get('attachments'):
        upload = f.uploaded('file', 'Forecast file', {'.txt'}, 'Attach the forecast JSON as a UTF-8 text file.')
        if upload.size > 400000:
            raise ValidationError('Use a forecast file of up to 100,000 characters.')
        try:
            body = file_for(upload).read().decode('utf-8-sig')
        except UnicodeDecodeError:
            raise ValidationError('Save the forecast as UTF-8 text and try again.') from None
        evidence_id = None
    else:
        proofs = case.evidence.filter(kind='forecast_input').order_by('-pk')
        evidence_id = f.choose('evidence_id', 'Forecast input', [
            (pk, f'Evidence #{pk} · v{version}') for pk, version in proofs.values_list('pk', 'version')],
            auto=False, upload=True, prompt='Choose the forecast input or attach the structured forecast JSON as a .txt file.',
            empty='I need the forecast input. Attach the forecast JSON as a .txt file with the opening evidence '
                  'and source references for the cash you expect to receive and spend.')
        body = proofs.get(pk=evidence_id).body
    data = scenario(body)
    coverage = data['coverage']
    outgoing = sum(i['kind'] == 'outflow' for i in data['items'])
    unknown = sum(i['amount'] is None for i in data['items'] + data['openings'])
    cancelled = sum(r['disposition'] == 'cancel' for r in data['rollover'])
    if data['rollover'] and not parent:
        return Reply('This file carries decisions from a previous forecast. Choose Roll forward forecast.',
                     suggestions=['Roll forward forecast'], status='Check required')
    reference = f.field('reference', 'Reference', 'Give this scenario a short reference starting with a letter '
                        'or number. You can include dots, hyphens, underscores and colons.', max_len=100, parse=_reference)
    reason = f.field('reason', 'Reason', 'Why are you saving this version?')
    summary = (f"Save {data['entity']} · {data['currency']} as of {data['as_of']} "
               f"for {data['months'][0]} through {data['months'][-1]}.\n"
               f"Opening records · {len(data['openings'])} of {len(coverage['accounts'])} declared accounts.\n"
               f"Expected inflows · {len(data['items']) - outgoing} ({coverage['inflows']}). "
               f"Outflows · {outgoing} ({coverage['outflows']}).\n"
               f"Unknown amounts · {unknown}. Declared gaps · {len(coverage['omissions'])}.")
    if parent:
        summary += f"\nCarry {len(data['rollover']) - cancelled} items and cancel {cancelled} assumptions."
    f.confirm(CONFIRM, [case.revision, parent, evidence_id, reference, reason], summary)
    expected = case.revision
    if evidence_id is None:
        evidence_id = add_evidence(f.actor, case.pk, 'forecast_input', body,
                                   f'Private forecast upload #{upload.pk}', expected).pk
        expected += 1
    if parent:
        from apps.core.services import lock_case
        locked = lock_case(f.actor, case.pk, 'finance.forecast.capture', expected)
        if not _current_parent(ForecastRun.objects.get(case=locked, pk=parent)):
            raise ValidationError('The forecast needs current approval and any required release before roll-forward.')
    record = forecast.capture(f.actor, case.pk, reference, evidence_id, reason, expected, parent)
    return Reply(f'Saved scenario #{record.pk} · {reference} v{record.number}. '
                 'Calculation and review are still pending.', status='Saved', kind='lines',
                 state=dict(case_id=project, revision=expected + 1), suggestions=['Start a forecast scenario'])


def handle(c, question, previous, key, *, hint=None):
    if c.persona != 'chidi':
        raise PermissionDenied
    if question.strip().casefold() == 'cancel':
        return Reply('I discarded the forecast proposal.')
    opening = OPEN.fullmatch(command_text(question).strip().rstrip('.?'))
    state = dict(flow='scenario', roll=opening[1].lower() != 'capture') if opening else previous
    if not state.get('flow'):
        return Reply('Choose Capture forecast scenario or Roll forward forecast.', status='Check required')
    f = Flow(c, question, state, key)
    f.title = 'Roll forward forecast' if state['roll'] else 'Capture forecast scenario'
    try:
        with transaction.atomic():
            return _capture(f)
    except Stop as stop:
        result = stop.args[0]
        result.kind = 'lines'
        return result
    except PermissionDenied:
        return Reply('I can’t save a forecast with your current project access.', status='Check required')
    except ValidationError as exc:
        return Reply('No scenario was saved. ' + ' '.join(exc.messages)[:400], status='Check required',
                     suggestions=[f.title])

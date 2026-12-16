"""F43 reviewed cash projections. Delivery stays with the controlled publication queue."""
import json
import re

from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import transaction

from apps.core.factory_api import forecasting
from apps.core.models import Case
from apps.documents import controlled
from apps.documents.contracts import digest
from apps.documents.models import Publication, PublicationReceipt, Template
from apps.finance import coordinator_operations_cash as cash, forecast, forecast_documents, group_forecast
from apps.finance.models import ForecastBinding, ForecastRun
from apps.identity.services import require
from apps.workflows import factory_forecast

from .chat_line_tools import Flow, Stop, Unavailable, invoke
from .chat_types import Reply


OPEN = re.compile(r'(?:please )?(draft (?:a )?(?:cash )?forecast report for run|'
                  r'(?:show|open|check) (?:cash )?forecast report version) #?([1-9]\d{0,15})', re.I)
CONFIRM = 'Confirm forecast report action'
REVIEW = {'Approve disclosure': 'approve', 'Return disclosure': 'return', 'Reject disclosure': 'reject'}
PUBLISH = 'Publish forecast report'
MORE = 'Next report page'
ERRORS = (ObjectDoesNotExist, PermissionDenied, ValidationError, Unavailable)


def matches(question, state):
    q = question.strip().rstrip('?.')
    return bool(OPEN.fullmatch(q) or state.get('target') and (
        state.get('asking') or q.casefold() in {s.casefold() for s in [*REVIEW, PUBLISH, MORE, 'Cancel', CONFIRM]}))


def needs_worker(*args, **kwargs):
    return False


def _read(c, state):
    from .assistant import open_cases
    if c.persona != 'chidi':
        raise PermissionDenied
    cases = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    cases = cases.filter(tenant=c.case.tenant, synthetic=c.case.synthetic)
    if state['draft']:
        run = ForecastRun.objects.select_related('case', 'scenario').get(pk=state['target'], case__in=cases)
        cash.current_scenario(run.scenario, c.actor)
        require(c.actor, run.case, 'finance.publish')
        require(c.actor, run.case, 'document.draft')
        require(c.actor, run.case, 'document.read')
        review = forecast.approved(run)
        return run, digest([run.case.revision, run.sha256, review.pk])
    binding = ForecastBinding.objects.select_related('version__document', 'version__template', 'run__case').get(
        version_id=state['target'], run__case__in=cases)
    require(c.actor, binding.run.case, 'document.read')
    version = binding.version
    # Only the audience-filtered payload may be displayed. This also checks every receipt on confirmed delivery.
    observation = cash.publication(binding, c.actor)
    if digest(version.payload) != version.payload_sha256:
        raise PermissionDenied
    if version.audience == 'group':
        group_forecast.check_content(binding)
    publication = Publication.objects.select_related('job').filter(version=version).first()
    if publication and publication.job.status == 'confirmed' and not observation.receipt:
        raise PermissionDenied
    binding.checked_publication = publication
    status = [publication.pk, publication.job.status] if publication else None
    return binding, digest([binding.run.case.revision, version.payload_sha256, binding.snapshot, status])


def current(c, state):
    try:
        return not state or _read(c, state)[1] == state['pin']
    except ERRORS:
        return False


def _factory_work(binding):
    attempt = factory_forecast.Attempt.objects.filter(
        activity__work__case=binding.run.case, activity__work__definition=factory_forecast.DEFINITION,
        phase='observed', result__document_version=binding.version_id).select_related('activity__work').first()
    return attempt.activity.work if attempt else None


def _metrics(value):
    """Render only projected fields and preserve explicit unknowns and empty collections."""
    if isinstance(value, dict):
        return '\n'.join(k.replace('_', ' ').capitalize() + ' · ' + _metrics(v)
                         for k, v in value.items()) or '{}'
    if isinstance(value, list):
        return '\n\n' + '\n\n'.join(_metrics(v) for v in value) if value else '[]'
    if value is None:
        return 'Unknown'
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    return str(value)


def _section(section):
    heading, text = section['heading'], section['text']
    if heading == 'financial_metrics':
        try:
            text = _metrics(json.loads(text))
        except ValueError:
            pass
    return heading.replace('_', ' ').title() + '\n' + text


def _report(c, binding, pin, page=0):
    v = binding.version
    title = f'{v.audience.title()} forecast · version #{v.pk}'
    reopen = f'Show forecast report version #{v.pk}'
    text = '\n\n'.join(_section(section) for section in v.payload['sections'])
    pages = max(1, (len(text) + 2999) // 3000)
    page = min(page, pages - 1)
    state = dict(target=v.pk, draft=False, pin=pin, report_page=page)
    pub = binding.checked_publication
    summary = f"Run #{binding.run_id} · page {page + 1} of {pages}\n"
    options = []
    if pub:
        if pub.job.status == 'confirmed':
            receipts = list(PublicationReceipt.objects.filter(publication=pub).order_by('pk').values_list('pk', flat=True))
            summary += f"Verified {len(receipts)} recipient receipts · " + ', '.join(f'#{pk}' for pk in receipts[:12])
            status = 'Delivered'
        else:
            summary += f"Publication #{pub.pk} · {pub.job.status}. Delivery is unverified. Check this version again."
            status = 'Awaiting receipts'
            options = [reopen]
    else:
        status = 'Draft'
        decision = v.reviews.order_by('-pk').first()
        work = _factory_work(binding)
        if v.audience == 'group' and not decision:
            options = list(REVIEW)
            summary += 'Group disclosure needs an explicit decision on its contents and recipients.'
        elif decision and decision.verdict in ('return', 'reject'):
            summary += f'Decision · {decision.verdict}. Prepare a fresh report.'
            options = [f'Draft forecast report for run #{binding.run_id}']
        elif work:
            summary += f'Work #{work.pk} owns delivery. Check the original work for progress.'
            options = [reopen]
        else:
            summary += 'Check the approved audience and recipients before publishing.'
            options = [PUBLISH]
    if page + 1 < pages:
        options = [MORE]
    state['options'] = options
    return Reply(summary + '\n\n' + text[page*3000:(page+1)*3000], title=title, status=status,
                 state=state, suggestions=options, kind='lines')


def _show(c, version_id):
    binding, pin = _read(c, dict(draft=False, target=version_id))
    return _report(c, binding, pin)


def _draft(f, run):
    f.case, f.title = run.case, f'Forecast run #{run.pk}'
    audience = f.choose('audience', 'Audience', [(a, a.title()) for a in ('internal', 'management', 'group')],
                        auto=False, prompt='Who should this report be prepared for?')
    try:
        snapshot = forecast_documents.report_inputs(run, audience)
    except ValidationError:
        raise Unavailable('This audience needs a current approved projection. Group reports also require '
                          'an exact disclosure policy and independent expected output.') from None
    existing = ForecastBinding.objects.filter(run=run, version__audience=audience,
                                               snapshot=snapshot).order_by('-pk').first()
    if existing:
        last = existing.version.reviews.order_by('-pk').first()
        if not last or last.verdict not in ('return', 'reject'):
            return _show(f.conversation, existing.version_id)
    kind = 'finance_group_report' if audience == 'group' else 'finance_report'
    templates = Template.objects.filter(case=run.case, definition__document_type=kind,
                                        definition__audience_fields__has_key=audience).order_by('-pk')
    template = f.choose('template_id', 'Template', [(t.pk, f'{t} · #{t.pk}') for t in templates[:100]],
                        auto=False, empty='No template for this audience is available here. Cancel to choose another.')
    f.confirm(CONFIRM, [f.state['pin'], snapshot, template],
              f'Prepare a draft from reviewed run #{run.pk} in {run.case.title}. No delivery will be queued.')
    version = forecast_documents.draft(f.actor, run.case_id, run.pk, template, audience, run.case.revision)
    return _show(f.conversation, version.pk)


def _recipients(f, context):
    ids = context['recipients']
    people = get_user_model().objects.in_bulk(ids)
    if len(ids) > 50 or len(people) != len(ids):
        raise Unavailable('I can’t show the complete recipient list here. No publication was requested.')
    f.facts.extend([('Recipients', ', '.join(f'{people[pk].get_username()} (#{pk})' for pk in ids)),
                    ('Retention', f"{context['retention_days']} days")])


def _decide(f, binding):
    v, case = binding.version, binding.run.case
    f.case, f.title = case, f'{v.audience.title()} forecast · version #{v.pk}'
    action = f.state['action']
    work = _factory_work(binding)
    if action == PUBLISH and not work:
        _, context, _ = controlled.guard_reserve_publication(f.actor, case, v.pk)
        _recipients(f, context)
        f.confirm(CONFIRM, [f.state['pin'], context], f'Queue {f.title} for delivery to these recipients.')
        controlled.reserve_publication(f.actor, case.pk, v.pk, case.revision)
    elif action in REVIEW and v.audience == 'group':
        require(f.actor, case, 'document.review_controlled')
        verdict = REVIEW[action]
        role = f.choose('role', 'Review role', [(r, r) for r in binding.snapshot['projection']['reviewer_roles']],
                        auto=False)
        context = group_forecast.review_context(v, f.actor, role, verdict)
        _recipients(f, context)
        reason = f.field('reason', 'Rationale', 'What did you check, and why have you chosen this decision?')
        f.confirm(CONFIRM, [f.state['pin'], context, verdict, work.revision if work else None],
                  f'{action} · {f.title}. This records your decision under your own name.')
        if work:
            invoke(f.actor, forecasting.command, work.pk, body=dict(action='group_review', verdict=verdict,
                   expected_revision=work.revision, case_revision=case.revision, scenario_id=binding.run.scenario_id,
                   role=role, version_id=v.pk, reason=reason))
        else:
            group_forecast.review(f.actor, case.pk, v.pk, role, verdict, reason, case.revision)
    else:
        raise PermissionDenied
    return _show(f.conversation, v.pk)


def handle(c, question, previous, key, *, hint=None):
    q = question.strip().rstrip('?.')
    opening = OPEN.fullmatch(q)
    if q.casefold() == 'cancel':
        return Reply('I discarded the report proposal.')
    state = dict(target=int(opening[2]), draft=opening[1].lower().startswith('draft')) if opening else dict(previous)
    try:
        with transaction.atomic():
            record, pin = _read(c, state)
            if not opening and pin != state['pin']:
                raise Unavailable('The forecast or delivery changed. Reopen the version for a fresh reading.')
            state['pin'] = pin
            if state['draft']:
                return _draft(Flow(c, question, state, key), record)
            if opening:
                return _report(c, record, pin)
            if not state.get('asking'):
                action = next((s for s in state['options'] if s.casefold() == q.casefold()), '')
                if action == MORE:
                    return _report(c, record, pin, state['report_page'] + 1)
                if not action:
                    raise Unavailable('Please review the full current report before deciding.')
                state['action'] = action
            return _decide(Flow(c, question, state, key), record)
    except Stop as stop:
        reply = stop.args[0]
        reply.kind = 'lines'
        return reply
    except ERRORS as exc:
        return Reply(exc.message if isinstance(exc, Unavailable) else
                     'I couldn’t verify this version, its audience policy or your current authority. '
                     'Check the original version and its delivery status before retrying.',
                     status='Check required', kind='lines')

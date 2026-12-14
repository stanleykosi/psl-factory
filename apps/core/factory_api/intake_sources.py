"""Bounded source choices for Start work, under the native line's grants."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, F, Max, OuterRef, Q
from django.shortcuts import get_object_or_404

from apps.core.evidence_access import public_evidence
from apps.core.read_budget import ReadBudget, ReadLimit, limit_queries
from apps.documents.models import Template
from apps.documents.template_access import visible_templates
from apps.finance.fixed_charge import preparation_access
from apps.finance.forecast_workbook import source_ids as workbook_source_ids
from apps.finance.models import BillingCoverage, BillingPreparation, FinanceAdjustment, FinanceRun, FinanceSource
from apps.finance.models import ForecastScenario, Invoice, LedgerLineage, ScheduleWork
from apps.identity.services import require
from apps.pmo.issue_access import public_current_issues
from apps.pmo import commercial_intake
from apps.pmo.models import ChangeAuthorization, ChangeVersion, DeliveryDossier, DeliveryRecord
from apps.pmo.models import EmergencyAuthorization, EmergencyOutcome, EmergencyProfile, MeetingVersion
from apps.workflows import factory, factory_archive, factory_forecast_sources, factory_go_live, factory_handover

from .http import ID, REVISION, TEXT, Problem, array, choice, endpoint, nullable, obj
from .intake import STARTS, start_projects


PAGE_SIZE = 25
FIELD = {**TEXT, 'maxLength': 100}
DELIVERY_LINES = (
    'delivery-release/v1', 'delivery-hypercare/v1', 'delivery-go-live/v1',
    'delivery-handover/v1', 'delivery-closure/v1', 'delivery-archive/v1',
)
TEMPLATE_TYPES = {
    'pmo-minutes/v1': ('minutes',),
    'delivery-go-live/v1': ('project_artifact',),
    'delivery-handover/v1': ('project_artifact',),
    'delivery-closure/v1': ('project_artifact',),
    'pmo-emergency/v1': ('project_artifact', 'status_report'),
    'pmo-escalation/v1': ('project_artifact', 'status_report'),
    'finance-forecast/v1': ('finance_report', 'finance_group_report'),
}
EVIDENCE_FIELDS = {
    # The optional supporting file of a change: a file already on the project.
    'pmo-change/v1': {'evidence_id': ('document', 'requirements', 'client_feedback', 'screenshot')},
    'pmo-minutes/v1': {'data.evidence_id': ('meeting_notes',)},
    'delivery-go-live/v1': {f'inputs.{field}': (kind,) for field, kind in factory_go_live.KINDS.items()},
    'delivery-handover/v1': {f'inputs.{kind}': (kind,) for kind in factory_handover.FIELDS[1:]},
    'delivery-closure/v1': {'inputs.report_evidence_id': ('closure_report',)},
    'finance-schedules/v1': {'evidence_id': ('income_detail', 'schedule_inventory')},
    'rfp-response/v1': {
        'payload.response_evidence': ('rfp_response',), 'payload.public_terms': ('rfp_commercial_terms',),
        'payload.lessons': ('rfp_lessons',), 'payload.matrix.evidence_id': ('requirements', 'rfp_intake'),
        **{f'payload.sources.{kind}': (kind,) for kind in ('requirements', 'plan', 'costing')},
    },
}
TEMPLATE_FIELDS = {key: 'inputs.template_id' for key in TEMPLATE_TYPES} | {
    'pmo-minutes/v1': 'data.template_id', 'pmo-escalation/v1': 'template_id', 'finance-forecast/v1': 'value.template_id',
}


KIND_NAMES = {
    'rfp_intake': 'RFP intake', 'rfp_response': 'RFP response', 'rfp_commercial_terms': 'Public commercial terms',
    'rfp_lessons': 'Lessons from earlier bids', 'sow': 'Statement of work', 'uat': 'UAT sign-off',
    'ledger_source': 'Ledger source file', 'income_detail': 'Income schedule detail',
    'schedule_inventory': 'Fixed asset schedule inventory',
}


def day(value):
    return f'{value.day} {value:%b %Y}'


def plain(slug):
    """A stored slug as a plain phrase: 'closure_report' becomes 'Closure report'."""
    return KIND_NAMES.get(slug) or str(slug).replace('_', ' ').replace('-', ' ').strip().capitalize()


def titled(kind, version, source, created_at):
    """A document's own file name or title when it has one, else its plain kind name."""
    own = str(source or '').strip()
    internal = own.startswith('psl:') or '://' in own or '/' in own or own.startswith('synthetic:') or not own
    return f'{plain(kind) if internal else own[:80]}, v{version}, {day(created_at)}'


EVIDENCE = ('kind', 'version', 'source', 'created_at')


def version_text(name, version, created_at=None):
    return f'{name}, v{version}' + (f', {day(created_at)}' if created_at else '')


MEETING = ('meeting__reference', 'purpose', 'number', 'occurred_at')
MAPPING = ('source__entity', 'created_at')


def meeting_text(reference, purpose, number, occurred_at):
    return f'{purpose} ({reference}), v{number}, {day(occurred_at)}'


def mapping_text(entity, made):
    return f'Mapping notes for {entity}, {day(made)}'


def source_choices(actor, case, line, parent_id):
    evidence = case.evidence.all()
    public = public_evidence(evidence)
    choices = {
        field: (public.filter(kind__in=kinds), EVIDENCE, titled)
        for field, kinds in EVIDENCE_FIELDS.get(line, {}).items()
    }
    if line in DELIVERY_LINES:
        dossiers = DeliveryDossier.objects.filter(case=case).exclude(
            Exists(DeliveryRecord.objects.filter(dossier_id=OuterRef('pk'), kind='closure')))
        choices['dossier_id'] = (dossiers, ('candidate__reference', 'created_at'), lambda name, made: f'{name}, {day(made)}')
    if line in TEMPLATE_FIELDS:
        # A line grant does not admit a restricted template or a bound report.
        try:
            require(actor, case, 'document.read')
        except PermissionDenied:
            pass
        else:
            templates = Template.objects.filter(case=case, definition__document_type__in=TEMPLATE_TYPES[line])
            choices[TEMPLATE_FIELDS[line]] = (templates, ('name', 'version'), version_text)
    if line == 'delivery-archive/v1':
        choices.update({f'inventory.{kind}': (public.filter(kind=kind), EVIDENCE, titled)
                        for kind in factory_archive.required_kinds(case)})
    if line == 'planning/v1':
        latest = evidence.filter(kind='planning_packet').order_by('-version').values('pk')[:1]
        choices['packet_id'] = (evidence.filter(pk__in=latest), EVIDENCE, titled)
    if line == 'commercial/v1':
        # The start takes the current commercial intake record, not a commercial revision.
        latest = evidence.filter(kind=commercial_intake.KIND).order_by('-version').values('pk')[:1]
        choices['head_id'] = (evidence.filter(pk__in=latest), ('version', 'created_at'),
                              lambda version, made: f'Commercial intake, v{version}, {day(made)}')
    if line == 'pmo-issues/v1':
        issues = public_current_issues(case).filter(current__status__in=('Open', 'In Progress'))
        choices['issue_id'] = (issues, ('reference', 'current__title'), lambda ref, title: f'{ref} · {title}')
    if line == 'pmo-emergency/v1':
        current = EmergencyProfile.objects.filter(version__change__case=case, version__change__current_id=F('version_id'),
            version__incident__in=public, evidence__in=public)
        current = current.exclude(Exists(current.filter(version_id=OuterRef('version_id'), pk__gt=OuterRef('pk'))))
        choices['profile_id'] = (current, ('version__change__reference', 'version__description', 'version__number'),
                                 lambda ref, text, number: f'{ref}, v{number}: {text[:70]}')
        selected = current.filter(pk=parent_id)
        choices['inputs.authorization_id'] = (EmergencyAuthorization.objects.filter(profile__in=selected), ('created_at',),
                                              lambda made: f'Authorised {day(made)}')
        choices['inputs.outcome_id'] = (EmergencyOutcome.objects.filter(profile__in=selected), ('implemented_at',),
                                        lambda made: f'Implemented {day(made)}')
    if line == 'pmo-finance/v1':
        from apps.workflows.factory_invoice_intake import usage_candidates

        choices['usage_id'] = (
            usage_candidates(actor, case),
            ('coverage__customer', 'coverage__service', 'coverage__contract',
             'collective_acceptance__source__period', 'collective_acceptance__source__report_ref',
             'collective_acceptance__source__version'),
            lambda customer, service, contract, month, report, version:
                f'{customer} · {service} · {month} · {contract} · {report} v{version}',
        )
        coverage = BillingCoverage.objects.filter(case=case)
        current = coverage.exclude(Exists(coverage.filter(reference=OuterRef('reference'), version__gt=OuterRef('version'))))
        choices['coverage_id'] = (current, ('reference', 'version'), version_text)
        from apps.finance.signed_billing import billing_handoffs
        choices['handoff_id'] = (billing_handoffs(case), ('milestone__name',), lambda name: name)
        preparation = BillingPreparation.objects.filter(case=case).filter(
            Q(kind='fixed_contract') | Q(kind='usage', usage__collective_acceptance__isnull=False))
        choices['preparation_id'] = (preparation, ('kind', 'coverage__reference'),
                                     lambda kind, ref: f'{plain(kind)} billing, {ref}')
        choices['invoice_id'] = (Invoice.objects.filter(case=case, preparation__in=preparation, preparation_id=parent_id),
                                 ('reference', 'version'), version_text)
    if line == 'finance-forecast/v1':
        scenarios = ForecastScenario.objects.filter(case=case)
        current = scenarios.exclude(Exists(scenarios.filter(reference=OuterRef('reference'), number__gt=OuterRef('number'))))
        choices['value.scenario_id'] = (current, ('reference', 'number', 'created_at'), version_text)
    if line in ('pmo-minutes/v1', 'delivery-closure/v1'):
        # Retrospective metadata inherits the meeting source boundary.
        meetings = MeetingVersion.objects.filter(meeting__case=case, meeting__current_id=F('pk'),
                                                 evidence_id__in=public.values('pk'))
        if line == 'delivery-closure/v1':
            try:
                require(actor, case, 'meeting.read')
            except PermissionDenied:
                pass
            else:
                choices['inputs.retrospective_id'] = (meetings.filter(kind='retrospective'), MEETING, meeting_text)
        else:
            choices['data.meeting_version_id'] = (meetings, MEETING, meeting_text)
    if line == 'finance-ledger/v1':
        # factory.access has already enforced the ledger-private reader here.
        choices['evidence_id'] = (evidence.filter(kind='ledger_source'), EVIDENCE, titled)
        choices['predecessor_id'] = (LedgerLineage.objects.filter(case=case),
                                     ('evidence__kind', 'evidence__version', 'evidence__source', 'evidence__created_at'),
                                     lambda *values: f'Earlier reference: {titled(*values)}')
    if line in ('finance-schedules/v1', 'finance-ppe/v1'):
        mapping = FinanceRun.objects.filter(case=case, kind='mapping')
        if line == 'finance-ppe/v1':
            schedules = ScheduleWork.objects.filter(case=case)
            choices.update({'register_id': (schedules.filter(kind='ppe_register'), ('reference', 'version'), version_text),
                            'prior_id': (schedules.filter(kind='ppe_schedule'), ('reference', 'version'), version_text),
                            'ledger_id': (mapping, MAPPING, mapping_text)})
        else:
            choices['parent_id'] = (mapping, MAPPING, mapping_text)
    if line == 'finance-accounts/v1':
        sources = FinanceSource.objects.filter(case=case)
        heads = sources.values('batch_id').annotate(head=Max('pk')).values('head')
        sources = sources.filter(pk__in=heads)
        choices['source_id'] = (sources, ('entity', 'extracted_at'), lambda entity, at: f'{entity}, extracted {day(at)}')
        adjustments = FinanceAdjustment.objects.filter(source_id__in=sources.values('pk'), source_id=parent_id)
        choices['adjustment_ids'] = (adjustments, ('reference', 'number'), version_text)
    return choices


def scoped_finance_choices(actor, queryset, ids):
    if queryset.model is ForecastScenario:
        return set(queryset.filter(pk__in=ids, actor__is_active=True, actor__grant__case_id=F('case_id'),
                                   actor__grant__active=True, actor__grant__action='finance.forecast.capture')
                   .values_list('pk', flat=True))
    if queryset.model is Invoice:
        sources = ((row.pk, row.preparation) for row in queryset.filter(pk__in=ids).select_related('preparation'))
    else:
        sources = ((row.pk, row) for row in queryset.filter(pk__in=ids))
    visible = set()
    for key, preparation in sources:
        try:
            preparation_access(actor, preparation)
        except (PermissionDenied, ValidationError):
            continue
        visible.add(key)
    return visible


def positive_id(request, name):
    value = request.GET.get(name)
    if value is None:
        return None
    if len(value) > 19 or not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= ID['maximum']:
        raise Problem(422, 'invalid_filter', 'Choose a valid source reference or continuation.')
    return int(value)


@endpoint(response=obj({'case_revision': REVISION, 'fields': array(FIELD, limit=30), 'field': nullable(FIELD),
                       'items': array(obj({'id': ID, 'label': TEXT}), limit=PAGE_SIZE), 'next_before': nullable(ID)}),
          query={'line': choice(*STARTS), 'field': FIELD, 'before': ID, 'parent_id': ID}, required_query=('line',),
          summary='List authorised intake sources, using the selected parent for dependent fields')
def options(request, case_id):
    line, field = request.GET.get('line'), request.GET.get('field')
    if line not in STARTS or (field is not None and not 1 <= len(field) <= FIELD['maxLength']):
        raise Problem(422, 'invalid_filter', 'Choose a Start work type and a supported source field.')
    before, parent = positive_id(request, 'before'), positive_id(request, 'parent_id')
    actor = request.user
    case = get_object_or_404(start_projects(actor, line), pk=case_id)
    factory.access(actor, case, 'factory.start', line)
    with limit_queries(120):
        choices = source_choices(actor, case, line, parent)
        answer = {'case_revision': case.revision, 'fields': sorted(choices), 'field': field,
                  'items': [], 'next_before': None}
        if field is None:
            return answer
        if line == 'pmo-change/v1' and field == 'module_id':
            from apps.pmo import project_modules
            answer['items'] = [{'id': row['id'], 'label': project_modules.label(row)} for row in project_modules.current_modules(case)][:PAGE_SIZE]
            answer['fields'] = sorted([*choices, 'module_id'])
            return answer
        if field not in choices:
            raise Problem(422, 'invalid_filter', 'Choose a supported source field for this intake.')
        queryset, columns, *labels = choices[field]
        label = labels[0] if labels else lambda *values: ' · '.join(str(value) for value in values)
        if before is not None:
            queryset = queryset.filter(pk__lt=before)
        rows = list(queryset.order_by('-pk').values_list('pk', *columns)[:PAGE_SIZE + 1])
        more = len(rows) > PAGE_SIZE
        rows = rows[:PAGE_SIZE]
        if queryset.model is Template:
            allowed = set(visible_templates(actor, case, candidate_ids=[row[0] for row in rows], budget=ReadBudget())
                          .values_list('pk', flat=True))
            rows = [row for row in rows if row[0] in allowed]
            if more and not rows:
                raise ReadLimit
        elif queryset.model in (BillingPreparation, Invoice, ForecastScenario):
            allowed = scoped_finance_choices(actor, queryset, [row[0] for row in rows])
            cursor = rows[-1][0] if rows else None
            rows = [row for row in rows if row[0] in allowed]
            if more:
                answer['next_before'] = cursor
            more = False
        if more:
            answer['next_before'] = rows[-1][0]
        answer['items'] = [{'id': pk, 'label': label(*values)} for pk, *values in rows]
    return answer


@endpoint(response=obj({'case_revision': REVISION, 'scenario_id': ID, 'reference': TEXT, 'number': REVISION,
    'as_of': {'type': 'string', 'format': 'date'}, 'months': array(TEXT, limit=120), 'source_ids': array(ID, limit=4000),
    'protocol': {'const': factory_forecast_sources.PROTOCOL}}),
    summary='Read the exact current forecast horizon and source inventory without exposing amounts')
def forecast_selection(request, case_id, scenario_id):
    actor = request.user
    line = 'finance-forecast/v1'
    case = get_object_or_404(start_projects(actor, line), pk=case_id)
    factory.access(actor, case, 'factory.start', line)
    scenario = get_object_or_404(ForecastScenario.objects.select_related('actor'), case=case, pk=scenario_id)
    require(scenario.actor, case, 'finance.forecast.capture')
    payload = scenario.payload
    source_ids = sorted({scenario.evidence_id, *workbook_source_ids(scenario),
                         *(item['evidence_id'] for item in payload['openings'] + payload['items'])})
    if len(source_ids) > 4000 or len(payload['months']) > 120:
        raise ReadLimit
    value = {'protocol': factory_forecast_sources.PROTOCOL, 'scenario_id': scenario.pk,
             'as_of': payload['as_of'], 'months': payload['months'], 'source_ids': source_ids}
    # Keep the same provenance check as submission. The exact record may be superseded.
    with limit_queries(300):
        factory_forecast_sources.selection(actor, case, {**value, 'template_id': None, 'audience': 'internal'})
    return {**value, 'case_revision': case.revision, 'reference': scenario.reference, 'number': scenario.number}

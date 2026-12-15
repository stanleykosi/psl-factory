"""Typed intake over exact records owned by each factory line."""
import re
from datetime import date
from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core.workbench import granted
from apps.core.presentation import workspace_name
from apps.workflows.process_directory import entries
from apps.finance.schedules import DETAIL
from apps.workflows import (
    factory, factory_accounting, factory_archive, factory_bu, factory_change, factory_change_request, factory_closure, factory_commercial,
    factory_delivery, factory_emergency, factory_engagement, factory_escalation, factory_forecast,
    factory_forecast_sources, factory_go_live, factory_handover, factory_hypercare, factory_invoice_intake,
    factory_issues, factory_leadership, factory_ledger, factory_minutes, factory_payroll, factory_planning,
    factory_ppe, factory_progress, factory_reporting, factory_rfp, factory_schedules, factory_views,
)

from apps.finance.settlement_models import Invoice
from apps.pmo.models import Meeting, MeetingVersion
from apps.pmo.rfp_models import RFPCase
from apps.pmo.project_reference import project_reference
from apps.workflows import reference_rule

from . import start_refusals
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj
from .work import PAGE, WORK_RESULT, page_number, result


REF = {**TEXT, 'maxLength': 160}
KEY = {**TEXT, 'maxLength': 100, 'pattern': '^[ -~]+$'}
BOUNDED_REF = {**TEXT, 'maxLength': 100, 'pattern': f'^{reference_rule.PATTERN}$', 'description': reference_rule.MESSAGE}
BOUNDED_REFERENCE_LINES = {'finance-schedules/v1', 'finance-ppe/v1', 'pmo-finance/v1'}
MINUTES = 'pmo-minutes/v1'
LEADERSHIP = 'pmo-leadership-report/v1'
# A PMO Lead or Finance Lead report uses every PSL project automatically.
LEAD_OWNED = ('scope', 'selections', 'content_id')
NID = nullable(ID)
IDS = {**array(ID, limit=100), 'uniqueItems': True}


def ids(names):
    return obj(dict.fromkeys(names, NID))


def invoice_start(actor, *, mode, **values):
    if mode == 'usage':
        values['due_date'] = date.fromisoformat(values['due_date'])
        return factory_invoice_intake.start_usage(actor, **values)
    if mode == 'preparation':
        if values['due_date'] is not None:
            values['due_date'] = date.fromisoformat(values['due_date'])
        return factory_invoice_intake.start(actor, **values)
    if mode == 'signing':
        # 13 Dec 2026: the stage the signed SOW bills on signing has no milestone hand-off.
        values['handoff_id'] = None
    return factory.start(actor, **values)


RFP_PAYLOAD = obj({
    'response_evidence': NID, 'public_terms': NID, 'lessons': NID,
    'sources': ids(('requirements', 'plan', 'costing')),
    'matrix': array(obj({'key': {**TEXT, 'maxLength': 100}, 'evidence_id': ID,
                         'response': {**TEXT, 'maxLength': 4000},
                         'disposition': choice('addressed', 'clarification', 'out_of_scope')}), limit=100),
})


def engagement_start(actor, *, case_id, key, reference, expected, **source):
    if 'capture_id' in source:
        return factory_engagement.start(actor, case_id, key, source['capture_id'], reference, expected)
    return factory_engagement.receive(actor, case_id, key, source['route'], source['evidence_id'],
                                      reference, expected, source.get('rfp_disposition'))

STARTS = {
    'pmo-issues/v1': (factory_issues.start, obj({'issue_id': ID})),
    LEADERSHIP: (factory_leadership.start, obj({'inputs': obj(
        factory_leadership.INPUT['properties'], optional=('start_at', 'end_at', *LEAD_OWNED))})),
    'finance-ledger/v1': (factory_ledger.start, obj({'evidence_id': ID, 'predecessor_id': NID})),
    'finance-bu/v1': (factory_bu.start, obj({'inputs': factory_bu.INPUT})),
    'engagement/v1': (engagement_start, {'oneOf': [obj({'capture_id': ID}),
        obj({'route': choice('A', 'B', 'C'), 'evidence_id': ID, 'rfp_disposition': NID}, optional=('rfp_disposition',))]}),
    'pmo-minutes/v1': (factory_minutes.start, obj({'data': factory_minutes.SELECTION})),
    'pmo-escalation/v1': (factory_escalation.start, obj({'request_id': ID, 'template_id': NID})),
    'pmo-weekly-report/v1': (factory_reporting.start, obj({'inputs': factory_reporting.START_INPUT})),
    'finance-schedules/v1': (factory_schedules.start, obj({
        'kind': choice('income', 'inventory'), 'parent_id': NID, 'evidence_id': ID, 'payload': nullable(DETAIL),
    })),
    'finance-ppe/v1': (factory_ppe.start, obj({'register_id': ID, 'prior_id': NID, 'ledger_id': NID})),
    'finance-forecast/v1': (factory_forecast.start, obj({'value': obj({
        'protocol': {'const': factory_forecast_sources.PROTOCOL}, 'scenario_id': ID, 'as_of': TEXT,
        'months': array(TEXT, limit=120), 'source_ids': {**array(ID, limit=4000), 'uniqueItems': True},
        'template_id': NID, 'audience': choice('internal', 'management', 'group'),
    })})),
    'finance-payroll/v1': (factory_payroll.start, obj({'request_id': ID, 'inputs': factory_payroll.INPUT})),
    'pmo-emergency/v1': (factory_emergency.start, obj({'profile_id': ID, 'inputs': factory_emergency.INPUT})),
    # 8 Dec 2026: "Request a change" records the change and starts its work in one step; the server numbers it CR-001, CR-002 ...
    'pmo-change/v1': (factory_change_request.start, {'oneOf': [
        obj({'mode': {'const': 'add'}, 'module_type': choice('design', 'development', 'core'), 'name': {**TEXT, 'maxLength': 120},
             'description': {**TEXT, 'maxLength': 400}, 'reason': {**TEXT, 'maxLength': 2000},
             'requested_by': choice('Client', 'Internal'), 'evidence_id': ID}, optional=('evidence_id',)),
        obj({'mode': {'const': 'change'}, 'module_id': ID, 'name': {**TEXT, 'maxLength': 120}, 'description': {**TEXT, 'maxLength': 400},
             'reason': {**TEXT, 'maxLength': 2000}, 'requested_by': choice('Client', 'Internal'), 'evidence_id': ID},
            optional=('name', 'description', 'evidence_id')),
    ]}),
    'rfp-response/v1': (factory_rfp.start, obj({'payload': RFP_PAYLOAD})),
    'finance-accounts/v1': (factory_accounting.start, obj({'source_id': ID, 'adjustment_ids': IDS})),
    'pmo-finance/v1': (invoice_start, {'oneOf': [
        obj({'mode': {'const': 'signing'}, 'coverage_id': ID}),
        obj({'mode': {'const': 'completion'}, 'coverage_id': ID, 'handoff_id': ID}),
        obj({'mode': {'const': 'preparation'}, 'preparation_id': ID,
             'due_date': nullable({'type': 'string', 'format': 'date'}), 'invoice_id': NID}),
        obj({'mode': {'const': 'usage'}, 'usage_id': ID, 'due_date': {'type': 'string', 'format': 'date'}}),
    ]}),
    'planning/v1': (factory_planning.start, obj({'packet_id': ID})),
    'commercial/v1': (factory_commercial.start, obj({'head_id': ID})),
    'delivery-release/v1': (factory_delivery.start, obj({'dossier_id': ID})),
    'delivery-hypercare/v1': (factory_hypercare.start, obj({'dossier_id': ID})),
    'delivery-archive/v1': (factory_archive.start, obj({'dossier_id': ID, 'inventory': factory_archive.INVENTORY}, optional=('inventory',))),
    'delivery-handover/v1': (factory_handover.start, obj({'dossier_id': ID, 'inputs': ids(factory_handover.FIELDS)}, optional=('inputs',))),
    'delivery-closure/v1': (factory_closure.start, obj({'dossier_id': ID, 'inputs': ids(factory_closure.FIELDS)}, optional=('inputs',))),
    'delivery-go-live/v1': (factory_go_live.start, obj({'dossier_id': ID, 'inputs': ids(factory_go_live.FIELDS)}, optional=('inputs',))),
}
INTAKE_GRANTS = {key: grants for key, _, _, grants in factory_views.INTAKES}
# Every line derives its reference from the project; engagement's schema keeps an optional `reference` that the server ignores.
TYPED_REFERENCES = {'engagement/v1'}
DERIVED_REFERENCES = {'pmo-issues/v1', 'finance-ledger/v1', 'pmo-change/v1'}
OPTIONAL_REFERENCE_LINES = {
    MINUTES, 'engagement/v1', 'planning/v1', LEADERSHIP, 'pmo-emergency/v1', 'pmo-weekly-report/v1',
    'delivery-release/v1', 'delivery-hypercare/v1', 'delivery-go-live/v1',
    'delivery-handover/v1', 'delivery-archive/v1', 'delivery-closure/v1',
}
DELIVERY_PREFIXES = {
    'delivery-release/v1': 'Release',
    'delivery-hypercare/v1': 'Hypercare',
    'delivery-go-live/v1': 'Go-live',
    'delivery-handover/v1': 'Handover',
    'delivery-archive/v1': 'Archive',
    'delivery-closure/v1': 'Closure',
}


def derived_line_reference(case, line, inputs):
    if line == MINUTES:
        return minutes_reference(case, inputs['data'])
    if line == 'planning/v1':
        # 9 Dec 2026 (Line 5): one project has one reference; Planning uses the project's own, as Engagement does.
        return engagement_reference(case)
    if line == LEADERSHIP:
        kind = inputs.get('inputs', {}).get('kind')
        label = 'Tuesday leadership update' if kind == 'internal_tuesday' else 'Monthly leadership report'
        return f'{label} · {timezone.localdate().isoformat()}'
    if line == 'pmo-emergency/v1':
        from apps.pmo.models import EmergencyProfile
        profile = EmergencyProfile.objects.select_related('version__change').filter(
            pk=inputs.get('profile_id'), version__change__case=case
        ).first()
        if profile:
            return f'{profile.version.change.reference} · {profile.version.module}'[:160]
        return f'Emergency fix · {timezone.localdate().isoformat()}'
    if line in DELIVERY_PREFIXES:
        from apps.pmo.models import DeliveryDossier
        dossier = DeliveryDossier.objects.select_related('candidate').filter(
            pk=inputs.get('dossier_id'), case=case
        ).first()
        suffix = dossier.candidate.reference if dossier else case.title
        limit = 100 if line in ('delivery-release/v1', 'delivery-hypercare/v1') else 160
        return f'{DELIVERY_PREFIXES[line]} · {suffix}'[:limit]
    return f'{case.title} · {timezone.localdate().isoformat()}'[:100]

NO_REFERENCE = DERIVED_REFERENCES


def reference_field(line):
    return BOUNDED_REF if line in BOUNDED_REFERENCE_LINES else REF


def derived_reference(case, line, inputs, key=None):
    """One reference per project. Lines that may run many times on one project add the source record's own number."""
    if line == MINUTES:
        return minutes_reference(case, inputs['data'])
    base = project_reference(case, 70)
    if line == 'finance-schedules/v1':
        return f"{base}-{inputs['kind']}-{inputs['evidence_id']}"
    if line == 'pmo-finance/v1':
        if inputs['mode'] == 'usage':
            return f"{base}-INV-U{inputs['usage_id']}"
        if inputs.get('invoice_id') is not None:
            existing = Invoice.objects.filter(case=case, pk=inputs['invoice_id']).values_list('reference', flat=True).first()
            if existing:
                return existing
        source = (f"P{inputs['preparation_id']}" if inputs['mode'] == 'preparation' else f"S{inputs['coverage_id']}"
                  if inputs['mode'] == 'signing' else f"H{inputs['handoff_id']}")
        return f'{base}-INV-{source}'
    if line == 'pmo-weekly-report/v1' and inputs['inputs'].get('start_at'):
        return f"{base}-{re.sub(r'[^0-9-]', '', str(inputs['inputs']['start_at'])[:10])}".rstrip('-')
    return project_reference(case)


START_INPUT = {'oneOf': [
    obj({'line': {'type': 'string', 'const': line}, 'case_id': UUID, 'case_revision': REVISION,
         'idempotency_key': KEY, 'background': BOOLEAN, 'intake': schema,
         **({'reference': reference_field(line)} if line in OPTIONAL_REFERENCE_LINES else {})},
        optional=('background', *(('reference',) if line in OPTIONAL_REFERENCE_LINES else ()))) for line, (_, schema) in STARTS.items()
]}
INPUTS_BY_LINE = {schema['properties']['line']['const']: schema for schema in START_INPUT['oneOf']}
LINE = obj({'key': choice(*STARTS, factory_views.rfp_fresh_intake.LINE), 'title': TEXT, 'description': TEXT,
            'can_submit_via_api': BOOLEAN, 'django_url': TEXT, 'project_options_url': nullable(TEXT), 'submit_url': TEXT,
            'request_schema': {'type': 'object'},
            'content_type': choice('application/json', 'multipart/form-data')})
# Recording an issue and chasing it are one action (design engineer decision, 8 Dec 2026).
LINE_WORDS = {'pmo-issues/v1': {'title': 'Log an issue', 'description': 'Record an issue in the project register and start its follow-up'}}
TRIGGER_GUIDE = obj({'action': TEXT, 'screen': TEXT, 'source_url': TEXT, 'tracking_url': TEXT})
LINE_PROJECT = obj({'case_id': UUID, 'title': TEXT, 'case_revision': REVISION, 'sample': BOOLEAN, 'django_url': TEXT,
                    'source_options_url': TEXT, 'workflow_intake_url': nullable(TEXT)})
START_RESULT = obj({**WORK_RESULT['properties'], 'background': choice('queued', 'existing', 'held', 'not_requested')})
WORKFLOW_INTAKE = {'pmo-emergency/v1': 'emergency-intake', 'pmo-weekly-report/v1': 'weekly-report-intake',
                   'pmo-leadership-report/v1': 'leadership-report-intake', 'pmo-escalation/v1': 'escalation-register',
                   'engagement/v1': 'engagement-intake', 'finance-payroll/v1': 'payroll/requests',
                   'finance-accounts/v1': 'accounting-intake', 'finance-ppe/v1': 'asset-registers',
                   'pmo-change/v1': 'ordinary-changes', 'pmo-issues/v1': 'issues',
                   'finance-bu/v1': 'business-unit-intake', 'finance-ledger/v1': 'incumbent-resolutions'}


def start_projects(actor, line):
    from apps.identity.factory_access import refuse_removed_line, require_line

    refuse_removed_line(line)
    # D-217: a line outside the person's base roles is refused before any project is offered or started.
    require_line(actor, line)
    projects = granted(actor, INTAKE_GRANTS[line]).filter(kind='project')
    if line == factory_leadership.DEFINITION:
        from apps.identity.factory_access import department_cases
        projects |= department_cases(actor, 'finance-lead', heads_only=True).distinct()
    return projects


def is_report_lead(actor):
    from apps.identity.factory_access import department_cases

    return any(department_cases(actor, role, heads_only=True).exists() for role in ('pmo-lead', 'finance-lead'))


def served_schema(line, lead, record):
    if line != LEADERSHIP or not lead:
        return INPUTS_BY_LINE.get(line) or record.operation['request']
    schema = INPUTS_BY_LINE[line]
    # For a lead the start takes no scope, no selections and no content record.
    intake = schema['properties']['intake']
    inputs = intake['properties']['inputs']
    inputs = {**inputs, 'properties': {key: value for key, value in inputs['properties'].items() if key not in LEAD_OWNED},
              'required': [key for key in inputs['required'] if key not in LEAD_OWNED]}
    return {**schema, 'properties': {**schema['properties'], 'intake': {**intake, 'properties': {'inputs': inputs}}}}


@endpoint(response=obj({'items': array(obj({'process': TEXT, 'title': TEXT, 'department': choice('PMO', 'Finance'),
    'line': nullable(TEXT), 'project_handoff': BOOLEAN, 'intake_available': BOOLEAN, 'intake_url': nullable(TEXT),
    'guide': nullable(TRIGGER_GUIDE)}))}),
    summary='Browse release processes and see which intakes are available in your workspaces')
def processes(request):
    available = {item['definition'] for item in factory_views.intake_options(request.user)}
    return {'items': entries(available)}


def report_choices(actor):
    from apps.finance.revenue import finance_cases
    if not finance_cases(actor).exists():
        return []
    return [
        dict(kind='accounts',title='Generate management accounts',description='Check sales, expenses and profit in the company workbook.'),
        dict(kind='units',title='Generate business-unit financials',description='Compare revenue and costs across business units.'),
        dict(kind='receivables',title='Generate receivables report',description='Check customer balances against the ledger.'),
        dict(kind='forecast',title='Generate cash forecast',description='Review monthly collections, payments and closing cash.'),
    ]


def menu_lines(options, reports):
    """Keep native supporting tools available to existing work, off the Finance launcher."""
    return [option for option in options if not reports or not option['definition'].startswith('finance-')]


REPORT_CHOICE = obj(dict(kind=choice('accounts','units','receivables','forecast'),title=TEXT,description=TEXT))


@endpoint(response=obj({'items': array(LINE), 'as_of': DATETIME,'report_lines':array(REPORT_CHOICE)},
                       optional=('report_lines',)), summary='List available factory intake choices')
def lines(request):
    from .received_bids import record

    lead = is_report_lead(request.user)
    reports = report_choices(request.user)
    # 17 Dec 2026 (FL1 board 5): HR's Payroll costs tile says Finance is waiting, once Finance has reminded HR and nothing is published
    from apps.finance.month_hub import payroll_hint
    waiting = payroll_hint(request.user) if request.user.is_authenticated else None

    return {'items': [
        {'key': item['definition'], **LINE_WORDS.get(item['definition'], {'title': item['title'], 'description': waiting if waiting and item['definition'] == 'finance-payroll/v1' else item['description']}),
         'can_submit_via_api': item['definition'] in STARTS or item['definition'] == factory_views.rfp_fresh_intake.LINE,
         'django_url': '/my-work',
         'project_options_url': '/api/v1/lines/projects?line=' + item['definition'] if item['definition'] in STARTS else None,
         'submit_url': '/api/v1/work' if item['definition'] in STARTS else '/api/v1/received-bids',
         'request_schema': served_schema(item['definition'], lead, record),
         'content_type': 'application/json' if item['definition'] in STARTS else 'multipart/form-data'}
        for item in menu_lines(factory_views.intake_options(request.user),reports)
    ], 'report_lines': reports, 'as_of': timezone.now()}


@endpoint(response=obj({'items': array(LINE_PROJECT, limit=25), 'page': PAGE, 'next_page': nullable(PAGE)}),
          query={'line': choice(*STARTS), 'q': {'type': 'string', 'maxLength': 120}, 'page': PAGE},
          required_query=('line',), summary='List projects and current revisions for a specific Start work type')
def projects(request):
    line = request.GET.get('line')
    search = request.GET.get('q', '')
    if line not in STARTS or len(search) > 120:
        raise Problem(422, 'invalid_filter', 'Choose a Start work type and a shorter project search.')
    cases = start_projects(request.user, line).order_by('title', 'pk')
    if search.strip():
        cases = cases.filter(Q(title__icontains=search.strip()) | Q(rfpcase__reference__icontains=search.strip()))
    page = Paginator(cases, 25).get_page(page_number(request))
    resource = WORKFLOW_INTAKE.get(line)
    # two projects can share a name: the bid's reference tells them apart ("Ogun Fresh Farms · order and delivery app · OFF-RFP-2026-11-B")
    bids = dict(RFPCase.objects.filter(case__in=list(page)).values_list('case_id', 'reference'))
    return {'items': [{
        'case_id': case.pk, 'title': ' · '.join(filter(None, [workspace_name(case), bids.get(case.pk)])), 'case_revision': case.revision, 'sample': case.synthetic,
        'django_url': f'/projects/{case.pk}',
        'source_options_url': f'/api/v1/projects/{case.pk}/intake-sources?line={line}',
        'workflow_intake_url': f'/api/v1/projects/{case.pk}/{resource}' if resource else None,
    } for case in page], 'page': page.number,
        'next_page': page.next_page_number() if page.has_next() and page.number < PAGE['maximum'] else None}


def progress_result(actor, work, enable):
    background = 'not_requested'
    if enable:
        existed = getattr(work, 'background_progress', None) is not None
        try:
            factory_progress.set_progress(actor, work.pk, work.revision, True, initial=True)
            background = 'existing' if existed else 'queued'
        except (PermissionDenied, ValidationError):
            background = 'held'
    return {**result(work), 'background': background}


@endpoint(method='POST', request=START_INPUT, response=START_RESULT,
          summary='Start the selected factory line using the current exact native sources')
def start(request, *, body):
    case = get_object_or_404(start_projects(request.user, body['line']), pk=body['case_id'])
    starter, _ = STARTS[body['line']]
    inputs = dict(body['intake'])
    if body['line'] == LEADERSHIP:
        inputs['inputs'] = lead_inputs(inputs['inputs'])
    elif body['line'] == 'delivery-archive/v1':
        from apps.core.evidence_access import public_evidence
        from apps.pmo.models import DeliverySource
        public = public_evidence(case.evidence.all())
        supplied = dict(inputs.get('inventory') or {})
        final_tech = None
        if inputs.get('dossier_id'):
            final_tech = DeliverySource.objects.filter(
                dossier_id=inputs['dossier_id'], dossier__case=case,
                kind='technical_finalization', evidence_id__in=public.values('pk'),
            ).order_by('-pk').values_list('evidence_id', flat=True).first()
        inputs['inventory'] = {
            kind: (
                supplied.get(kind)
                or (final_tech if kind == 'technical_document' and final_tech else None)
                or public.filter(kind=kind).order_by('-pk').values_list('pk', flat=True).first()
            )
            for kind in factory_archive.required_kinds(case)
        }
    elif body['line'] == 'delivery-handover/v1':
        supplied = dict(inputs.get('inputs') or {})
        inputs['inputs'] = {field: supplied.get(field) for field in factory_handover.FIELDS}
    elif body['line'] == 'delivery-go-live/v1':
        from apps.core.evidence_access import public_evidence
        from apps.documents.models import Template
        public = public_evidence(case.evidence.all())
        tpl = Template.objects.filter(
            case=case, definition__document_type='project_artifact',
            definition__audience_fields__has_key='client',
        ).order_by('-pk').first()
        supplied = dict(inputs.get('inputs') or {})
        inputs['inputs'] = {
            'template_id': supplied.get('template_id') or (tpl.pk if tpl else None),
            'checklist': supplied.get('checklist') or public.filter(kind='deployment_checklist').order_by('-pk').values_list('pk', flat=True).first(),
            'incident_reporting': supplied.get('incident_reporting') or public.filter(kind='incident_reporting').order_by('-pk').values_list('pk', flat=True).first(),
            'rollback': supplied.get('rollback') or public.filter(kind='rollback_plan').order_by('-pk').values_list('pk', flat=True).first(),
        }
    elif body['line'] == 'delivery-closure/v1':
        from apps.core.evidence_access import public_evidence
        from apps.documents.models import Template
        public = public_evidence(case.evidence.all())
        tpl = Template.objects.filter(
            case=case, definition__document_type='project_artifact',
            definition__audience_fields__has_key='internal',
        ).order_by('-pk').first()
        retro = MeetingVersion.objects.filter(meeting__case=case, kind='retrospective', evidence__in=public).order_by('-pk').values_list('pk', flat=True).first()
        supplied = dict(inputs.get('inputs') or {})
        inputs['inputs'] = {
            'template_id': supplied.get('template_id') or (tpl.pk if tpl else None),
            'retrospective_id': supplied.get('retrospective_id') or retro,
            'report_evidence_id': supplied.get('report_evidence_id') or public.filter(kind='closure_report').order_by('-pk').values_list('pk', flat=True).first(),
        }
    if body['line'] == 'engagement/v1':
        # The reference is the project's own (its bid's reference); anything sent is ignored.
        inputs['reference'] = engagement_reference(case)
    elif body['line'] == 'pmo-weekly-report/v1':
        # 9 Dec 2026: the project's template, the last whole week and the work's name are known; nothing is typed.
        inputs['reference'] = body.get('reference')
    elif body['line'] in OPTIONAL_REFERENCE_LINES:
        inputs['reference'] = body.get('reference') or derived_line_reference(case, body['line'], inputs)
    elif body['line'] not in NO_REFERENCE:
        inputs['reference'] = derived_reference(case, body['line'], inputs, body['idempotency_key'])

    def run():
        with transaction.atomic():
            expected = body['case_revision']
            if body['line'] == 'pmo-weekly-report/v1':
                # Loading the organisation's template onto a project moves its revision; the start still answers the page's own.
                current = case.revision == expected
                from apps.policy import return_rule
                return_rule.ensure(case)   # the PMO Lead may return the report for rework (company-wide rule)
                fresh = factory_reporting.derive_start(case, inputs['inputs'])
                from apps.pmo import change_documents
                change_documents.ensure_report_delivery(case, request.user, fresh['template_id'])   # PM inbox stand-in
                inputs['inputs'] = fresh
                inputs['reference'] = body.get('reference') or 'Weekly report, ' + factory_reporting.week_label(
                    fresh['start_at'], fresh['end_at'])
                case.refresh_from_db(fields=['revision'])
                expected = case.revision if current else expected
            elif body['line'] == MINUTES and inputs['data']['publish']:
                current = case.revision == expected
                from apps.pmo import change_documents
                change_documents.ensure_report_delivery(case, request.user, inputs['data']['template_id'])   # PM inbox stand-in
                expected = case.revision if current else expected
            work = None
            if body['line'] in ('delivery-archive/v1', 'delivery-closure/v1') and inputs.get('dossier_id'):
                from apps.workflows.models import FactoryWork
                existing = FactoryWork.objects.filter(
                    case=case, definition=body['line'], request__dossier=inputs['dossier_id'],
                ).order_by('-pk').first()
                if existing and existing.status not in ('verified', 'followup_needed'):
                    if body['line'] == 'delivery-archive/v1':
                        if existing.status == 'cancelled' and existing.cancel_requested:
                            existing = factory_archive.restart(
                                request.user, existing.pk, existing.revision, expected,
                                'Restarted archive work from Start work',
                            )
                            case.refresh_from_db(fields=['revision'])
                            expected = case.revision
                        _, cur_data, _ = factory_archive.source(existing, request.user, current=False)
                        if cur_data['inventory'] != inputs['inventory']:
                            existing = factory_archive.correct(
                                request.user, existing.pk, existing.revision, expected,
                                inputs['inventory'], 'Updated archive inventory from Start work',
                            )
                        factory_progress.wake_waiting(existing.pk)
                        work = existing
                    else:
                        if existing.status == 'cancelled' and existing.cancel_requested:
                            existing = factory_closure.restart(
                                request.user, existing.pk, existing.revision, expected,
                                'Restarted closure work from Start work',
                            )
                            case.refresh_from_db(fields=['revision'])
                            expected = case.revision
                        _, cur_data, _ = factory_closure.source(existing, request.user, current=False)
                        if cur_data['inputs'] != inputs['inputs']:
                            existing = factory_closure.correct(
                                request.user, existing.pk, existing.revision, expected,
                                inputs['inputs'], 'Updated closure inputs from Start work',
                            )
                        factory_progress.wake_waiting(existing.pk)
                        work = existing
            if work is None:
                work = starter(request.user, case_id=case.pk, key=body['idempotency_key'], expected=expected, **inputs)
            return progress_result(request.user, work, body.get('background', True))

    return start_refusals.run(request.user, body['line'], case.pk, body['idempotency_key'], run)


def engagement_reference(case):
    from apps.pmo import engagement
    return engagement.derived_reference(case)


def lead_inputs(inputs):
    # The native report path reads these keys, so a start without them gets the empty values.
    empty = {domain: [] for domain in factory_leadership.DOMAINS}
    return {'content_id': None, 'selections': empty, **inputs}


def minutes_reference(case, data):
    """The work reference of a minutes start is the chosen meeting's own reference."""
    if data.get('meeting_version_id') is None:
        from apps.pmo import minutes_template
        return minutes_template.next_reference(case)   # a new meeting: MTG-001, MTG-002 ...
    version = MeetingVersion.objects.filter(pk=data.get('meeting_version_id'), meeting__case=case).select_related('meeting').first()
    if version is None:
        message = 'Choose the earlier minutes you are updating, or leave it empty for a new meeting.'
        raise Problem(422, 'reference_invalid', message, fields=[{'name': 'meeting_version_id', 'message': message}])
    return version.meeting.reference


MINUTES_UPLOAD_FIELDS = obj({
    'case_revision': REVISION, 'idempotency_key': KEY, 'template_id': ID, 'meeting_version_id': ID,
    'audience': choice('internal', 'client'), 'background': choice('true', 'false'),
    'notes_file': {'type': 'string', 'format': 'binary'},
}, optional=('meeting_version_id', 'background', 'template_id'))


class MinutesUploadForm(forms.Form):
    case_revision = forms.IntegerField(min_value=1, max_value=REVISION['maximum'])
    idempotency_key = forms.RegexField(r'\A[A-Za-z0-9_.:-]{1,100}\Z', strip=False)
    template_id = forms.IntegerField(min_value=1, max_value=ID['maximum'], required=False)
    meeting_version_id = forms.IntegerField(min_value=1, max_value=ID['maximum'], required=False)
    audience = forms.ChoiceField(choices=(('internal', 'Internal'), ('client', 'Client')))
    background = forms.ChoiceField(choices=(('true', 'true'), ('false', 'false')), required=False)
    notes_file = forms.FileField()


@endpoint(method='POST', request=MINUTES_UPLOAD_FIELDS, response=START_RESULT, multipart=True,
          summary='Start formal minutes from an exact private notes file and the selected project template')
@transaction.atomic
def upload_minutes(request, case_id):
    actor = request.user
    case = get_object_or_404(start_projects(actor, factory_minutes.DEFINITION), pk=case_id)
    form = MinutesUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        raise Problem(422, 'invalid_input', 'Check the meeting notes and intake fields.',
                      fields=[{'name': name, 'message': messages[0]} for name, messages in form.errors.items()])
    values = form.cleaned_data
    from apps.identity import pm_projects
    from apps.pmo import minutes_template
    pm_projects.store_missing_grants(case, actor)
    seen = case.revision
    if values['audience'] == 'client':
        from apps.policy import return_rule
        return_rule.ensure(case)   # the PMO Lead may return client minutes for rework (company-wide rule)
    try:
        template = minutes_template.current(case) if not values['template_id'] else None
        template_id = values['template_id'] or (template or minutes_template.ensure(case)).pk
    except ValidationError as exc:
        raise Problem(422, 'setup_required', ' '.join(exc.messages))
    if values['audience'] == 'client':
        from apps.pmo import change_documents
        change_documents.ensure_report_delivery(case, actor, template_id)   # PM inbox stand-in
    case.refresh_from_db(fields=['revision'])
    if case.revision != seen:   # our own set-up (template copied) moved the project on; the PM's form is still current
        values['case_revision'] = case.revision
    data = {'protocol': factory_minutes.PROTOCOL, 'evidence_id': None, 'meeting_version_id': values['meeting_version_id'],
            'template_id': template_id, 'audience': values['audience'], 'publish': values['audience'] == 'client'}
    reference = minutes_reference(case, data)
    work = start_refusals.run(actor, factory_minutes.DEFINITION, case.pk, values['idempotency_key'], lambda: (
        factory_minutes.start_uploaded(actor, case.pk, values['idempotency_key'], reference, data,
                                       values['case_revision'], values['notes_file'])))
    return progress_result(actor, work, values['background'] != 'false')

"""What lets a signed-in demo person start and carry on every line (psl-demo tenant only).

Run after the line projects exist (`seed_demo_lines` calls `complete`). Three things, all repeatable:

* every project a line can be started on holds that line's execution rules, the same values the line's own project holds;
* the project managers' main projects hold a weekly report template and a client narrative.

Nothing here is PSL policy: the execution values are the repo's synthetic fixtures and the narrative is demo text.
"""
import json
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.models import Case, Evidence
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import PolicyHold, active_component, reference_values, transition
from apps.workflows import factory_views
from apps.workflows.factory_definitions import DEFINITIONS

TENANT = 'psl-demo'
SETUP = 'psl-demo-setup'
# Business-unit totals and payroll stay closed to everyone but their named readers; no one new gains them here.
RESTRICTED = {'finance-bu/v1', 'finance-payroll/v1'}
RESTRICTED_ACTIONS = {'bu.read', 'bu.private.read', 'bu.report.read', 'payroll.read', 'payroll.private.read',
                      'hrfinance.read', 'hrfinance.snapshot.read'}


def admin():
    return get_user_model().objects.get(username=SETUP)


def demo_projects():
    return Case.objects.filter(tenant=TENANT, synthetic=True, kind='project').order_by('title')


# -- weekly client report sources on the project managers' main projects -----------------------------------------------

# (project title, the project manager's sign-in key). Lagoon already has its template, narrative and profile from the seed.
WEEKLY = (('Kora Logistics · fleet tracker', 'tunde.bello'), ('Delta Foods · ordering app', 'chinedu.okeke'))
REPORT_FIELDS = ['executive_summary', 'scope', 'status', 'risks', 'timeline', 'dependencies', 'next_steps']
REPORT_ACTIONS = ['case.read', 'report.read', 'factory.execute', 'report.draft', 'document.draft',
                  'document.request_review', 'evidence.add', 'meeting.read', 'issue.read', 'change.read',
                  'delivery.read', 'rfp.read']


def weekly_sources(log):
    """A report template, a reviewed-by-the-PM narrative and the reporting rules, as Lagoon holds them."""
    from apps.documents.controlled import register_template
    from apps.pmo.meetings import record_meeting
    from apps.policy.services import register_reference
    from .seed_psl_demo import Command
    users, setup = get_user_model().objects, admin()
    seed = Command()
    seed.admin = setup
    for title, name in WEEKLY:
        case = Case.objects.filter(tenant=TENANT, synthetic=True, title=title).first()
        pm = users.get(username=name + '@psl-demo.test')
        if case is None or Evidence.objects.filter(case=case, kind='agent_private_report_content').exists():
            continue
        owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
        slug = name.split('.')[0]

        def revision():
            case.refresh_from_db()
            return case.revision

        definition = {'document_type': 'status_report', 'required_fields': REPORT_FIELDS,
                      'audience_fields': {'client': REPORT_FIELDS}}
        template = register_template(setup, case.pk, 'Weekly client report', definition, owner.pk, revision())
        # The storage rule lists every template the project may keep; the report template joins the two already there.
        stored = reference_values(active_component('D11.template_storage_retention_rules', case))[0]
        seed.artifact(case, owner, 'D11.template_storage_retention_rules', 'schema:psl/document-storage/v1', {
            **{key: value for key, value in stored.items() if key != 'template_ids'},
            'template_ids': [*stored['template_ids'], template.pk]})
        preparer, _ = users.get_or_create(username=f'psl-demo-report-preparer-{slug}', defaults={
            'first_name': 'Report preparer (automated)'})
        if preparer.has_usable_password():
            preparer.set_unusable_password()
            preparer.save()
        for action in REPORT_ACTIONS:
            Grant.objects.get_or_create(case=case, user=preparer, action=action, defaults={'active': True})
        profile = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-reporting.json').read_text())
        profile.pop('classification')
        profile.update(preparer_id=preparer.pk, executor_id=pm.pk)
        config = draft_operator_policy(setup, case.pk, 'OPS.factory_reporting_execution', profile, owner.pk,
                                       timezone.now() - timedelta(minutes=1))
        transition(setup, config.pk, 'validated')
        transition(setup, config.pk, 'active')
        now = timezone.now()
        notes = add_evidence(pm, case.pk, 'meeting_notes',
                             'Weekly delivery review with the client: progress and next steps were discussed.',
                             'synthetic:weekly-report-meeting')
        record_meeting(pm, case.pk, 'PSL-DEMO-WEEKLY-001', 'status', now - timedelta(hours=1),
                       'Weekly delivery review', 'The team reviewed progress and next steps with the client.',
                       [pm.pk], [{'text': 'Progress was reviewed.', 'evidence_id': notes.pk}], notes.pk, revision())
        sections = {
            'status': 'Work is under way and on the agreed plan.',
            'risks': 'No client-facing risk has been confirmed this week.',
            'timeline': 'Milestone dates are unchanged by this review.',
            'next_steps': 'The project manager confirms the next review with the client.',
        }
        add_evidence(pm, case.pk, 'agent_private_report_content', json.dumps({
            'protocol': 'pmo-weekly-client-content/v1',
            'sections': {topic: {'text': text, 'evidence_ids': [notes.pk]} for topic, text in sections.items()}}),
            'synthetic:human-authored-client-report')
        log(f'weekly report sources: {title}')


# -- execution rules on every project a line can be started on -----------------------------------------------------------

OWNERS = ('tunde.bello', 'chinedu.okeke')
PRINCIPAL_FIELDS = ('information_resolver_id', 'executor_id', 'preparer_id')
# What a named worker needs on the project for the rules to accept them (the same checks the line's own seed meets).
PRINCIPAL_ACTIONS = ('case.read', 'factory.read', 'factory.execute', 'factory.information', 'issue.read',
                     'issue.escalate', 'document.draft', 'document.publish', 'document.request_review',
                     'delivery.read', 'delivery.manage', 'change.read', 'change.manage', 'planning.read', 'rfp.read', 'rfp.submit')


def active_value(component, case):
    try:
        return reference_values(active_component(component, case))[0]
    except (PolicyHold, PermissionDenied, ValidationError):
        return None


def worker_for(case):
    """The project's own project manager when they hold the project, otherwise the CEO."""
    users = get_user_model().objects
    for name in OWNERS:
        user = users.get(username=name + '@psl-demo.test')
        if Grant.objects.filter(case=case, user=user, action='factory.start', active=True).exists():
            return user
    return users.get(username='folake.bello@psl-demo.test')


def template_value(definition):
    """The values the line's own project holds: the first active configuration of its execution component."""
    from apps.policy.models import Configuration
    component = DEFINITIONS[definition]['component']
    for config in Configuration.objects.filter(component=component).order_by('pk'):
        value = active_value(component, config.case)
        if value is not None and value.get('definition') == definition and value.get('provider') == 'synthetic_factory_v1':
            return value
    return None


def has_sources(definition, case):
    """True when any demo person who could start the line sees a source for it on this project."""
    from apps.core.factory_api.intake_sources import source_choices
    users = get_user_model().objects
    for name in ('folake.bello', 'kemi.adebayo', 'ada.okafor', 'tunde.bello', 'chinedu.okeke'):
        try:
            choices = source_choices(users.get(username=name + '@psl-demo.test'), case, definition, None)
        except (PermissionDenied, ValidationError):
            continue
        if any(rows.exists() for rows, *_ in choices.values()):
            return True
    return False


def copy_hypercare_criteria(setup, case, owner):
    """The stability period, confirmations and metrics Surulere's hypercare runs on, copied as they are."""
    from apps.policy.models import Configuration, RegisteredReference
    from apps.policy.services import resolve
    from .seed_psl_demo import Command
    component = 'D11.hypercare_criteria_ref'
    if resolve(component, case).status == 'ACTIVE':
        return
    source = Configuration.objects.filter(component=component).exclude(case=case).order_by('pk').first()
    if source is None:
        return
    value = source.envelope['value']
    name = value['artifact_ref'] if isinstance(value, dict) else value if isinstance(value, str) else value[0]
    ref = RegisteredReference.objects.filter(case=source.case, ref=name).order_by('-version').first()
    seed = Command()
    seed.admin = setup
    from apps.policy.services import register_reference
    copy = register_reference(setup, case.pk, 'psl-demo:hypercare-criteria', ref.schema_ref, ref.content, owner.pk)
    seed.activate(case, owner, component, copy.ref)


def activate_rules(setup, case, definition, template, log):
    """True when the rules were activated, False when the project would not take them, None when it needs none."""
    value, worker = dict(template), worker_for(case)
    if value.get('template_id') is not None:
        # A line whose rules name a document template needs the project's own copy of it; none, no rules.
        from apps.documents.models import Template
        own = Template.objects.filter(pk=value['template_id']).first()
        mine = Template.objects.filter(case=case, name=own.name).order_by('-pk').first() if own else None
        if mine is None:
            return None
        value['template_id'] = mine.pk
    if value.get('route_key') is not None and active_value('D11.adapter_configuration_refs', case) is None:
        return None
    for field in PRINCIPAL_FIELDS:
        if template.get(field) is not None:
            value[field] = worker.pk
    if any(template.get(field) is not None for field in PRINCIPAL_FIELDS):
        for action in PRINCIPAL_ACTIONS:
            Grant.objects.get_or_create(case=case, user=worker, action=action, defaults={'active': True})
    owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
    if owner is None:
        owner = add_evidence(setup, case.pk, 'policy_decision',
                             'Synthetic execution limits for the demo (not PSL policy).', 'synthetic:psl-demo')
    if not Grant.objects.filter(case=case, user=setup, action='policy.configure', active=True).exists():
        from apps.identity.actions import ACTIONS
        for action in ACTIONS:
            Grant.objects.get_or_create(case=case, user=setup, action=action, defaults={'active': True})
    try:
        config = draft_operator_policy(setup, case.pk, DEFINITIONS[definition]['component'], value, owner.pk,
                                       timezone.now() - timedelta(minutes=1))
        transition(setup, config.pk, 'validated')
        transition(setup, config.pk, 'active')
        if definition == 'delivery-hypercare/v1':
            copy_hypercare_criteria(setup, case, owner)
        return True
    except (PermissionDenied, ValidationError) as exc:
        log(f'execution rules: {definition} on {case.title}: {type(exc).__name__}: {str(exc)[:200]}')
        return False


def execution_rules(log, only=None):
    """Activate each line's execution rules, with the line's own values, on every project that holds its sources."""
    setup, folake = admin(), get_user_model().objects.get(username='folake.bello@psl-demo.test')
    made = skipped = 0
    for definition, meta in DEFINITIONS.items():
        if definition in RESTRICTED or definition == 'process-handoff/v1' or (only and definition not in only):
            continue
        template = template_value(definition)
        if template is None:
            log(f'execution rules: {definition} has no own-project rules to copy')
            continue
        for case in demo_projects():
            if active_value(meta['component'], case) is not None or not has_sources(definition, case):
                continue
            outcome = activate_rules(setup, case, definition, template, log)
            made += outcome is True
            skipped += outcome is False
    for case in demo_projects():
        if active_value(DEFINITIONS['delivery-hypercare/v1']['component'], case) is not None:
            owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
            if owner is not None:
                copy_hypercare_criteria(setup, case, owner)
    log(f'execution rules: {made} activated, {skipped} held back')


def sabi_bid_setup(log):
    """Sabi Market holds a received bid only; give it the templates, client route and rules the other bids run on."""
    from .seed_psl_demo import PROJECTS, Command
    case = Case.objects.filter(tenant=TENANT, synthetic=True, title=PROJECTS['sabi']['title']).first()
    if case is None or active_value('D11.adapter_configuration_refs', case) is not None:
        return
    seed = Command()
    seed.admin, seed.cases, seed.projects = admin(), {'sabi': case}, PROJECTS
    seed.e = {'sabi': {'policy_decision': Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()}}
    seed.templates, seed.recipients, seed.report_definition = {}, {}, {}
    seed.documents_setup('sabi')
    if active_value(DEFINITIONS['rfp-response/v1']['component'], case) is None:
        activate_rules(seed.admin, case, 'rfp-response/v1', template_value('rfp-response/v1'), log)
    log('bid setup: Sabi Market templates, client route and recipient')


def escalation_decision(log):
    """A Client escalation on Lagoon with its work started, so the PMO Lead (Kemi) records the client decision.

    She is named for the PMO Lead role on Lagoon already; the work is assigned to her escalation decision as the
    report review is. Tunde, the project manager, stays the one who raised and started it.
    """
    from apps.pmo.escalations import request_escalation
    from apps.pmo.models import EscalationProfile, EscalationRequest
    from apps.workflows import factory_escalation
    from apps.workflows.models import FactoryWork
    from ._psl_demo_lines import name_pmo_lead, person, PEOPLE
    case = Case.objects.filter(tenant=TENANT, synthetic=True, title='Lagoon Health · patient app').first()
    from django.core.exceptions import ValidationError as Stale
    from apps.pmo.escalations import current_profile
    # The newest profile that is still current for its issue: on a demo already in use an issue may have moved on.
    def newest_current():
        for candidate in (EscalationProfile.objects.filter(state__issue__case=case).order_by('-pk') if case else []):
            try:
                return current_profile(case, candidate.pk)
            except Stale:
                continue
        return None

    profile = newest_current()
    if profile is None and case is not None:
        # The issue moved on since its profile was captured: the escalation seed captures one for the current state.
        from io import StringIO
        from django.core.management import call_command
        from django.core.management.base import CommandError
        try:
            call_command('seed_demo_escalations', stdout=StringIO())
        except CommandError as exc:
            log(f'escalation decision: {exc}')
        profile = newest_current()
    if profile is None:
        log('escalation decision: no current escalation profile on Lagoon; skipped')
    if profile is None or FactoryWork.objects.filter(case=case, definition=factory_escalation.DEFINITION).exists():
        return
    who = {key: person(key) for key in PEOPLE}
    pm, setup = who['tunde'], admin()

    def revision():
        case.refresh_from_db()
        return case.revision

    source = add_evidence(setup, case.pk, 'issue_impact',
                          'Placeholder client escalation (D-216): synthetic demo record, no real communication.',
                          'synthetic:psl-demo')
    row = request_escalation(pm, case.pk, profile.pk, 'escalate', 'Client', source.pk,
                             'Placeholder request to the client so the PMO Lead has a decision to record (D-216)',
                             revision())
    from apps.documents.models import Template
    template = Template.objects.filter(case=case, definition__document_type__in=('project_artifact', 'status_report')
                                       ).order_by('pk').first()
    if active_value(DEFINITIONS[factory_escalation.DEFINITION]['component'], case) is None:
        activate_rules(setup, case, factory_escalation.DEFINITION, template_value(factory_escalation.DEFINITION), log)
    work = factory_escalation.start(pm, case.pk, 'PSL-DEMO-ESCALATION-LAGOON', row.pk, template.pk,
                                    'Client escalation: Lagoon Health, ISS-0233', revision())
    name_pmo_lead(case, who, work)
    log(f'escalation decision: Lagoon work {work.pk} waits for the PMO Lead')


def received_bid_authority(log):
    """The PMO Lead logs a received bid, so she holds the same create-cases authority as the set-up account, narrowed
    to the bid line's own grants (no access management). It comes last: an account that holds technical authority
    cannot be placed into a staff role, and the demo places her in each escalation workspace first."""
    from apps.identity import intake
    from apps.pmo import rfp_fresh_intake
    kemi = get_user_model().objects.get(username='kemi.adebayo@psl-demo.test')
    if rfp_fresh_intake.available(kemi).exists():
        return
    root = get_user_model().objects.get(username='psl-demo-root')
    was_active = root.is_active
    root.is_active = True
    root.save()
    intake.provision(root, kemi, TENANT, {
        'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': False, 'kinds': ['project'],
        'allowed_actions': sorted(rfp_fresh_intake.GRANTS), 'initial_actions': sorted(rfp_fresh_intake.GRANTS),
        'classification': 'synthetic',
    }, timezone.now() + timedelta(days=180), True, 'Synthetic PSL demo: the PMO Lead logs received bids.')
    root.is_active = was_active
    root.save()
    log('received bid: the PMO Lead may log a bid')


# 1 Dec 2026: the agent steps a PM's own PMO and delivery lines run. A demo seeded before they joined PM_ACTIONS gets them
# here on the PM's own journey projects, through the same delegated access change the seed uses.
PM_AGENT_STEPS = ('agent.meetings', 'agent.delivery', 'agent.issues')


def pm_agent_steps(log):
    from apps.identity import intake
    from apps.identity.models import Grant
    from ._psl_demo_lines import person
    from .seed_psl_demo import PROJECTS
    setup, added = admin(), 0
    for project in PROJECTS.values():
        case = Case.objects.filter(tenant=TENANT, synthetic=True, title=project['title']).first()
        if case is None or not project['pm']:
            continue
        pm = person(project['pm'])
        for action in PM_AGENT_STEPS:
            if not Grant.objects.filter(case=case, user=pm, action=action, active=True).exists():
                intake.change_access(setup, case.pk, pm.pk, action, True, 'Synthetic PSL demo access')
                added += 1
    log(f'PM agent steps: {added} grants added')


def complete(log, only=None):
    weekly_sources(log)
    sabi_bid_setup(log)
    from ._psl_demo_finance_values import finance_values
    finance_values(log)
    from ._psl_demo_pmo_values import pmo_values
    pmo_values(log)
    execution_rules(log, only)
    pm_agent_steps(log)
    escalation_decision(log)
    received_bid_authority(log)
    from ._psl_demo_mushin import mushin_lines
    mushin_lines(log)
    # D-217: the CEO logs received bids; Ada and Folake are named BU readers on a December BU project (lazy import).
    from ._psl_demo_role_lines import role_lines
    role_lines(log)
    # D-216 / 2 Dec 2026: the Finance Lead's own team members as demo Finance reviewers (none until someone joins the team).
    from ._psl_demo_finance_reviewer import finance_reviewer
    finance_reviewer(log)
    # D-216 / 2 Dec 2026: evidence age, leadership rules and December payroll inputs, so the lines get past their stops.
    from ._psl_demo_stop_values import stop_values
    stop_values(log)
    # D-216 / 3 Dec 2026: HR staff the payroll access rule names review the demo payroll runs another HR person prepares.
    from ._psl_demo_preparers import preparers
    preparers(log)
    # D-216 / 3 Dec 2026: Lagoon's legal billing details, so its invoice document shows the bill-to address.
    from ._psl_demo_billing_identity import billing_identity
    billing_identity(log)

"""Demo values that let the PMO and delivery lines reach a clear stop (psl-demo tenant only).

PSL has not supplied some business values and people (stability observations, who records Support replies, the
reporting period of a weekly report). Each is a made-up DEMO value, marked as synthetic demo data (D-216), set
through the same services the rest of the seed uses. Nothing here is PSL policy and nothing changes for a real workspace.
Repeatable: a value that is already current is left alone, so a second run adds nothing.
"""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.models import Case, Evidence
from apps.workflows.models import FactoryWork

from ._psl_demo_complete import TENANT, active_value, admin, demo_projects

# The execution rules call evidence stale after a day. A line's dossier keeps pointing at the evidence it was opened on, so
# a demo seeded a few days ago would stop every line on "stale" evidence; the demo's rules accept evidence for a month.
DEMO_MAX_AGE = 30 * 24 * 3600
RENEW_AFTER = timedelta(hours=12)
SOURCE = 'synthetic:psl-demo'
FINISHED = ('verified', 'cancelled')
AGED_LINES = ('delivery-hypercare/v1', 'delivery-go-live/v1', 'delivery-handover/v1', 'delivery-closure/v1',
              'pmo-change/v1', 'commercial/v1')


def project(prefix):
    return Case.objects.filter(tenant=TENANT, synthetic=True, kind='project', title__startswith=prefix).first()


def configurable(case):
    """The set-up account may change this project's policy: on a project it has not configured before it is given the
    project's actions, as the rules step of the seed does."""
    from apps.identity.models import Grant
    from ._psl_demo_lines import operate
    if not Grant.objects.filter(case=case, user=admin(), action='policy.configure', active=True).exists():
        operate(case, admin())
    return case


def reissue(case, definition, **changes):
    """Publish the project's own execution rules for this line again with the given values changed."""
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    from apps.workflows.factory_definitions import DEFINITIONS
    component = DEFINITIONS[definition]['component']
    owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
    configurable(case)
    config = draft_operator_policy(admin(), case.pk, component, {**active_value(component, case), **changes}, owner.pk,
                                   timezone.now() - timedelta(minutes=1))
    transition(admin(), config.pk, 'validated')
    transition(admin(), config.pk, 'active')


def accept_older_evidence(log):
    """Each line's demo execution rules accept evidence up to a month old, on the projects that hold them."""
    from apps.workflows.factory_definitions import DEFINITIONS
    changed = 0
    for definition in AGED_LINES:
        for case in demo_projects():
            value = active_value(DEFINITIONS[definition]['component'], case)
            # Work already running holds the rules it started on: changing them would stop it for revalidation.
            running = FactoryWork.objects.filter(case=case, definition=definition).exclude(status__in=FINISHED).exists()
            if value is not None and value.get('max_age_seconds', DEMO_MAX_AGE) < DEMO_MAX_AGE and not running:
                reissue(case, definition, max_age_seconds=DEMO_MAX_AGE)
                changed += 1
    log(f'PMO demo values: {changed} execution rules now accept evidence up to a month old')


def support_reply_recorders(log):
    """Who may record Support replies, and over which channels, on every project that has a delivery dossier."""
    from apps.pmo.models import DeliveryDossier
    from apps.policy.handover_reply_validators import COMPONENT
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    set_up = 0
    for case in demo_projects():
        if not DeliveryDossier.objects.filter(case=case).exists() or active_value(COMPONENT, case) is not None:
            continue
        owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
        configurable(case)
        config = draft_operator_policy(admin(), case.pk, COMPONENT,
                                       {'recorder_roles': ['PM'], 'channels': ['email', 'whatsapp', 'meeting']},
                                       owner.pk, timezone.now() - timedelta(minutes=1))
        transition(admin(), config.pk, 'validated')
        transition(admin(), config.pk, 'active')
        set_up += 1
    log(f'PMO demo values: Support reply recorders and channels set on {set_up} projects')


def allow(case, user, action, log):
    """Give a person one project action through the set-up account's delegated access change."""
    from apps.identity import intake
    from apps.identity.models import Grant
    if Grant.objects.filter(case=case, user=user, action=action, active=True).exists():
        return False
    try:
        intake.change_access(admin(), configurable(case).pk, user.pk, action, True, 'Synthetic PSL demo access')
    except (PermissionDenied, ValidationError) as exc:
        log(f'PMO demo values: {user.username} {action} on {case.title}: {type(exc).__name__}: {str(exc)[:100]}')
        return False
    return True


# What a line's named worker needs on a project beyond the seed's common list before the project takes the line's rules.
RULE_ACTIONS = {'pmo-emergency/v1': ('emergency.read', 'emergency.manage')}


def rule_principals(log):
    """Put in the rules the seed would otherwise hold back or create with a day's evidence age.

    Emergency rules were held back for want of the actions above, so the worker gets them first. Each line's rules are
    then activated here, from the same values the seed copies but with the longer evidence age, on every project that
    holds the line's sources; the seed's own rules step finds them in place."""
    from apps.workflows.factory_definitions import DEFINITIONS
    from ._psl_demo_complete import activate_rules, has_sources, template_value, worker_for
    added = made = 0
    for definition in (*AGED_LINES, *RULE_ACTIONS):
        template = template_value(definition)
        if template is None:
            continue
        template = {**template, 'max_age_seconds': max(template['max_age_seconds'], DEMO_MAX_AGE)}
        for case in demo_projects():
            if active_value(DEFINITIONS[definition]['component'], case) is None and has_sources(definition, case):
                for action in RULE_ACTIONS.get(definition, ()):
                    added += allow(case, worker_for(case), action, log)
                made += activate_rules(admin(), case, definition, template, log) is True
    log(f'PMO demo values: {made} execution rules put in place ({added} worker permissions added)')


def weekly_last_week(log):
    """A recorded review and cited narrative in last week's Monday to Sunday window, so the weekly report can be drafted
    for the week just ended (the seed's own review falls on the day the demo was built)."""
    import json
    from apps.core.services import add_evidence
    from apps.pmo.meetings import record_meeting
    from apps.pmo.models import Meeting
    from ._psl_demo_complete import WEEKLY
    from ._psl_demo_lines import person
    today = timezone.now().replace(hour=10, minute=0, second=0, microsecond=0)
    held_at = today - timedelta(days=today.weekday() + 5)
    added = 0
    for title, name in WEEKLY:
        case, pm = project(title), person(name.split('.')[0])
        if (case is None or not case.evidence.filter(kind='agent_private_report_content').exists()
                or Meeting.objects.filter(case=case, reference='PSL-DEMO-WEEKLY-002').exists()):
            continue

        def revision():
            case.refresh_from_db()
            return case.revision

        notes = add_evidence(pm, case.pk, 'meeting_notes',
                             'Weekly delivery review held last week: progress against the plan was checked. '
                             'Synthetic demo data (D-216), not a real meeting.', 'synthetic:weekly-report-meeting')
        record_meeting(pm, case.pk, 'PSL-DEMO-WEEKLY-002', 'status', held_at, 'Weekly delivery review, last week',
                       'The team reviewed last week\'s progress and agreed the next steps.',
                       [pm.pk], [{'text': 'Progress was reviewed.', 'evidence_id': notes.pk}], notes.pk, revision())
        sections = {
            'status': 'Work continued on the agreed plan last week.',
            'risks': 'No client-facing risk was confirmed last week.',
            'timeline': 'Milestone dates were unchanged by last week\'s review.',
            'next_steps': 'The project manager confirms the next review with the client.',
        }
        add_evidence(pm, case.pk, 'agent_private_report_content', json.dumps({
            'protocol': 'pmo-weekly-client-content/v1',
            'sections': {topic: {'text': text, 'evidence_ids': [notes.pk]} for topic, text in sections.items()}}),
            'synthetic:human-authored-client-report')
        added += 1
    log(f'PMO demo values: {added} weekly reports have last week\'s review and narrative')


def hypercare_observations(log):
    """Lekki's stability criteria and the Engineering and Infrastructure observations a qualified assessment needs."""
    from apps.core.services import add_evidence
    from apps.pmo.delivery import capture_source, verify_source
    from apps.pmo.models import DeliveryDossier
    from ._psl_demo_complete import copy_hypercare_criteria
    from ._psl_demo_lines import person
    from tests.helpers import rev
    case, pm = project('Lekki Retail'), person('tunde')
    dossier = case and DeliveryDossier.objects.filter(case=case, records__kind='release_outcome').first()
    if dossier is None:
        return
    owner = case.evidence.filter(kind='policy_decision').order_by('pk').first()
    copy_hypercare_criteria(admin(), configurable(case), owner)
    added = 0
    for kind, metrics in (('hypercare_engineering', {'errors': {'value': 0, 'unit': 'count'}}),
                          ('hypercare_infrastructure', {'availability': {'value': 100, 'unit': 'percent'}})):
        if dossier.sources.filter(kind=kind).exists():
            continue
        note = add_evidence(pm, case.pk, 'hypercare_observation',
                            f'{kind.split("_")[1].capitalize()} confirms the release is stable. '
                            'Synthetic demo data (D-216), not a real observation.', 'synthetic:psl-demo')
        source = capture_source(pm, case.pk, dossier.pk, kind, 'demo:' + kind, note.pk, {
            'observed_at': timezone.now().isoformat(), 'confirmed': True, 'metrics': metrics}, rev(case))
        verify_source(pm, case.pk, source.pk, rev(case))
        added += 1
    log(f'PMO demo values: {added} stability observations recorded on Lekki Retail')


def go_live_reaffirmation(log):
    """Lekki's seeded client sign-off is recorded; its project manager may also re-attest it, which needs the PM's
    reaffirmation action in the project's decision actions (otherwise the screen says no project manager is assigned)."""
    from apps.policy.services import active_component, reference_values
    from .seed_psl_demo import Command
    case = project('Lekki Retail')
    if case is None:
        return
    try:
        reference_values(active_component('D05.decision_action_matrix', case))
        return
    except (PermissionDenied, ValidationError):
        pass
    seed = Command()
    seed.admin = admin()
    seed.artifact(configurable(case), case.evidence.filter(kind='policy_decision').order_by('pk').first(), 'D05.decision_action_matrix',
                  'schema:psl/decision-actions/v8', {'rules': [{'role': 'PM', 'actions': ['reaffirm_go_live']}]})
    log('PMO demo values: Lekki Retail project manager may re-attest the go-live sign-off')


def commercial_requirements(log):
    """A commercial line still in progress reads the requirements its intake names, which go stale after a day; record a
    current copy of them and a new intake pointing at it. The new intake names the project's current proposal as its
    predecessor (3 Dec 2026: an intake naming an older one stops the line on "Commercial predecessor changed")."""
    from apps.core.services import add_evidence
    from apps.pmo import commercial_intake
    from apps.pmo.models import CommercialCase
    from ._psl_demo_lines import person
    from tests.helpers import rev
    renewed = 0
    for case in demo_projects():
        head = commercial_intake.latest(case)
        if head is None or not FactoryWork.objects.filter(case=case, definition='commercial/v1').exclude(
                status__in=FINISHED).exists():
            continue
        pm = head.created_by
        value = commercial_intake.read(pm, case, head)
        current = case.evidence.get(pk=value['requirements']) if value['requirements'] else None
        proposal = CommercialCase.objects.filter(case=case).values_list('current_id', flat=True).first()
        if current is None or (current.created_at > timezone.now() - RENEW_AFTER and value['predecessor_id'] == proposal):
            continue
        if current.created_at <= timezone.now() - RENEW_AFTER:
            current = add_evidence(pm, case.pk, 'requirements',
                                   f'{case.title}: requirements as they stand today. Synthetic demo data (D-216), not a '
                                   'real record.', SOURCE)
        commercial_intake.capture(pm, case.pk, {**value, 'requirements': current.pk, 'predecessor_id': proposal}, head.pk,
                                  rev(case))
        renewed += 1
    log(f'PMO demo values: {renewed} commercial intakes now point at current requirements')


def pmo_values(log):
    rule_principals(log)
    accept_older_evidence(log)
    support_reply_recorders(log)
    weekly_last_week(log)
    hypercare_observations(log)
    go_live_reaffirmation(log)
    commercial_requirements(log)

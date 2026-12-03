"""Demo values that take the PMO, delivery and Finance lines past the stops a walk of the demo found (psl-demo only).

Synthetic demo data (D-216), never PSL policy, real approvers or a real workspace. Repeatable: a value already in place
is left alone, so a second run adds nothing. `_psl_demo_complete.complete` calls `stop_values` last.

* Evidence age. The lines' synthetic execution rules call evidence stale after a day, so a demo seeded a few days ago
  stops on "missing or stale" (planning, delivery release, emergency, closure, hypercare, forecast and the rest). Every
  line's demo rules accept evidence up to a month old, as `_psl_demo_pmo_values` already does for six lines. Work that
  was stopped by stale evidence adopts the new rules through the audited profile adoption; work waiting on anything
  else keeps the rules it started on, and its project's rules are then left alone.
* Leadership report. A project holding the leadership theme templates gets the leadership line's execution rules,
  a no-sign-in preparer and inbox (automated) of its own, who receives the Tuesday and monthly reports, and the PMO Lead
  as monthly reviewer, the way the PSL leadership projects run. A report from current information covers every demo
  project, so the automated preparers and inboxes read each one.
* Planning. A department decision's observation and the planning alignment meetings count for a day: the placeholder
  owner observes the same decision again and the project manager holds the alignment again (demo records).
* December payroll. The supplied payroll exports go stale after a day; the source owner supplies the same export again
  (a new version, same rows) so the December run can start. November and January are not touched.
"""
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.models import Case, Evidence
from apps.workflows.models import FactoryWork

from ._psl_demo_complete import RESTRICTED, TENANT, active_value, admin, demo_projects
from ._psl_demo_pmo_values import DEMO_MAX_AGE, FINISHED, RENEW_AFTER, configurable, reissue

LABEL = 'Synthetic demo data (D-216)'
ADOPT_REASON = f'{LABEL}: the demo execution rules accept evidence up to a month old.'


def stop_values(log):
    for step in (evidence_age, leadership_rules, planning_observations, december_payroll):
        with transaction.atomic():
            step(log)


# -- evidence age ---------------------------------------------------------------------------------------------------------

def stale_stopped(work):
    """True when the work's only reason to stop is evidence older than its rules accept."""
    from apps.workflows import factory
    try:
        _, value = factory.profile(work, recovery=True)
        _, _, missing, stale, _, _ = factory.snapshot(work, value)
    except (PermissionDenied, ValidationError):
        return False
    return bool(stale) and not missing


def evidence_age(log):
    from apps.policy.services import active_component
    from apps.workflows.factory import adopt_profile
    from apps.workflows.factory_definitions import DEFINITIONS
    changed = adopted = kept = 0
    for definition, meta in DEFINITIONS.items():
        if definition in RESTRICTED or definition == 'process-handoff/v1':
            continue
        for case in demo_projects():
            value = active_value(meta['component'], case)
            if (value is None or value.get('definition') != definition
                    or value.get('max_age_seconds', DEMO_MAX_AGE) >= DEMO_MAX_AGE):
                continue
            running = list(FactoryWork.objects.filter(case=case, definition=definition).exclude(status__in=FINISHED)
                           .order_by('pk'))
            if any(not stale_stopped(work) for work in running):
                kept += 1
                continue
            try:
                with transaction.atomic():
                    reissue(case, definition, max_age_seconds=DEMO_MAX_AGE)
                    config = active_component(meta['component'], case)
                    for work in running:
                        work.refresh_from_db()
                        adopt_profile(admin(), work.pk, work.revision, config.pk, ADOPT_REASON)
            except (PermissionDenied, ValidationError) as exc:
                # The rules name a person who no longer qualifies on this project; the rules stay as they are.
                log(f'stop values: {definition} on {case.title} kept: {type(exc).__name__}: {str(exc)[:120]}')
                kept += 1
                continue
            changed += 1
            adopted += len(running)
    log(f'stop values: {changed} execution rules accept evidence up to a month old, {adopted} stopped works adopted them, '
        f'{kept} left as they were ({LABEL})')


# -- leadership report rules ----------------------------------------------------------------------------------------------

LEADERSHIP = 'pmo-leadership-report/v1'


def leadership_template(case):
    """True when the project holds both leadership theme templates (Tuesday and monthly) a leadership report needs."""
    from apps.documents.models import Template
    from apps.pmo.leadership_reporting import THEMES
    found = set()
    for template in Template.objects.filter(case=case, definition__document_type='status_report'):
        fields = set(template.definition.get('required_fields', []))
        for kind, themes in THEMES.items():
            if fields == {'executive_summary', *themes}:
                found.add(kind)
    return found == set(THEMES)


def leadership_rules(log):
    from apps.identity.actions import ACTIONS
    from apps.identity.models import Grant
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    from apps.workflows.factory_definitions import DEFINITIONS
    from ._psl_demo_complete import template_value
    component = DEFINITIONS[LEADERSHIP]['component']
    template = template_value(LEADERSHIP)
    if template is None:
        log('stop values: no leadership rules to copy')
        return
    users, made = get_user_model().objects, []
    for case in demo_projects():
        if active_value(component, case) is not None or not leadership_template(case):
            continue
        preparer, _ = users.get_or_create(username=f'psl-demo-leadership-preparer-{case.pk.hex[:8]}', defaults={
            'first_name': f'Leadership report preparer (automated, {LABEL})'})
        if preparer.has_usable_password():
            preparer.set_unusable_password()
            preparer.save()
        # A no-sign-in account holding the project's actions, as the PSL leadership projects' preparers do.
        for action in ACTIONS:
            Grant.objects.get_or_create(case=case, user=preparer, action=action, defaults={'active': True})
        owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
        configurable(case)
        value = {**template, 'preparer_id': preparer.pk, 'executor_id': preparer.pk, 'max_age_seconds': DEMO_MAX_AGE}
        config = draft_operator_policy(admin(), case.pk, component, value, owner.pk, timezone.now() - timedelta(minutes=1))
        transition(admin(), config.pk, 'validated')
        transition(admin(), config.pk, 'active')
        made.append(case.title)
    log(f'stop values: leadership report rules on {", ".join(made) or "no new project"} ({LABEL})')
    leadership_delivery(log)
    leadership_reads(log)


AUDIENCES = ('internal',)


def leadership_delivery(log):
    """Where a leadership report from these projects goes: an automated internal inbox, and its theme templates kept."""
    from apps.documents.models import Template
    from apps.identity.models import Grant
    from apps.policy.services import register_reference, resolve
    from apps.workflows.factory_definitions import DEFINITIONS
    from .seed_psl_demo import Command
    seed = Command()
    seed.admin = admin()
    component, users, done = DEFINITIONS[LEADERSHIP]['component'], get_user_model().objects, []
    for case in demo_projects():
        value = active_value(component, case)
        # A project whose leadership report already ran keeps its delivery rules: changing them would reopen that report.
        if (value is None or not leadership_template(case)
                or FactoryWork.objects.filter(case=case, definition=LEADERSHIP).exists()):
            continue
        current = resolve('D11.recipient_grant_refs', case)
        refs = list(current.configuration.envelope['value']) if current.status == 'ACTIVE' else []
        audiences = {row['audience'] for row in reference_values_or_empty('D11.recipient_grant_refs', case)}
        owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
        configurable(case)
        if not set(AUDIENCES) <= audiences:
            recipient, _ = users.get_or_create(username=f'psl-demo-leadership-inbox-{case.pk.hex[:8]}', defaults={
                'first_name': f'Leadership report inbox (automated, {LABEL})'})
            if recipient.has_usable_password():
                recipient.set_unusable_password()
                recipient.save()
            for audience in AUDIENCES:
                if audience in audiences:
                    continue
                for action in ('case.read', 'document.receive:' + audience):
                    Grant.objects.get_or_create(case=case, user=recipient, action=action, defaults={'active': True})
                refs.append(register_reference(admin(), case.pk, f'psl-demo:leadership-recipient:{audience}',
                                               'schema:psl/document-recipient/v1',
                                               {'audience': audience, 'user_id': recipient.pk}, owner.pk).ref)
            seed.activate(case, owner, 'D11.recipient_grant_refs', refs)
            done.append(case.title)
        inbox = users.filter(username=f'psl-demo-leadership-inbox-{case.pk.hex[:8]}').first()
        if inbox and not reference_values_or_empty('OPS.leadership_audience', case):
            # Who receives each theme (the PSL leadership projects' shape), and the PMO Lead reviews the monthly report.
            seed.artifact(case, owner, 'OPS.leadership_audience', 'schema:psl/leadership-audience/v1', {
                'internal_tuesday:internal': [inbox.pk], 'monthly_executive:internal': [inbox.pk],
                'monthly_executive:management': None})
            done.append(case.title)
        if not reference_values_or_empty('OPS.leadership_review_authority', case):
            seed.artifact(case, owner, 'OPS.leadership_review_authority', 'schema:psl/leadership-review-authority/v1',
                          {'role': 'PMO Lead'})
            done.append(case.title)
        stored = reference_values_or_empty('D11.template_storage_retention_rules', case)
        themes = [template.pk for template in Template.objects.filter(case=case, definition__document_type='status_report')
                  .order_by('pk') if template.definition.get('internal_review_required') is not None]
        if stored and not set(themes) <= set(stored[0]['template_ids']):
            schema = 'schema:psl/document-storage/v2' if 'closure_inventory' in stored[0] else 'schema:psl/document-storage/v1'
            seed.artifact(case, owner, 'D11.template_storage_retention_rules', schema, {
                **{key: item for key, item in stored[0].items() if key != 'template_ids'},
                'template_ids': list(dict.fromkeys([*stored[0]['template_ids'], *themes]))})
            done.append(case.title)
    log(f'stop values: leadership report inbox or templates set on {", ".join(dict.fromkeys(done)) or "no project"} ({LABEL})')


def reference_values_or_empty(component, case):
    from apps.policy.services import active_component, reference_values
    try:
        return reference_values(active_component(component, case))
    except (PermissionDenied, ValidationError):
        return []


# A report from current information covers every PSL project; its automated preparer and inbox read each one it covers,
# except the payroll and BU totals projects.
LEADERSHIP_READS = ('case.read', 'report.read', 'meeting.read', 'issue.read', 'change.read')


def private_project(case):
    """Payroll and BU totals projects: private pay and BU data never reach a leadership report, even in the demo."""
    from apps.policy.bu_validators import SOURCE
    from apps.policy.payroll_validators import ACCESS
    from apps.policy.services import resolve
    if case.title.startswith('PSL HR \u00b7') or 'business unit totals' in case.title:
        return True
    return any(resolve(component, case).status == 'ACTIVE' for component in (ACCESS, SOURCE))


def leadership_reads(log):
    from apps.identity.models import Grant
    from apps.workflows.factory_definitions import DEFINITIONS
    component = DEFINITIONS[LEADERSHIP]['component']
    preparers = {value['preparer_id'] for value in (active_value(component, case) for case in demo_projects())
                 if value and value.get('preparer_id')}
    added = 0
    users = get_user_model().objects.filter(Q(pk__in=preparers) | Q(username__startswith='psl-demo-leadership-inbox-'))
    for user in users.filter(is_active=True).order_by('pk'):
        if user.has_usable_password():
            continue
        for case in demo_projects():
            if private_project(case):
                continue
            for action in LEADERSHIP_READS:
                added += Grant.objects.get_or_create(case=case, user=user, action=action, defaults={'active': True})[1]
    log(f'stop values: {added} read grants for the automated leadership preparers and inboxes ({LABEL})')


# -- planning department observations -------------------------------------------------------------------------------------

def planning_observations(log):
    """A department decision's observation expires after a day; its placeholder owner looks at the same decision again."""
    from apps.core.services import add_evidence
    from apps.pmo import approvals
    from apps.pmo.models import ApprovalRequest
    renewed = aged = 0
    from apps.pmo import planning
    for case in demo_projects():
        work = FactoryWork.objects.filter(case=case, definition='planning/v1').exclude(status__in=FINISHED).first()
        packet = planning.latest(case, 'packet')
        # 3 Dec 2026: a project whose planning has not started yet (Agege) also keeps current alignments, so the PM who
        # starts it in the demo is not stopped on them; its packet's recorder holds them.
        if work is None and (packet is None or FactoryWork.objects.filter(case=case, definition='planning/v1').exists()):
            continue
        aged += planning_alignment(case, work.actor if work else packet.created_by, log)
        if work is None:
            continue
        for request in ApprovalRequest.objects.filter(case=case).order_by('pk'):
            receipt = request.source_receipts.order_by('-pk').first()
            seen = receipt.observations.order_by('-pk').first() if receipt else None
            if seen is None or seen.status != 'referenced' or timezone.now() - seen.created_at < RENEW_AFTER:
                continue
            body = json.dumps({**seen.payload, 'observed_at': timezone.now().isoformat()})
            try:
                with transaction.atomic():
                    proof = add_evidence(admin(), case.pk, 'approval_observation', body, 'synthetic:psl-demo')
                    approvals.observe(seen.actor, case.pk, receipt.pk, proof.pk)
            except (PermissionDenied, ValidationError) as exc:
                log(f'stop values: planning observation on {case.title} kept: {type(exc).__name__}: {str(exc)[:120]}')
                continue
            renewed += 1
    log(f'stop values: {renewed} planning department decisions observed again by their placeholder owners, {aged} planning '
        f'alignments held again by the project manager ({LABEL})')


def planning_alignment(case, actor, log):
    """The planning alignment meetings count for a day; the project manager holds each alignment again, as a demo record."""
    from apps.pmo import planning
    from apps.pmo.meetings import record_meeting
    from apps.pmo.models import MeetingVersion
    from tests.helpers import rev
    packet = planning.latest(case, 'packet')
    requirements = case.evidence.filter(kind='requirements').order_by('-pk').first()
    if packet is None or requirements is None:
        return 0
    renewed, now = 0, timezone.now()
    for offset, purpose in enumerate(planning.PURPOSES):
        link = planning.latest(case, purpose)
        held = MeetingVersion.objects.filter(pk=json.loads(link.body).get('meeting_version_id')).first() if link else None
        if held is None or now - held.occurred_at < RENEW_AFTER:
            continue
        try:
            with transaction.atomic():
                meeting = record_meeting(actor, case.pk, f'PSL-DEMO-ALIGN-{now:%Y%m%d%H%M}-{offset}', 'alignment',
                                         now - timedelta(minutes=5), purpose,
                                         f'Planning alignment held again with the team. {LABEL}, not a real meeting.',
                                         [actor.pk], [], requirements.pk, rev(case))
                planning.align(actor, case.pk, packet.pk, purpose, meeting.pk)
        except (PermissionDenied, ValidationError) as exc:
            log(f'stop values: planning alignment on {case.title} kept: {type(exc).__name__}: {str(exc)[:120]}')
            continue
        renewed += 1
    return renewed


# -- December payroll inputs ----------------------------------------------------------------------------------------------

DECEMBER = 'PSL HR · payroll run, December'


def december_payroll(log):
    """The December run's source owner supplies each export again, unchanged but extracted now."""
    from adapters.hrfinance import timestamp
    from apps.finance import payroll
    from apps.finance.models import PayrollInput, PayrollRequest
    from tests.helpers import rev
    case = Case.objects.filter(tenant=TENANT, synthetic=True, title=DECEMBER).first()
    if case is None or FactoryWork.objects.filter(case=case, definition='finance-payroll/v1').exists():
        return
    renewed = 0
    now = timezone.now()
    for request in PayrollRequest.objects.filter(case=case).order_by('pk'):
        for provider in request.metadata['providers']:
            latest = PayrollInput.objects.filter(request=request, provider=provider).order_by('-version').first()
            if latest is None or now - timestamp(latest.metadata['extracted_at']) < RENEW_AFTER:
                continue
            body = json.dumps({**latest.payload, 'extracted_at': now.isoformat()})
            payroll.capture(latest.actor, case.pk, request.pk, provider, f'demo-refresh-{provider}-{now:%Y%m%d%H%M}', body,
                            rev(case), replaces=latest.pk)
            renewed += 1
    log(f'stop values: {renewed} December payroll exports supplied again by their source owner ({LABEL})')

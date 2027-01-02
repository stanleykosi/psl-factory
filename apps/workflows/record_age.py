"""24 Dec 2026 (design engineer decision, finding P69): work already started follows the 31-day record age.

A started work is bound to the exact execution setting it was claimed under (`FactoryWork.policy`): once its project has a
newer version the line refuses it (`policy_changed`), and the database guards refuse the older version too. So a project
gets the raised setting and its started work moves to it in one transaction. Only the binding moves (as in
`factory.adopt_profile`): steps used, allowance, people, evidence and source stay. A work stopped by a finding is made
ready, so the line looks again; an open request pinned to the old setting is closed, and the line asks again.

Some work cannot move (it is running, an earlier send is unconfirmed or already made, or a decision is pinned to its
setting). Its project keeps that one line's setting as it is, so the work is not broken; running the command again moves
it, or leaves it finished. Finished and cancelled work, and work on a project's own setting, is never touched.
"""
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import event
from apps.finance.models import InvoiceReview
from apps.policy import execution_settings, organisation_rules
from apps.policy.services import reference_values, resolve

from . import factory
from .factory_definitions import DEFINITIONS, definition
from .models import FactoryWork, HumanTask, TaskEvent

FIELD, TARGET = 'max_age_seconds', execution_settings.RECORD_AGE_SECONDS
REASON = ('Design engineer decision, 24 Dec 2026: a line works from a record for 31 days instead of 24 hours; '
          'engineering default, not PSL business policy. Work already started follows.')
OVER = {'verified': 'it is finished', 'cancelled': 'it was cancelled',
        'followup_needed': 'it has stopped and needs its own follow-up'}
RUNNING = 'it is being run right now; run the command again afterwards'
UNCONFIRMED = 'an earlier send or provider answer is still unconfirmed; check it, then run the command again'
SENT = 'it has already sent or recorded something under its current setting, so moving it could send it again'
REVIEWED = 'Finance has already reviewed its invoice under its current setting, and moving it would undo that review'
PROOF = 'the milestone proof was accepted under its current setting, and moving it would set that proof aside'
OWN = 'it is on the project’s own setting'
WAITS = 'another piece of work on this line in this project cannot move yet, so the line’s setting is kept there'
# These keep the line's setting on the project as it is: a newer version there would stop the work.
OTHER_CHANGES = 'the proposed setting changes more than record age and needs a separate review'
HOLDS = {RUNNING, UNCONFIRMED, SENT, REVIEWED, PROOF, OTHER_CHANGES}


def _age(configuration):
    return reference_values(configuration)[0].get(FIELD, TARGET)


def _current(component, case):
    result = resolve(component, case)
    return result.configuration if result.status == 'ACTIVE' else None


def _own_setting(rule_set, case, component):
    if case.pk == rule_set.home_id:
        current = _current(component, case)
        return current is not None and not execution_settings.organisation_setting(current)
    return organisation_rules.has_own(case, component, {component})


def _blocker(work):
    """Why this unfinished work cannot move to another version of its setting yet; None when it can."""
    if work.lease_until and work.lease_until > timezone.now():
        return RUNNING
    state = factory.cancellation_status(work)      # what cancelling it now would find outside
    sent = state == 'followup_needed'
    if work.definition == 'rfp-response/v1':
        from .factory_rfp import native_publications, pending_jobs

        if pending_jobs(work).exists():
            state = 'waiting_effect'
        sent = sent or native_publications(work).filter(job__status='confirmed').exists()
    if work.status == 'waiting_effect' or state == 'waiting_effect':
        return UNCONFIRMED
    if sent:
        return SENT
    if work.invoice_id and InvoiceReview.objects.filter(invoice_id=work.invoice_id).exists():
        return REVIEWED
    if HumanTask.objects.filter(case=work.case, status='completed', kind='factory_information',
                                factory_key__startswith=f'factory:{work.pk}:', context__profile=work.policy_id,
                                context__missing__contains=['invoice_milestone_proof']).exists():
        return PROOF
    return None


def _assess(rule_set, sources, work, running):
    """None when the work has nothing to follow; '' when it can move; otherwise why it stays where it is."""
    if work.policy_id is None or _age(work.policy) >= TARGET:
        return None            # not started yet (it takes the setting then in force), or already there
    if work.status in OVER:
        return OVER[work.status]
    component = definition(work.definition)['component']
    if not execution_settings.organisation_setting(work.policy) or _own_setting(rule_set, work.case, component):
        return OWN
    if component not in sources:
        return None
    if running:
        return RUNNING
    target = _current(component, work.case) if work.case_id == rule_set.home_id else sources[component].configuration
    if target is None:
        return OTHER_CHANGES
    proposed = dict(reference_values(target)[0])
    proposed[FIELD] = max(TARGET, proposed.get(FIELD, 0))
    if not factory.only_record_age_raised(work.policy, proposed):
        return OTHER_CHANGES
    blocker = _blocker(work)
    if blocker:
        return blocker
    return 'it was cancelled' if work.cancel_requested else ''


def _works(case, *, lock):
    """[(work, locked elsewhere)] of every line's work on this project; with `lock`, held until the transaction ends."""
    query = FactoryWork.objects.filter(case=case, definition__in=execution_settings.LINES).select_related(
        'case', 'policy', 'actor').order_by('pk')
    if not lock:
        return [(work, False) for work in query]
    mine = {work.pk: work for work in query.select_for_update(of=('self',), skip_locked=True)}
    return [(mine.get(work.pk, work), work.pk not in mine) for work in query]


def _assessed(rule_set, case, *, lock):
    sources = execution_settings.organisation_sources(case.tenant)
    rows = []
    for work, running in _works(case, lock=lock):
        reason = _assess(rule_set, sources, work, running)
        if reason is not None:
            rows.append((work, reason))
    return rows


def held(rule_set, case, *, lock=False):
    """The line settings this project keeps as they are for now: unfinished work on them could not move."""
    out = set()
    for work, reason in _assessed(rule_set, case, lock=lock):
        component = definition(work.definition)['component']
        current = _current(component, case)
        if reason in HOLDS and current is not None and current.pk == work.policy_id:
            out.add(component)
    return out


def plan(rule_set, case):
    """What following would do to each started work here, without changing anything: [(work, '' or why it stays)]."""
    kept = held(rule_set, case)
    return [(work, WAITS if not reason and definition(work.definition)['component'] in kept else reason)
            for work, reason in _assessed(rule_set, case, lock=False)]


def _move(applier, work, config, *, wake=True):
    previous, before = work.policy_id, work.status
    work.policy = config
    for task in HumanTask.objects.select_for_update().filter(
            case=work.case, status='open', factory_key__startswith=f'factory:{work.pk}:', context__profile=previous):
        TaskEvent.objects.create(task=task, actor=applier, action='factory.profile_superseded',
                                 data={'from_profile': previous, 'to_profile': config.pk, 'reason': REASON})
        task.status = 'returned'
        task.revision += 1
        task.save(update_fields=['status', 'revision'])
    if work.status == 'blocked':
        work.status, work.finding = 'ready', ''
    work.revision += 1
    work.save(update_fields=['policy', 'status', 'finding', 'revision', 'updated_at'])
    event(applier, work.case, 'factory.record_age_raised', work=work.pk, previous=previous, current=config.pk,
          reason=REASON, status_before=before, status=work.status)
    if wake:
        from .factory_progress import wake_waiting

        wake_waiting(work.pk)


def follows(work):
    """The current setting this unfinished work moves to when it is next claimed, or None. Reads only.

    Only the record age differs, both settings are the organisation's, and nothing about the work (something sent,
    reviewed or unconfirmed, or a worker holding it) keeps it where it is.
    """
    if work.policy_id is None or work.status in factory.TERMINAL or work.cancel_requested:
        return None
    component = definition(work.definition)['component']
    config = _current(component, work.case)
    if (config is None or config.pk == work.policy_id or _age(config) < TARGET
            or not execution_settings.organisation_setting(work.policy)
            or not execution_settings.organisation_setting(config)
            or not factory.only_record_age_raised(work.policy, reference_values(config)[0])
            or _blocker(work)):
        return None
    return config


def catch_up(work):
    """Finished work reopened after the raise (a month checked again, a correction) is still bound to the old setting.

    It was left alone while it was finished; it follows as it is claimed, on the command's own conditions (`follows`).
    The caller holds the work and has checked no one else is running it.
    """
    config = follows(work)
    if config is not None:
        _move(work.execution_actor, work, config, wake=False)


@transaction.atomic
def follow(rule_set, case):
    """Move every started work here that can to the project's raised setting: [(work, '' when moved, or why not)]."""
    rows = []
    try:
        for work, reason in _assessed(rule_set, case, lock=True):
            if not reason:
                config = _current(definition(work.definition)['component'], case)
                if (config is None or _age(config) < TARGET
                        or not execution_settings.organisation_setting(config)
                        or not factory.only_record_age_raised(work.policy, reference_values(config)[0])):
                    reason = WAITS
                else:
                    _move(rule_set.applier, work, config)
            rows.append((work, reason))
    except DatabaseError as exc:
        # One refusal undoes this project's copy as well, so none of its started work is left behind.
        raise ValidationError(f'The record check refused a started work ({factory.database_reason(exc)})') from None
    return rows


def _projects(rule_set):
    return Case.objects.filter(tenant=rule_set.tenant, synthetic=False, kind='project').exclude(
        pk=rule_set.home_id).order_by('created_at', 'pk')


def preview(rule_set):
    """(settings below 31 days, [(project, changing, kept)], [(work, '' or why it stays)]) without changing anything."""
    tenant = rule_set.tenant
    sources = execution_settings.organisation_sources(tenant)
    below = sorted({name for name, source in sources.items() if _age(source.configuration) < TARGET}
                   | set(execution_settings.home_below(tenant, FIELD, TARGET)))
    lines = sorted(name for name, source in sources.items() if FIELD in reference_values(source.configuration)[0])
    works = plan(rule_set, rule_set.home)
    projects = []
    for case in _projects(rule_set):
        kept = held(rule_set, case)
        behind = [name for name in lines if not _own_setting(rule_set, case, name)
                  and (_current(name, case) is None or _age(_current(name, case)) < TARGET)]
        if behind:
            projects.append((case, [n for n in behind if n not in kept], [n for n in behind if n in kept]))
        works += plan(rule_set, case)
    return below, projects, works


def apply(rule_set):
    """Raise the settings and move started work: (raised on home, project results, {project id: work rows}).

    The home and each project are each one transaction: the new setting and the moves stand or fall together.
    """
    tenant = rule_set.tenant
    rows = {}
    with transaction.atomic():
        Case.objects.select_for_update().get(pk=rule_set.home_id)
        raised = execution_settings.raise_record_age(tenant, kept_on_home=held(rule_set, rule_set.home, lock=True))
        rows[rule_set.home_id] = follow(rule_set, rule_set.home)
    results = execution_settings.apply_raised_to_existing_projects(
        tenant, FIELD, TARGET, keep=lambda case: held(rule_set, case, lock=True),
        follow=lambda case: rows.__setitem__(case.pk, follow(rule_set, case)))
    for case, _, _, refusal in results:
        if refusal:
            rows.pop(case.pk, None)
    return raised, results, rows


def line_title(work):
    return DEFINITIONS[work.definition]['title']

"""Whose turn one piece of PM-line work is, saved as `WorkTurn` records: raise, keep and clear.

Who may be told comes from the table (apps/core/turn_words); whether they are told comes from the work page's own answer for that
person, never from a station's label. Only those few people are checked. A person whose answer cannot be read just now keeps what
they have: unknown neither raises a turn nor clears one. Nothing here runs inside a page read.
"""
import json
import logging
from collections import namedtuple
from datetime import datetime, timedelta, timezone as utc_zone
from time import monotonic

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.db.models import Exists, Max, Min, OuterRef, Q, Subquery
from django.http import Http404
from django.utils import timezone

from apps.core.models import Audit
from apps.core.read_observation import assert_command_allowed, observation_scope
from apps.documents.contracts import digest
from apps.documents.models import ControlledReview
from apps.identity.services import can
from apps.identity.team_models import StaffMembership
from apps.pmo.weekly_writing_model import WeeklyWritingRequest
from apps.workflows import line_stations
from apps.workflows.models import FactoryWork, HumanTask

from . import turn_pages, turn_words as words
from .alert_models import AlertRead, WorkTurn, WorkTurnCheck

log = logging.getLogger(__name__)

UNKNOWN = object()
STOPPED = ('cancelled', 'followup_needed')
_EARLIEST = datetime.min.replace(tzinfo=utc_zone.utc)
# current: the station the work page shows as current, for this reader. for_you: the page's own "this is yours". row: its reading.
# sentence: set only where the station's table sentence would be untrue.
Page = namedtuple('Page', 'current for_you row sentence', defaults=(None,))
Wanted = namedtuple('Wanted', 'station kind sentence')
Result = namedtuple('Result', 'raised kept cleared', defaults=(0, 0, 0))

# The D05 names (Who does what) that stand behind each entry of the table.
D05 = {words.PMO_LEAD: ('PMO Lead', 'Head of PMO'), words.FINANCE_LEAD: ('Finance',)}
STAFF = {words.PMO_LEAD: 'pmo-lead', words.FINANCE_LEAD: 'finance-lead'}


# --- the people the table names ----------------------------------------------------------------------------------------------

def _rows(component, case):
    from apps.policy.services import active_component, reference_values
    try:
        return reference_values(active_component(component, case))
    except (PermissionDenied, ValidationError):
        return []


def _users(ids):
    return list(get_user_model().objects.filter(pk__in=ids, is_active=True).order_by('pk'))


def _org_members(case, role, mode):
    return StaffMembership.objects.filter(active=True, role=role, mode=mode, case__kind='project', case__tenant=case.tenant,
                                          case__synthetic=case.synthetic).values_list('user_id', flat=True)


def _issue_owner(work):
    from apps.pmo.issue_models import Issue
    try:
        issue = json.loads(work.source_head.body)['issue_id']
    except (AttributeError, KeyError, TypeError, ValueError):
        return []
    return list(Issue.objects.filter(pk=issue, case=work.case).values_list('current__owner_id', flat=True))


def holders(work, who):
    """The active people behind one entry of the table for this work, with whoever covers for them now (D05 delegation)."""
    if who == words.ISSUE_OWNER:
        return _users(_issue_owner(work))
    if who == words.INCIDENT_LEAD:
        from apps.pmo.emergencies import emergency_policy
        try:
            names = (emergency_policy(work.case)[0]['incident_lead_role'],)
        except (PermissionDenied, ValidationError, KeyError):
            return []
    else:
        names = D05.get(who, (who,))
    assigned = _rows('D05.role_principal_assignments', work.case)
    ids = {row['user_id'] for row in assigned if row['role'] in names}
    now = timezone.now()
    for row in _rows('D05.delegation_rules', work.case):
        if (row['role'] in names and row['principal_id'] in ids and 'decision_scope' not in row
                and _instant(row['valid_from']) <= now < _instant(row['valid_until'])):
            ids.add(row['delegate_id'])
    if who in STAFF:
        ids.update(_org_members(work.case, STAFF[who], 'lead'))
    return _users(ids)


def _instant(value):
    from apps.policy.role_assignments import instant
    return instant(value)


def _documents(work):
    """The ids of the document versions this work has now."""
    from apps.identity.role_factory_decisions import document_handlers
    from apps.workflows import factory_commercial, factory_rfp

    source = {**document_handlers()[0], 'commercial/v1': factory_commercial.document,
              'rfp-response/v1': factory_rfp.review_document}.get(work.definition)
    if source is None:
        return []
    try:
        held = source(work)
    except line_stations.UNREADABLE:
        return []
    return [version.pk for version in (held if isinstance(held, list) else [held]) if version]


def _review_tasks(work):
    """The reviews now waiting on this work's documents."""
    return list(HumanTask.objects.filter(case=work.case, version_id__in=_documents(work), status='open').select_related('version'))


def _review_roles(work):
    """The role each review now waiting on this work's document was set for."""
    return tuple(sorted({task.required_role for task in _review_tasks(work)}))


def _review_asked_at(work):
    """When the oldest review now waiting was asked for, or None. A turn older than this was about an earlier version."""
    return min((task.created_at for task in _review_tasks(work)), default=None)


def _may_review(user, work, role):
    """The review's own rules: the permission, the authority for its role, independence and the report's sources."""
    from apps.pmo.leadership_reporting import binding_access
    from apps.pmo.rfp_submission_pack import require_independent_review
    from apps.policy.services import decision_authority

    try:
        if not can(user, work.case, 'document.review_controlled'):
            return False
        decision_authority(user, work.case, role, 'approve')
        for task in _review_tasks(work):
            if task.required_role == role:
                require_independent_review(user, task.version)
                binding_access(user, task.version)
    except (Http404, PermissionDenied, ValidationError):
        return False
    return True


# --- the work page's own answer ----------------------------------------------------------------------------------------------

def page_for(actor, work_id):
    """What the work's page says to this person: a Page, None when they cannot open it, or UNKNOWN when it cannot be read now."""
    from apps.core.factory_api.work import observed_work
    from apps.core.factory_api.work_tracking import line_read

    try:
        with observation_scope():
            work, row, protected = observed_work(actor, work_id)
            if protected.get('recipient_only') or protected.get('handoff'):
                return None
            line = line_read(work, row, actor)
            if line is None:
                return None
            found = turn_pages.answer(actor, work, row, line['current_station'], bool(line['next_step']['for_you']))
    except (Http404, PermissionDenied):
        return None
    except Exception:
        log.exception('Could not read whose turn work %s is', work_id)
        return UNKNOWN
    # A changed record or an unsure send is not this station's step (those alerts are a later increment).
    held = row.get('readiness_changed') or row.get('can_reconcile') or work.status == 'waiting_effect'
    return Page(found.station, bool(found.for_you) and not held, found.row, found.sentence)


def records_for(actor, work):
    """The line's own answer to "may this person record a step for someone who cannot sign in?"."""
    from apps.core.factory_api import staff_records

    if work.definition not in staff_records.LINES:
        return False
    with observation_scope():
        try:
            # The steps themselves, not the work page's short list of them: that one leaves out the status.
            steps, _ = staff_records.steps_for(actor, work)
        except (PermissionDenied, ValidationError):
            return False
        # can_record stays true for what is already recorded, so only what is still open counts.
        return any(step['can_record'] and step['status'] in turn_pages.OPEN for step in steps)


# --- one piece of work -------------------------------------------------------------------------------------------------------

def _load(work_id):
    return FactoryWork.objects.select_related('case', 'actor', 'source_head', 'background_progress').get(pk=work_id)


def _busy(work):
    return bool(work.lease_until and work.lease_until > timezone.now())


def _tola_about(work):
    return getattr(getattr(work, 'background_progress', None), 'status', None) in ('queued', 'running')


class Halted(Exception):
    """The pass's time is up, or it was told to stop, part way through one work. Nothing is saved for that work."""


def _turns_now(work, halt=lambda: False):
    """({user id: Wanted}, ids of people whose answer could not be read). Reads only."""
    table = words.STEPS.get(work.definition)
    if table is None or work.cancel_requested or work.status in STOPPED:
        return {}, set()
    pages, people, unknown = {}, {}, set()

    def named(who):
        if who not in people:
            people[who] = holders(work, who)
        return people[who]

    def page(user):
        if user.pk not in pages:
            if halt():
                raise Halted
            pages[user.pk] = page_for(user, work.pk)
            if pages[user.pk] is UNKNOWN:
                unknown.add(user.pk)
        found = pages[user.pk]
        return None if found is UNKNOWN else found

    # The station is the same for every reader, so the first of the likely readers who can open the work says which it is.
    first = next((found for user in (u for group in (named(words.PM), named(words.PMO_LEAD), [work.actor]) for u in group)
                  if (found := page(user))), None)
    if first is None:
        tried = set(pages)
        every = (user for step in table.values() if isinstance(step, words.Step) for tier in step.to for who in tier
                 for user in named(who) if user.pk not in tried)
        first = next((found for user in every if (found := page(user))), None)
    if first is None:
        return {}, unknown
    station = first.current
    step = table.get(station)
    if not isinstance(step, words.Step):
        return {}, unknown

    def answer(user):
        """The sentence for this person, or None."""
        found = page(user)
        if found is None or found.current != station:
            return None
        if found.for_you and (step.when is None or step.when(found.row)):
            return found.sentence or step.sentence
        if step.record:
            try:
                if records_for(user, work):
                    return step.record
            except Exception:
                log.exception('Could not read who records for work %s', work.pk)
                unknown.add(user.pk)
        return None

    wanted = {}
    tiers = list(step.to)
    for index, tier in enumerate(tiers):
        users = [user for who in tier for user in named(who)]
        if step.review and index == 0:
            users += [user for role in _review_roles(work) for user in named(role)]
        for user in users:
            if user.pk not in wanted and (sentence := answer(user)):
                wanted[user.pk] = Wanted(station, 'turn', sentence)
        if wanted or unknown:   # the next tier is asked only when we know nobody in this one can act
            return wanted, unknown
    if _tola_about(work):
        # Neither raise nor clear "no PM" or "nobody can review" while a job is about to move the work.
        return wanted, set(WorkTurn.objects.filter(work_id=work.pk, station=station, cleared_at=None)
                           .exclude(kind=WorkTurn.Kind.TURN).values_list('actor_id', flat=True))
    if words.PM in step.to[0] and not named(words.PM) and (step.when is None or step.when(first.row)):
        for user in named(words.PMO_LEAD):
            if page(user):
                wanted[user.pk] = Wanted(station, 'no_pm', words.NO_PM)
    elif step.review and (roles := _review_roles(work)):
        # "Nobody" is said only when nobody may: a page that is not yet offering the review is no proof of that.
        for role in roles:
            for user in {u.pk: u for u in [*named(role), *named(words.PMO_LEAD)]}.values():
                if page(user) and _may_review(user, work, role):
                    return wanted, unknown
        if unknown:
            return wanted, unknown
        for user in named(words.PMO_LEAD):
            if page(user):
                wanted[user.pk] = Wanted(station, 'no_reviewer', words.NO_REVIEWER)
        for user in _users(_org_members(work.case, 'admin', 'lead').union(_org_members(work.case, 'admin', 'member'))):
            wanted[user.pk] = Wanted(station, 'no_reviewer', words.NO_REVIEWER)
    return wanted, unknown


def _came_straight_from(work, station):
    """The person's station just before this one, when no agent worked in between: its holder finished the step before.

    A factory station that asks a person to record a send counts too; a turn on an agent's station follows the agent's work."""
    entry = line_stations.LINES.get(work.definition)
    if entry is None or station == 'returned':
        return None
    inside = words.SUBSTATIONS.get(work.definition, {})
    if station in inside:
        return inside[station]   # the station it belongs to is the step before
    stations = line_stations.stations_of(work, entry[0])
    at = next((n for n, s in enumerate(stations) if s.key == station), None)
    if at is None or stations[at].kind == line_stations.AGENT:
        return None
    steps = words.STEPS[work.definition]
    for before in reversed(stations[:at]):
        if before.kind == line_stations.PERSON and isinstance(steps[before.key], words.Step):
            return before.key
        if before.kind == line_stations.AGENT:
            return None
    return None


def _limit_lock_waits():
    """Nothing here may wait on a row someone else holds: the worker would kill the pass, and then every pass after it."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('lock_timeout', %s, true)", [LOCK_LIMIT])


def _stamp(work_id, at, **fields):
    """Record a check. False when a check that read later than `at` is already saved. Needs no lock on the work itself."""
    WorkTurnCheck.objects.get_or_create(work_id=work_id, defaults={'checked_at': at})
    row = WorkTurnCheck.objects.select_for_update().get(work_id=work_id)
    if row.checked_at > at:
        return False
    WorkTurnCheck.objects.filter(work_id=work_id).update(checked_at=at, failed_at=None, **fields)
    return True


def _hands(work, since, until=None):
    """Who has acted on the project since then, up to `until` if given. The factory's own entries are not a person's step, except
    a correction, which a person makes (it is logged as "factory.…_corrected")."""
    return set(Audit.objects.filter(case=work.case, created_at__gt=since, **({'created_at__lte': until} if until else {}))
               .exclude(Q(action__startswith='factory.') & ~Q(action__endswith='_corrected'))
               .values_list('actor_id', flat=True))


def _did_it_themselves(work, actor_id, since):
    """Did this person finish the step before? Only when theirs is the only hand on the project since that step reached them.
    Anyone else, or no record, means it is news to them."""
    return _hands(work, since) == {actor_id}


def _newer(work, actor_id, since, review, asked_at):
    """Is there something newer here than what this person had at `since`?

    At a review that is any newer version or request, whoever made it. Anywhere else the person may have made the newer source by
    doing their step (saving estimates, acknowledging an issue), so it is news only with somebody else behind it: whoever made it,
    or whoever acted before it was made. The name on the source is not enough: what Tola writes again after a return is saved under
    whoever started the work. What came after it (the worker costing it, a colleague adding a file) is not behind it.
    Tola failing at a report she was asked to write again is news too, whoever asked her."""
    source = work.source_head
    newer_source = bool(source and source.created_at > since)
    if review:
        return newer_source or bool(asked_at and asked_at > since)
    if newer_source and (source.created_by_id != actor_id or _hands(work, since, source.created_at) - {actor_id}):
        return True
    if (work.definition == 'pmo-weekly-report/v1'
            and work.weekly_writing.filter(status='failed', finished_at__gt=since).exists()):
        return True
    # Sent back again after their own correction, before any check had seen the corrected work.
    return ControlledReview.objects.filter(version_id__in=_documents(work), created_at__gt=since).exclude(
        actor_id=actor_id).exclude(verdict='approve').exists()


def _seen_already(actor_id, work, want, review, asked_at):
    """True when the person opened (or never had as New) their last turn of this kind here, and since then the work has been
    nowhere else, nobody else has acted on the project, and there is no newer review, instruction or version of the work."""
    last = WorkTurn.objects.filter(actor_id=actor_id, work_id=work.pk, station=want.station, kind=want.kind).order_by('-round').first()
    if last is None or _newer(work, actor_id, last.arrived_at, review, asked_at):
        return False
    if WorkTurn.objects.filter(work_id=work.pk, arrived_at__gt=last.arrived_at).exclude(station=want.station).exists():
        return False
    if _hands(work, last.arrived_at) - {actor_id}:
        return False
    return last.quiet or AlertRead.objects.filter(actor_id=actor_id, key=turn_key(last.pk)).exists()


def turn_key(turn_id):
    return digest(['work_turn', turn_id])


def update_turns(work_id, *, first_run=False, halt=lambda: False):
    """Bring one work's saved turns up to date. `first_run`: work that was already waiting is saved, but quietly.

    A work the worker is processing right now is left as it is. Never call this while answering a page read."""
    assert_command_allowed()
    read_at = timezone.now()   # a change made while we look is newer than this check, so the next pass sees it
    work = _load(work_id)
    if _busy(work):
        return Result()
    wanted, unknown = _turns_now(work, halt)
    asked_at = _review_asked_at(work) if wanted else None
    steps = words.STEPS.get(work.definition, {})
    now = timezone.now()
    raised = kept = cleared = 0
    with transaction.atomic():
        _limit_lock_waits()
        if not _stamp(work.pk, read_at, **({} if unknown else {'read': True})):
            return Result()   # another worker read this work after we did: its answer stands
        open_turns = list(WorkTurn.objects.select_for_update().filter(work_id=work.pk, cleared_at=None))
        held = {(turn.actor_id, turn.station): turn.arrived_at for turn in open_turns}
        standing = set()
        for turn in open_turns:
            want = wanted.get(turn.actor_id)
            review = getattr(steps.get(turn.station), 'review', False)
            # A turn can stay open from a return to the corrected work, when no pass fell in between. It is a new turn then.
            if (want and (want.station, want.kind) == (turn.station, turn.kind)
                    and not (turn.kind == WorkTurn.Kind.TURN and _newer(work, turn.actor_id, turn.arrived_at, review, asked_at))):
                standing.add(turn.actor_id)
                kept += 1
                if want.sentence != turn.sentence:
                    WorkTurn.objects.filter(pk=turn.pk).update(sentence=want.sentence)
            elif turn.actor_id in unknown:
                standing.add(turn.actor_id)
                kept += 1
            else:
                WorkTurn.objects.filter(pk=turn.pk).update(cleared_at=now)
                cleared += 1
        for actor_id, want in wanted.items():
            if actor_id in standing:
                continue
            last = WorkTurn.objects.filter(actor_id=actor_id, work_id=work.pk, station=want.station).aggregate(Max('round'))
            before = _came_straight_from(work, want.station)
            since = held.get((actor_id, before))
            review = getattr(steps.get(want.station), 'review', False)
            quiet = (first_run or (since is not None and _did_it_themselves(work, actor_id, since))
                     or _seen_already(actor_id, work, want, review, asked_at))
            WorkTurn.objects.create(
                actor_id=actor_id, work_id=work.pk, station=want.station, kind=want.kind, sentence=want.sentence,
                round=(last['round__max'] or 0) + 1, quiet=quiet, arrived_at=read_at)
            raised += 1
    return Result(raised, kept, cleared)


# --- a pass over the works ----------------------------------------------------------------------------------------------------

# The slower check behind the change signals: a cover that starts or ends, a new role, or a step that leaves no record.
FULL_EVERY = timedelta(hours=1)
# A change carries the time it was made, which can be before a check that could not yet see it. Anything this close to the last
# check is looked at again.
MARGIN = timedelta(minutes=1)
# A work that could not be checked comes round again after this, behind everything that changed.
RETRY = timedelta(minutes=5)
LOCK_LIMIT = '5s'
Pass = namedtuple('Pass', 'checked failed left raised kept cleared')


def due(now):
    """[(work id, quiet as already waiting)] to check, most pressing first. One query; asks nobody's page.

    Changed since its last check comes first (never checked, a new status, a new audit entry on its project, a background
    request a decision woke, or a writing request of Tola's that was made or failed, which touches neither the work nor the
    trail), then whatever was checked longest ago once FULL_EVERY has passed. Stopped work is looked at only while someone still
    has an open turn on it. Work that was already waiting at switch-on stays quiet until it has been read."""
    switched_on = WorkTurnCheck.objects.aggregate(at=Min('first_checked_at'))['at'] or now
    latest = Audit.objects.filter(case=OuterRef('case')).order_by('-pk')
    writing = WeeklyWritingRequest.objects.filter(work=OuterRef('pk')).order_by('-pk')
    rows = FactoryWork.objects.filter(definition__in=words.STEPS).exclude(lease_until__gt=now).annotate(
        audited_at=Subquery(latest.values('created_at')[:1]),
        writing_asked_at=Subquery(writing.values('created_at')[:1]),
        writing_failed_at=Subquery(writing.filter(status='failed').values('finished_at')[:1]),
        has_turn=Exists(WorkTurn.objects.filter(work=OuterRef('pk'), cleared_at=None)),
    ).values('pk', 'status', 'cancel_requested', 'updated_at', 'status_changed_at', 'audited_at', 'has_turn',
             'workturncheck__checked_at', 'workturncheck__read', 'workturncheck__failed_at', 'background_progress__updated_at',
             'background_progress__observation', 'writing_asked_at', 'writing_failed_at')
    changed, stale = [], []
    for row in rows.iterator():
        if not row['has_turn'] and (row['cancel_requested'] or row['status'] in STOPPED):
            continue
        checked = row['workturncheck__checked_at']
        quiet = not row['workturncheck__read'] and row['updated_at'] < switched_on
        if checked is None:
            changed.append((_EARLIEST, row['pk'], quiet))
            continue
        failed = row['workturncheck__failed_at']
        if failed:   # never first again: it waits RETRY, then goes behind everything that changed
            if failed <= now - RETRY:
                stale.append((failed, row['pk'], quiet))
            continue
        woken = row['background_progress__updated_at'] if row['background_progress__observation'] == '' else None
        if any(at and at > checked - MARGIN for at in (
                row['updated_at'], row['status_changed_at'], row['audited_at'], row['writing_asked_at'],
                row['writing_failed_at'], woken)):
            changed.append((checked, row['pk'], quiet))
        elif checked <= now - FULL_EVERY:
            stale.append((checked, row['pk'], quiet))
    return [(pk, quiet) for _, pk, quiet in sorted(changed) + sorted(stale)]


def _put_back(work_id):
    """Send a work that could not be checked to the back of the queue. Never ends the pass."""
    try:
        with transaction.atomic():
            _limit_lock_waits()
            now = timezone.now()
            WorkTurnCheck.objects.update_or_create(work_id=work_id, defaults={'failed_at': now},
                                                   create_defaults={'checked_at': now, 'failed_at': now})
    except Exception:
        log.exception('Could not put work %s back', work_id)


def run_pass(seconds, stopped=lambda: False):
    """Check the works that are due until they are done, the time is up or `stopped` says so. The rest wait for the next pass.

    A work that cannot be checked is logged and goes to the back of the queue; it never ends the pass."""
    ends = monotonic() + seconds

    def halt():
        return stopped() or monotonic() >= ends

    waiting = due(timezone.now())
    checked = failed = raised = kept = cleared = 0
    for work_id, already_waiting in waiting:
        if halt():
            break
        try:
            result = update_turns(work_id, first_run=already_waiting, halt=halt)
        except Halted:
            if not checked and not stopped():   # one work used the whole pass: it must not be first every time
                log.warning('Work %s could not be checked within one pass', work_id)
                _put_back(work_id)
            break
        except Exception:
            log.exception('Could not bring the turns of work %s up to date', work_id)
            failed += 1
            _put_back(work_id)
        else:
            raised, kept, cleared = raised + result.raised, kept + result.kept, cleared + result.cleared
        checked += 1
    return Pass(checked, failed, len(waiting) - checked, raised, kept, cleared)

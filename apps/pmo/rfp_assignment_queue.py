"""Bounded, currently authorised discovery of received bids requiring a PM."""

from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import OuterRef, Subquery

from apps.core.services import event, lock_case
from apps.core.models import Case
from apps.core.workbench import active, granted
from apps.identity.models import Grant
from apps.identity.pm_projects import PM_PROJECT_ACTIONS, managed_cases
from apps.identity.services import require
from apps.identity.team_models import StaffMembership
from apps.policy import role_sync
from apps.policy.role_assignments import COMPONENT, eligibility
from apps.policy.services import active_component, reference_values

from . import rfp
from .delivery_models import DeliveryRecord
from .models import RFPCase
from .rfp_models import RFPAssignment, RFPOutcome


PAGE_SIZE = 12
CURSOR_SALT = 'psl.rfp-assignment-queue.v1'
BID_READ_ACTIONS = ('case.read', 'rfp.read')
NOMINEE_ACTIONS = (*BID_READ_ACTIONS, 'rfp.prepare')


class StaleAssignment(ValidationError):
    pass


def assignment_scope(actor, case):
    for action in ('case.read', 'rfp.read', 'rfp.assign'):
        require(actor, case, action)
    assignments = reference_values(active_component(COMPONENT, case))
    matrix = reference_values(active_component('D05.decision_action_matrix', case))[0]
    allowed = set(matrix.get('rfp', {}).get('assignment_roles', []))
    nomination = eligibility(case, assignments, actor.pk, active=actor.is_active)
    roles = sorted(allowed.intersection(nomination['roles'])) if nomination['eligible_role_bundle'] else []
    if not roles:
        raise PermissionDenied('A currently appointed bid assigner is required.')
    return roles, assignments


def assignment_state(bid):
    try:
        assignment = rfp.current_assignment(bid, metadata_only=True)
    except (ValidationError, PermissionDenied):
        return None, False
    if not may_all(assignment.pm, bid.case, BID_READ_ACTIONS):
        return None, True
    return assignment, False


def review_reached(actor, case, bid):
    """Whether the department's review of this bid has reached the department, so that assigning it will be accepted.

    The check the assignment itself makes (`rfp.assign`), tried and undone; a bid with no review in force is ready.
    """
    from apps.workflows.native_stations import receive_advice
    try:
        with transaction.atomic():
            receive_advice('P45', bid.current_intake, actor, case=case)
            transaction.set_rollback(True)
    except (ValidationError, PermissionDenied):
        return False
    return True


def bids():
    return RFPCase.objects.filter(current_intake__isnull=False, rfpdisposition__isnull=True).select_related(
        'case', 'current_intake').defer('current_intake__note')


def page(actor, cursor=None, *, page_size=PAGE_SIZE):
    active(actor)
    if type(page_size) is not int or not 1 <= page_size <= PAGE_SIZE:
        raise ValidationError('Choose a bounded page of bids.')
    query = bids().filter(case__in=granted(actor, ('rfp.read', 'rfp.assign')))
    if cursor:
        try:
            if not isinstance(cursor, str) or len(cursor) > 1024:
                raise ValueError
            claim = signing.loads(cursor, salt=CURSOR_SALT, max_age=3600)
            if (set(claim) != {'actor', 'before'} or claim['actor'] != actor.pk
                    or type(claim['before']) is not int or claim['before'] < 1):
                raise ValueError
        except (signing.BadSignature, ValueError, TypeError):
            raise ValidationError('This page link is invalid or expired. Open the first page again.') from None
        query = query.filter(pk__lt=claim['before'])

    window = list(query.order_by('-pk')[:page_size + 1])
    rows = []
    for bid in window[:page_size]:
        try:
            assignment_scope(actor, bid.case)
        except (PermissionDenied, ValidationError):
            continue
        assignment, owner_access_required = assignment_state(bid)
        if assignment is None:
            bid.owner_access_required = owner_access_required
            rows.append(bid)
    next_cursor = (signing.dumps({'actor': actor.pk, 'before': window[page_size - 1].pk}, salt=CURSOR_SALT)
                   if len(window) > page_size else None)
    return {'rows': rows, 'next_cursor': next_cursor, 'checked': min(len(window), page_size)}


def may_all(person, case, actions):
    """The shared permission check (stored grants and staff roles alike), as the assignment itself checks it."""
    try:
        for action in actions:
            require(person, case, action)
    except PermissionDenied:
        return False
    return True


def pmo_staff(case):
    """The organisation's current PMO staff (members and the PMO Lead), active accounts only: who may be PM."""
    return StaffMembership.objects.filter(role='pmo-lead', mode__in=('member', 'lead'), active=True,
                                          user__is_active=True, case__kind='project', case__tenant=case.tenant,
                                          case__synthetic=case.synthetic)


def nominees(case, records):
    """The people the PMO Lead may assign this bid to (5 Dec 2026): the organisation's PMO staff, and anyone Who does
    what already names PM here who may work on it. The assignment names a PMO staff member PM and gives them the
    project's PM access (`give_pm_access`). Independence checks are unchanged."""
    named = {record['user_id'] for record in records if record['role'] == 'PM'}
    staff = set(pmo_staff(case).values_list('user_id', flat=True))
    people = get_user_model().objects.filter(pk__in=named | staff, is_active=True).only(
        'username', 'first_name', 'last_name', 'is_active')
    return [person for person in people.order_by('first_name', 'last_name', 'username')
            if (person.pk not in named or eligibility(case, records, person.pk, active=True)['eligible_role_bundle'])
            and (person.pk in staff or may_all(person, case, NOMINEE_ACTIONS))]


def open_projects(case, people):
    """How many open projects each person is now the accountable PM of, by user id (7 Dec 2026).

    Received bids whose current assignment names them and that are not yet decided, plus the projects whose current
    role assignment names them PM (`pm_projects.managed_cases`), less lost bids and projects with a recorded closure.
    One project is counted once. A person whose projects cannot be read has None: show no number, never 0."""
    here = Case.objects.filter(tenant=case.tenant, synthetic=case.synthetic)
    newest = RFPAssignment.objects.filter(intake=OuterRef('current_intake')).order_by('-pk').values('pm_id')[:1]
    decided = RFPOutcome.objects.filter(result__in=('won', 'lost')).values('submission__response__rfp_id')
    ended = set(DeliveryRecord.objects.filter(kind='closure', dossier__case__in=here).values_list('dossier__case_id', flat=True))
    ended |= set(RFPOutcome.objects.filter(result='lost', submission__response__rfp__case__in=here)
                 .values_list('submission__response__rfp__case_id', flat=True))
    held = dict.fromkeys((person.pk for person in people), None)
    open_cases = {pk: set() for pk in held}
    for case_id, pm_id in (bids().filter(case__in=here).exclude(pk__in=decided).annotate(pm=Subquery(newest))
                           .filter(pm__in=open_cases).values_list('case_id', 'pm')):
        open_cases[pm_id].add(case_id)
    for person in people:
        try:
            named = set(here.filter(pk__in=managed_cases(person)).values_list('pk', flat=True))
        except Exception:
            continue
        held[person.pk] = len(((open_cases[person.pk]) | named) - ended)
    return held


def give_pm_access(actor, case, person, intake_id):
    """Store the PM's project grants (`pm_projects.PM_PROJECT_ACTIONS`) because the PMO Lead assigned them this bid."""
    held = dict(Grant.objects.select_for_update().filter(case=case, user=person, action__in=PM_PROJECT_ACTIONS)
                .values_list('action', 'active'))
    missing = sorted(PM_PROJECT_ACTIONS - set(held))
    restored = sorted(action for action, on in held.items() if not on)
    Grant.objects.bulk_create([Grant(case=case, user=person, action=action) for action in missing])
    Grant.objects.filter(case=case, user=person, action__in=restored).update(active=True)
    if missing or restored:
        event(actor, case, 'rfp.pm_access_given', pm=person.pk, intake=intake_id, actions=sorted([*missing, *restored]),
              reason='The PMO Lead assigned this received bid to them as project manager.')
    person.__dict__.pop('_pm_projects', None)


def start_bid_work(assigner, pm, case, bid):
    """5 Dec 2026: assigning the bid starts its first pre-sale line (costing, commercial/v1) as its PM, so it is in their
    My work (Needs me); the assigner is recorded as who caused it. With no commercial inputs yet the line starts into its
    first waiting station. A line already on the project is kept, never started twice. If the PM may not start it, the
    assignment stands and the refusal is recorded, so the work can be started later (`start_assigned_bid_work`)."""
    from adapters.commercial_intake import FIELDS
    from apps.pmo import commercial_intake
    from apps.workflows import factory_commercial, factory_progress
    from apps.workflows.models import FactoryWork

    line = factory_commercial.DEFINITION
    if FactoryWork.objects.filter(case=case, definition=line).exists():
        return None
    try:
        with transaction.atomic():
            head = commercial_intake.latest(case)
            if head is None:
                # PSL's way of working: the first, otherwise empty inputs select the project's PSL SOW template, so the
                # work opens at the Costing line's Scope station. Without that template the line starts as before.
                template = commercial_intake.psl_template(case)
                head = commercial_intake.capture(pm, case.pk, {**dict.fromkeys(FIELDS), 'template_id': template.pk if template else None}, None)
            case.refresh_from_db(fields=['revision'])
            work = factory_commercial.start(pm, case.pk, f'bid-work:{bid.pk}', head.pk, bid.reference)
            # Ask for background progress as the intake does, so the line moves through Scope, Estimates and Costing
            # by itself; a refusal keeps the assignment and is recorded.
            try:
                factory_progress.set_progress(pm, work.pk, work.revision, True, initial=True)
            except (PermissionDenied, ValidationError) as exc:
                event(assigner, case, 'rfp.bid_work_progress_held', work=work.pk, pm=pm.pk, intake=bid.current_intake_id,
                      reason='; '.join(getattr(exc, 'messages', None) or [str(exc)])[:300])
    except (PermissionDenied, ValidationError) as exc:
        event(assigner, case, 'rfp.bid_work_not_started', pm=pm.pk, intake=bid.current_intake_id,
              reason='; '.join(getattr(exc, 'messages', None) or [str(exc)])[:300])
        return None
    event(assigner, case, 'rfp.bid_work_started', work=work.pk, pm=pm.pk, intake=bid.current_intake_id,
          reason='The PMO Lead assigned this received bid, which starts its scope, estimates and costing work for the PM.')
    return work


@transaction.atomic
def assign(actor, case_id, intake_id, candidate, role, reason, expected):
    if type(expected) is not int or expected < 1 or type(intake_id) is not int or intake_id < 1:
        raise ValidationError('Choose the current received bid.')
    case = lock_case(actor, case_id, 'rfp.assign')
    assignment_scope(actor, case)
    bid = bids().filter(case=case, current_intake_id=intake_id).first()
    if case.revision != expected or bid is None or assignment_state(bid)[0] is not None:
        raise StaleAssignment('The received bid or its current assignment changed. Open it again.')
    # The assignment's evidence is the bid's own received document.
    evidence_id = bid.current_intake.evidence_id
    candidate = get_user_model().objects.select_for_update().filter(pk=candidate.pk, is_active=True).first()
    if candidate is None:
        raise PermissionDenied('Choose a project manager with an active account.')
    # Only this assignment, by the appointed PMO Lead, of current PMO staff names them PM and gives them access.
    if pmo_staff(case).filter(user=candidate).exists():
        role_sync.name_pm(actor, case, candidate, {'intake': intake_id, 'assignment_evidence': evidence_id})
        give_pm_access(actor, case, candidate, intake_id)
        case.refresh_from_db(fields=['revision'])
    for action in NOMINEE_ACTIONS:
        require(candidate, case, action)
    result = rfp.assign(actor, case.pk, candidate, role, evidence_id, reason, case.revision)
    start_bid_work(actor, candidate, case, bid)
    return result

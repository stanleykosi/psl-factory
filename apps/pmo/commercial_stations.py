"""The Costing line's stations in PSL's way of working (design engineer, 5 Dec 2026).

The Costing and commercial submission line runs, in order:

1. Scope: the deliverables (design and development), core functional modules and what is out of scope. Tola proposes
   them from the received bid document and the requirements, cited; the PM confirms or edits. Versioned on the project.
2. Estimates: Tola proposes the people and days each per role of PSL's rate card, with a reason per row, and the running
   costs the scope clearly needs; the PM (or the team lead the PM asks) adjusts and confirms. Total days = people x days
   each. The confirmation (who, when) is the record; no proof upload is asked (an older estimate keeps its proof). Then the milestones by week (Tola may propose them from the estimates).
   Confirming the estimates writes the costing inputs and links them to the line's
   commercial inputs, so the existing calculation (ACT08) reads the days per role from here.
3. Costing: the existing calculation, unchanged.
4. Commercial proposal: the price and the billing split (stage, percentage, when it is billed; exactly 100%). The split
   is fixed once anyone decides on the proposal, so the approvals approve it with the price.
5. Approval: the existing approval chain, unchanged.
6. Bid outcome: a project with a bid waits until the bid is won.
7. SOW: Tola drafts the cover brief, overview and objectives from the bid document and the scope; the PM checks and saves
   them; the SOW is then drafted in PSL's layout from stations 1 to 5 (apps/pmo/sow_document.py).

These stations apply when the line's commercial inputs select PSL's SOW template (PSL's layout); a line with another SOW
template keeps the earlier behaviour. A new scope version sends the line back to the estimates and so to a new
calculation and a new proposal: approvals of the old price do not carry over.
"""
import json
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.services import add_evidence, bump, event, lock_case
from apps.documents.contracts import digest
from apps.identity.services import require
from apps.policy.services import decision_authority

from .sow_models import BillingSplit, ProjectEstimates, ProjectScope, SowNarrative

LIMITS = {'brief': 300, 'overview': 3000, 'title': 120, 'description': 400, 'item': 160}
COUNTS = {'objectives': (1, 6), 'design_deliverables': (0, 6), 'development_deliverables': (0, 6), 'modules': (1, 8),
          'milestones': (0, 14), 'billing_stages': (1, 6), 'out_of_scope': (1, 14), 'roles': (1, 20)}
MAX_WEEKS = 52
PERCENT = re.compile(r'^\d{1,3}(\.\d{1,2})?$')
DAYS = re.compile(r'^\d{1,4}(\.\d{1,3})?$')
MONEY = re.compile(r'^\d{1,15}(\.\d{1,2})?$')


# Checking what people enter.

def _clean(value, limit, what):
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f'Enter {what}.')
    text = ' '.join(value.split()) if limit <= LIMITS['description'] else value.strip()
    if len(text) > limit:
        raise ValidationError(f'Keep {what} to {limit} characters or fewer.')
    return text


def _list(value, key, what):
    low, high = COUNTS[key]
    items = value.get(key) or []
    if not isinstance(items, list):
        raise ValidationError(f'Enter {what} as a list.')
    if len(items) < low:
        raise ValidationError(f'Add at least {low} {what}.' if low > 1 else f'Add {what}.')
    if len(items) > high:
        raise ValidationError(f'Keep {what} to {high} or fewer.')
    return items


def _titled(value, key, what):
    rows = []
    for index, row in enumerate(_list(value, key, what), 1):
        if not isinstance(row, dict):
            raise ValidationError(f'{what.capitalize()} {index}: enter a title and a description.')
        rows.append({'title': _clean(row.get('title'), LIMITS['title'], f'a title for {what} {index}'),
                     'description': _clean(row.get('description'), LIMITS['description'], f'a description for {what} {index}')})
    return rows


def _sources(value):
    ids = value.get('source_ids') or []
    if not isinstance(ids, list) or len(ids) > 20 or any(type(pk) is not int or pk < 1 for pk in ids):
        raise ValidationError('Cite at most 20 project records.')
    return sorted(set(ids))


def _number_text(number):
    return format(number.normalize(), 'f') if number == number.to_integral() else format(number, 'f')


def checked_scope(value):
    if not isinstance(value, dict):
        raise ValidationError('Enter the scope.')
    out = {'design_deliverables': _titled(value, 'design_deliverables', 'design deliverables'),
           'development_deliverables': _titled(value, 'development_deliverables', 'development deliverables'),
           'modules': _titled(value, 'modules', 'core functional modules'),
           'out_of_scope': [_clean(item, LIMITS['item'], f'out-of-scope item {i}')
                            for i, item in enumerate(_list(value, 'out_of_scope', 'out-of-scope items'), 1)],
           'source_ids': _sources(value), 'drafted_by_agent': value.get('drafted_by_agent') is True}
    if not out['design_deliverables'] and not out['development_deliverables']:
        raise ValidationError('Add at least one design or development deliverable.')
    return out


def checked_milestones(milestones):
    rows = []
    for index, row in enumerate(milestones, 1):
        if not isinstance(row, dict):
            raise ValidationError(f'Milestone {index}: enter a name and its start and end weeks.')
        name = _clean(row.get('name'), LIMITS['item'], f'a name for milestone {index}')
        start, end = row.get('start_week'), row.get('end_week')
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= MAX_WEEKS:
            raise ValidationError(f'{name}: enter a start week and an end week from 1 to {MAX_WEEKS}, the end not before the start.')
        rows.append({'name': name, 'start_week': start, 'end_week': end})
    return rows


# The costing rule's three prices the PM chooses from on the Price & billing split station (proposal_discount.BANDS).
PRICE_LEVELS = ('standard', 'baseline', 'floor')
LEVEL_NAMES = {'standard': 'Standard', 'baseline': 'Baseline', 'floor': 'Floor'}


def percent(value):
    text = value.strip() if isinstance(value, str) else ''
    if not PERCENT.fullmatch(text):
        raise ValidationError('Enter each billing percentage as a number such as 30 or 12.5.')
    number = Decimal(text)
    if not 0 < number <= 100:
        raise ValidationError('Each billing percentage must be more than 0 and at most 100.')
    return number


def checked_split(value):
    if not isinstance(value, dict):
        raise ValidationError('Enter the billing split.')
    rows, total = [], Decimal(0)
    for index, row in enumerate(_list(value, 'billing_stages', 'billing stages'), 1):
        if not isinstance(row, dict):
            raise ValidationError(f'Billing stage {index}: enter a name, a percentage and when it is billed.')
        share = percent(row.get('percent'))
        total += share
        rows.append({'name': _clean(row.get('name'), LIMITS['item'], f'a name for billing stage {index}'),
                     'percent': _number_text(share),
                     'trigger': _clean(row.get('trigger'), LIMITS['item'], f'when billing stage {index} is billed')})
    if total != 100:
        raise ValidationError(f'The billing stages add up to {_number_text(total)}%; they must add up to exactly 100%.')
    # 7 Dec 2026 (STATION-f-price, "Price · choose one"): the price level the split is billed on; a split saved before it is Standard
    level = value.get('price_level', 'standard')
    if level not in PRICE_LEVELS:
        raise ValidationError('Choose the price: Standard, Baseline or Floor.')
    return {'billing_stages': rows, 'price_level': level}


def checked_narrative(value):
    if not isinstance(value, dict):
        raise ValidationError('Enter the SOW overview.')
    return {'brief': _clean(value.get('brief'), LIMITS['brief'], 'a one-line brief for the cover'),
            'overview': _clean(value.get('overview'), LIMITS['overview'], 'the project overview'),
            'objectives': _titled(value, 'objectives', 'project objectives'),
            'source_ids': _sources(value), 'drafted_by_agent': value.get('drafted_by_agent') is True}


# The costing rule's roles (PSL's rate card).

def card(case, actor=None):
    """Read the role choices, rate card and exact costing rule for this project."""
    from . import costing
    from .project_rates import card_roles
    try:
        _, rule, _, _ = costing.configured(case, actor)
    except (ValidationError, PermissionDenied):
        raise ValidationError('Set up the costing rule first; the estimates are days per role of PSL’s rate card.') from None
    roles, value = card_roles(rule)
    if value is None:
        raise ValidationError('The estimates need the costing rule built from PSL’s rate card (Setup → Costing rule).')
    return [(key, name) for key, name, _ in roles], value, rule


PEOPLE_MOST = 200
CONFIRMATION = ('confirmed_by', 'confirmed_at')


def role_rows(payload):
    """The estimate's role rows as people x days each (an estimate saved as days only reads as one person for those days)."""
    rows = []
    for row in payload['roles']:
        if 'days_each' not in row:
            row = dict(row, people=1, days_each=row['days'], total_days=row['days'], reason='', proposed_by='person')
        # internal records need no proof upload (6 Dec): the confirming person and time are the record; an older row keeps its proof
        rows.append({'proof_evidence_id': None, 'rfp_contribution_id': None, 'source_party': None, **{k: v for k, v in row.items() if k != 'days'}})
    return rows


# 7 Dec 2026: a card of daily rates has no working days a month, so the hint assumes a week of 5 working days, as the
# Estimates board says ("a week is 5 working days"). An assumption for planning, not a rule; PSL to confirm.
ASSUMED_WEEK_DAYS = 5


def indicative_weeks(payload, working_days):
    """A planning hint, not a rule: the longest role's days each, in whole weeks (a week is a quarter of the card's working
    days a month, or the assumed 5 working days for a card of daily rates, `working_days` None)."""
    longest = max((Decimal(row['days_each']) for row in role_rows(payload)), default=Decimal(0))
    week = Decimal(working_days) / 4 if working_days else Decimal(ASSUMED_WEEK_DAYS)
    return int((longest / week).to_integral_value(rounding='ROUND_CEILING')) if longest else None


def checked_estimates(case, value, actor):
    from .rate_card import running_lines
    if not isinstance(value, dict):
        raise ValidationError('Enter the estimates.')
    roles, rate_card, rule = card(case, actor)
    names = dict(roles)
    rows, seen = [], set()
    for index, row in enumerate(_list(value, 'roles', 'roles with people and days'), 1):
        if not isinstance(row, dict) or row.get('role_key') not in names or row['role_key'] in seen:
            raise ValidationError(f'Estimate {index}: choose a role of the rate card, once.')
        key = row['role_key']
        seen.add(key)
        people = row.get('people')
        if type(people) is not int or not 1 <= people <= PEOPLE_MOST:
            raise ValidationError(f'{names[key]}: enter the number of people as a whole number from 1.')
        days = row.get('days_each')
        if not isinstance(days, str) or not DAYS.fullmatch(days.strip()) or Decimal(days) <= 0:
            raise ValidationError(f'{names[key]}: enter the days each as a number above 0, such as 20 or 12.5.')
        each = Decimal(days.strip())
        reason = row.get('reason') or ''
        if not isinstance(reason, str) or len(' '.join(reason.split())) > LIMITS['item']:
            raise ValidationError(f'{names[key]}: keep the reason to {LIMITS["item"]} characters or fewer.')
        proposed = row.get('proposed_by') or 'person'
        if proposed not in ('tola', 'person'):
            raise ValidationError(f'{names[key]}: say whether Tola or a person proposed the row.')
        rows.append({'role_key': key, 'role': names[key], 'people': people, 'days_each': _number_text(each),
                     'total_days': _number_text(each * people), 'reason': ' '.join(reason.split()), 'proposed_by': proposed})
    running = {}
    given = value.get('running_costs') or {}
    if not isinstance(given, dict):
        raise ValidationError('Enter the running costs.')
    active_running = running_lines(rate_card, rule=rule.payload)
    active_keys = {key for key, _ in active_running}
    for key, label in active_running:
        amount = given.get(key)
        if not isinstance(amount, str) or not amount.strip():
            raise ValidationError(f'{label}: enter 0 if there is none.')    # unknown is never zero
        if not MONEY.fullmatch(amount.strip()):
            raise ValidationError(f'{label}: enter an amount such as 0 or 250000.')
        running[key] = _number_text(Decimal(amount.strip()))
    for extra_key, extra_val in given.items():
        if extra_key not in active_keys and isinstance(extra_val, str) and extra_val.strip():
            if MONEY.fullmatch(extra_val.strip()) and Decimal(extra_val.strip()) > 0:
                raise ValidationError(f'The active costing rule does not include running cost "{extra_key}". Update the costing rule first.')
    return {'roles': rows, 'running_costs': running,
            'milestones': checked_milestones(_list(value, 'milestones', 'milestones')),
            'milestones_drafted_by_agent': value.get('milestones_drafted_by_agent') is True}


# Reading the records.

def _latest(model, **where):
    return model.objects.filter(successor__isnull=True, **where).select_related('actor').order_by('-pk').first()


def current_scope(case):
    return _latest(ProjectScope, case=case)


def current_estimates(case):
    return _latest(ProjectEstimates, case=case)


def current_split(revision):
    return _latest(BillingSplit, revision=revision) if revision else None


def current_narrative(revision):
    return _latest(SowNarrative, revision=revision) if revision else None


def psl_line(case, data):
    """True when the line's commercial inputs select PSL's SOW template (PSL's way of working)."""
    from apps.documents.models import Template
    from .sow_document import LAYOUT
    return bool(data and data.get('template_id') and
                Template.objects.filter(case=case, pk=data['template_id'], definition__layout=LAYOUT).exists())


def no_template_note(case):
    """Said in the work's waiting text when the project has no PSL SOW template (so the work does not open at Scope)."""
    from .commercial_intake import psl_template
    return '' if psl_template(case) else ' (this project has no PSL SOW template, so the work does not open at Scope)'


def bid_state(case):
    """'none' (no bid), 'won', 'lost' or 'open' for the project's bid."""
    from .models import RFPCase, RFPDisposition
    if not RFPCase.objects.filter(case=case).exists():
        return 'none'
    row = RFPDisposition.objects.filter(rfp__case=case).order_by('-pk').first()
    if row is None:
        return 'open'
    return 'won' if row.kind == 'route_a' else 'lost'


# Where the line stands, station by station (6 Dec 2026): what the work page shows as PSL's stations.

STATIONS = [('scope', 'Scope'), ('estimates', 'Estimates'), ('costing', 'Costing'), ('split', 'Price & billing split'),
            ('approvals', 'Approvals'), ('bid', 'Bid outcome'), ('sow', 'SOW'), ('review', 'SOW review'), ('signs', 'Client signs')]
# 6 Dec 2026: the SOW review is its own station, as the line's board draws it (LINE-commercial: "Review the SOW", PMO Lead). It is the
# controlled-document review the line already waits for (factory_commercial.eligible: validate_review of the exact SOW version).
SOW_REVIEWER = 'PMO Lead'


def _reviewed(case, version):
    from apps.documents.controlled import validate_review
    try:
        return validate_review(case, version) is not None
    except (ValidationError, PermissionDenied):
        return False


def _approved(revision):
    from . import commercial
    try:
        commercial.valid_approvals(revision, discount_hold=False)
    except (ValidationError, PermissionDenied):
        return False
    return True


def changes_asked(revision, version):
    """The client's request for changes to this exact delivered SOW version (its latest response), or None (8 Dec 2026).

    The SOW goes back to Tola with the client's notes: the PM redrafts the overview, and the new version needs its own review,
    delivery and client response. A response to an earlier version, or any later one, ends the request.
    """
    if revision is None or version is None:
        return None
    last = revision.responses.select_related('receipt__publication', 'sent', 'actor').order_by('-pk').first()
    if last is not None and last.kind == 'feedback' and last.document_version.pk == version.pk:
        return last
    return None


def client_signed(revision):
    return revision is not None and revision.responses.filter(kind='signed').exists()


def progress(case, data, revision, version):
    """The stations in order, each 'done', 'current' or 'todo', and the current key (None: all done).

    The first station not done is the current one; a later station never shows done before it (a new scope sends the line
    back to the estimates, so the old proposal's records do not count). The bid outcome is a station of the RFP path only.
    A lost bid stays at the bid outcome, a closed line shows where it closed.
    """
    scope, estimates = current_scope(case), current_estimates(case)
    asked = changes_asked(revision, version)   # 8 Dec 2026: the client asked for changes, so the SOW and its review are open again
    done = {
        'scope': scope is not None,
        'estimates': bool(scope and estimates and estimates.scope_id == scope.pk and estimates.payload['milestones']
                          and data.get('inputs') == estimates.inputs_id),
        'costing': revision is not None,
        'split': revision is not None and current_split(revision) is not None,
        'approvals': revision is not None and _approved(revision),
        'bid': bid_state(case) == 'won',
        'sow': version is not None and asked is None,
        'review': version is not None and asked is None and _reviewed(case, version),
        'signs': client_signed(revision),
    }
    keys = [(k, label) for k, label in STATIONS if k != 'bid' or bid_state(case) != 'none']
    current, rows = None, []
    for key, label in keys:
        if current is None and not done[key]:
            current = key
        rows.append({'key': key, 'label': label, 'status': 'done' if done[key] and current is None else 'current' if key == current else 'todo'})
    return rows, current


# What the line waits for, in words (None: go on).

def before_costing(work, data):
    """Stations 1 and 2, before the calculation."""
    if not psl_line(work.case, data):
        return None
    scope = current_scope(work.case)
    if scope is None:
        return ('Scope: waiting for the PM to confirm the deliverables, core modules and what is out of scope '
                '(Tola can propose them from the bid and the requirements).')
    estimates = current_estimates(work.case)
    if estimates is None or estimates.scope_id != scope.pk:
        return ('Estimates: waiting for the PM to ask Tola to propose the estimate, adjust people and days, then confirm it'
                + (' for the changed scope.' if estimates else '.'))
    if not estimates.payload['milestones']:
        return 'Estimates: waiting for the milestones with their start and end weeks (Tola can propose them from the estimates).'
    if data.get('inputs') != estimates.inputs_id:
        return 'Estimates: the costing inputs differ from the confirmed estimates; confirm the estimates again.'
    return None


def before_proposal(work, data, revision):
    """Station 6 for a project answering an RFP, around its bid response.

    The proposal, its billing split and its approvals come first (approve the price first, 5 Dec 2026). The bid response
    is then prepared on the RFP response line with that approved price; while it is out the line waits for the outcome.
    """
    if not psl_line(work.case, data):
        return None
    state = bid_state(work.case)
    if state == 'none':
        return None
    if state == 'lost':
        return 'The bid was lost, so no SOW is prepared.'
    current = _current_id(work.case)
    if revision is None or current == revision.pk:
        return None
    if state == 'open':
        return 'Bid outcome: the bid response was prepared with the approved price; waiting for the outcome.'
    return ('The bid was won, but the price sent in the bid differs from the approved proposal. Re-price the line '
            '(scope or estimates) so the new proposal is approved, then record the agreed price with the client.')


def before_approval(work, data, revision):
    """Station 4: the billing split on the proposal before its approvals."""
    if not psl_line(work.case, data) or current_split(revision) is not None:
        return None
    if revision.decisions.exists():
        return ('This proposal has decisions but no billing split, so its SOW cannot be prepared. Record a new scope or '
                'estimate to prepare a revised proposal with its billing split.')
    return 'Commercial proposal: waiting for the PM to propose the billing split (stages adding up to 100%) before the approvals.'


def before_sow(work, data, revision):
    """Stations 6 and 7, after the approvals."""
    if not psl_line(work.case, data):
        return None
    state = bid_state(work.case)
    if state == 'open':
        return ('Bid response: prepare the bid price from the approved proposal and send the bid response on the RFP '
                'response line; the SOW is prepared once the bid is won.')
    if state == 'lost':
        return 'The bid was lost, so no SOW is prepared.'
    if current_narrative(revision) is None:
        return 'SOW: waiting for the PM to check and save the overview and objectives (Tola drafts them from the bid and the scope).'
    from .sow_document import blockers
    found = blockers(work.case, revision)
    return ('SOW details needed: ' + ' '.join(found)) if found else None


def before_redraft(work, revision, version):
    """8 Dec 2026: after the client asked for changes, the line waits for the PM's saved overview (a new one), then drafts the new version."""
    from .sow_document import blockers, for_version
    narrative, bound = current_narrative(revision), for_version(version)
    if narrative is None or bound is None or narrative.pk == bound.narrative_id:
        return ('SOW: the client asked for changes; waiting for the PM to ask Tola to redraft the overview and objectives with the '
                'client’s notes, then check and save them.')
    found = blockers(work.case, revision)
    return ('SOW details needed: ' + ' '.join(found)) if found else None


def reopen_for_changes(case):
    """The client asked for changes: a verified Costing work is open again and its background request is queued (8 Dec 2026).

    The worker re-reads every authority itself; nothing here grants any. A paused request stays paused.
    """
    from apps.workflows import factory_commercial
    from apps.workflows.models import FactoryProgress, FactoryWork
    now = timezone.now()
    for work in FactoryWork.objects.select_for_update().filter(case=case, definition=factory_commercial.DEFINITION, status='verified',
                                                                cancel_requested=False):
        work.status, work.finding, work.observation_hash = 'ready', '', ''
        work.revision += 1
        work.save(update_fields=['status', 'finding', 'observation_hash', 'revision'])
        event(work.actor, case, 'factory.reopened_for_client_changes', work=work.pk)
        FactoryProgress.objects.filter(work=work).exclude(status__in=('queued', 'running', 'waiting', 'paused')).update(
            status='queued', token=None, observation='', available_at=now, updated_at=now)


# Recording (the PM).

def _pm(actor, case):
    require(actor, case, 'evidence.add')
    return decision_authority(actor, case, 'PM')


def _cited(case, ids):
    found = list(public_evidence(Evidence.objects.filter(case=case, pk__in=ids)).values_list('pk', flat=True))
    if len(found) != len(ids):
        raise ValidationError('Cite only this project’s readable records.')


def _append(model, actor, case, where, payload, operation_key, expected, predecessor_id, label):
    old = model.objects.filter(operation_key=operation_key).first()
    if old:
        if (old.actor_id, old.payload, old.predecessor_id) != (actor.pk, payload, predecessor_id):
            raise ValidationError(f'IDEMPOTENCY_CONFLICT: this request was already used for a different {label}.')
        return old, False
    if case.revision != expected:
        raise ValidationError('Stale revision; refresh before retrying')
    in_force = _latest(model, **where)
    if (in_force.pk if in_force else None) != predecessor_id:
        raise ValidationError(f'STALE_VERSION: the {label} changed; refresh and try again.')
    if in_force is not None and in_force.payload == payload:
        return in_force, False
    return model(**where, payload=payload, sha256=digest(payload), operation_key=operation_key, actor=actor,
                 predecessor=in_force), True


def wake_line(case):
    """The PM's confirmed scope or estimates are native decisions a waiting background request is watching for."""
    from apps.workflows import factory_commercial, factory_progress
    from apps.workflows.models import FactoryWork
    for pk in FactoryWork.objects.filter(case=case, definition=factory_commercial.DEFINITION).values_list('pk', flat=True):
        factory_progress.wake_waiting(pk)


@transaction.atomic
def record_scope(actor, case_id, value, operation_key, expected, predecessor_id=None):
    case = lock_case(actor, case_id, 'commercial.prepare')
    payload = checked_scope(value)
    _pm(actor, case)
    _cited(case, payload['source_ids'])
    row, new = _append(ProjectScope, actor, case, {'case': case}, payload, operation_key, expected, predecessor_id, 'scope')
    if not new:
        return row
    row.evidence = add_evidence(actor, case.pk, 'project_scope', json.dumps({'scope': payload}, sort_keys=True), 'psl-scope/v1')
    row.save()
    event(actor, case, 'commercial.scope_recorded', scope=row.pk, replaces=row.predecessor_id, drafted_by_agent=payload['drafted_by_agent'])
    case.refresh_from_db(fields=['revision'])
    bump(case)
    wake_line(case)
    return row


@transaction.atomic
def record_estimates(actor, case_id, value, operation_key, expected, predecessor_id=None):
    """The PM records the team leads' estimates; the costing inputs and the line's commercial inputs follow them."""
    from . import commercial_intake as intake
    from .rate_card import inputs_for

    case = lock_case(actor, case_id, 'commercial.prepare')
    scope = current_scope(case)
    if scope is None:
        raise ValidationError('Confirm the scope first; the estimates are for a scope version.')
    payload = checked_estimates(case, value, actor)
    _pm(actor, case)
    old = ProjectEstimates.objects.filter(operation_key=operation_key).first()
    if old:
        said = {k: v for k, v in old.payload.items() if k not in CONFIRMATION}
        if (old.actor_id, said, old.predecessor_id) != (actor.pk, payload, predecessor_id):
            raise ValidationError('IDEMPOTENCY_CONFLICT: this request was already used for different estimates.')
        return old
    if case.revision != expected:
        raise ValidationError('Stale revision; refresh before retrying')
    in_force = current_estimates(case)
    if (in_force.pk if in_force else None) != predecessor_id:
        raise ValidationError('STALE_VERSION: the estimates changed; refresh and try again.')
    head = intake.latest(case)
    if head is None:
        raise ValidationError('Start the Costing line first; the estimates feed its commercial inputs.')
    def costed(value):
        return [(r['role_key'], r['total_days']) for r in role_rows(value)], value['running_costs']
    same = in_force is not None and in_force.scope_id == scope.pk and costed(in_force.payload) == costed(payload)
    if same:
        # Only the milestones changed: the costing inputs (and so the price and its approvals) stay as they are.
        inputs = in_force.inputs
    else:
        # New days, running costs or scope: new costing inputs, so a new calculation and a new proposal to approve.
        _, rate_card, rule = card(case, actor)
        rows = inputs_for(rate_card, {r['role_key']: r['total_days'] for r in payload['roles']}, payload['running_costs'],
                          rule=rule.payload)
        inputs = add_evidence(actor, case.pk, 'p14_inputs', json.dumps(rows, separators=(',', ':')), 'psl-estimates/v1')
    # Confirming records who agreed the numbers and when: that is the proof of the estimate.
    payload = dict(payload, confirmed_by=(actor.get_full_name() or actor.username).strip(), confirmed_at=timezone.now().isoformat())
    proof = add_evidence(actor, case.pk, 'project_estimates', json.dumps({'estimates': payload, 'scope': scope.pk}, sort_keys=True),
                         'psl-estimates/v1')
    row = ProjectEstimates.objects.create(case=case, scope=scope, evidence=proof, inputs=inputs, payload=payload,
                                          sha256=digest(payload), operation_key=operation_key, actor=actor, predecessor=in_force)
    sources = intake.read(actor, case, head)
    linked = estimate_sources(actor, case, row, sources, refresh=not same) if psl_line(case, sources) else {}
    if psl_line(case, sources):
        linked.update(bid_sources_for(actor, case, row, sources, refresh=not same))
    if not same or linked:
        case.refresh_from_db(fields=['revision'])
        from .commercial_models import CommercialCase
        # The proposal in force is the predecessor of the re-priced one (a changed scope prepares a revised proposal).
        current = CommercialCase.objects.filter(case=case).values_list('current_id', flat=True).first()
        intake.capture(actor, case.pk, dict(sources, inputs=inputs.pk, predecessor_id=current, **linked), head.pk, case.revision)
    event(actor, case, 'commercial.estimates_recorded', estimates=row.pk, scope=scope.pk, inputs=inputs.pk, replaces=row.predecessor_id)
    case.refresh_from_db(fields=['revision'])
    bump(case)
    wake_line(case)
    return row


# 7 Dec 2026 (engineering proposal, BUILD-DECISIONS D-226): the calculation (ACT08) and the proposal pin a plan, an engineering estimate
# and a security estimate. A bid assigned on PSL's line starts with none of them, so the line waited at Costing for ever after the PM
# confirmed the estimate. On PSL's line the PM's confirmed estimate is that record: confirming it links it as each source the
# commercial inputs do not name. A source a person linked is never replaced; one linked from an earlier estimate follows new days.
ESTIMATE_SOURCE = 'psl-estimates-source/v1'
ESTIMATE_KINDS = ('plan', 'engineering_estimate', 'security_estimate')


def estimate_sources(actor, case, row, sources, refresh=True):
    """{kind: evidence id} for each of the plan and estimates the confirmed estimate `row` stands for (empty: nothing to link)."""
    ours = set(Evidence.objects.filter(case=case, source=ESTIMATE_SOURCE, pk__in=[sources.get(k) for k in ESTIMATE_KINDS
                                                                                    if sources.get(k)]).values_list('pk', flat=True))
    kinds = [k for k in ESTIMATE_KINDS if sources.get(k) is None or refresh and sources[k] in ours]
    # who agreed which days: no amounts (the running costs and the rates stay in the private costing inputs)
    roles = [{k: r[k] for k in ('role', 'people', 'days_each', 'total_days')} for r in row.payload['roles']]
    return {kind: add_evidence(actor, case.pk, kind, json.dumps(
        {'stands_for': kind, 'project_estimates': row.pk, 'scope': row.scope_id, 'roles': roles,
         'confirmed_by': row.payload['confirmed_by'], 'confirmed_at': row.payload['confirmed_at'],
         'note': 'The PM confirmed this estimate at the Estimates station of PSL’s Costing line.'}, sort_keys=True), ESTIMATE_SOURCE).pk
        for kind in kinds}


# 7 Dec 2026 (design engineer: "Yes, use the bid"): on a project that came from a received bid the bid's current document counts as the
# project's requirements, and the confirmed scope (what the SOW is drafted from) is the SOW source the proposal pins. Requirements a
# person linked are never replaced; ones linked from the bid follow a replaced bid document. The SOW itself is drafted later, from
# the proposal, so its source here is the scope it will be drafted from.
BID_SOURCE = 'psl-bid-requirements/v1'
SCOPE_SOURCE = 'psl-sow-source/v1'
BID_TEXT_CHARS = 60000


def bid_sources(actor, case, row, sources, refresh=True):
    """{'requirements': id, 'sow': id} for the sources of a received bid's line the commercial inputs lack (empty: nothing to link)."""
    from django.core.exceptions import PermissionDenied
    from . import bid_sharing
    try:
        bid = bid_sharing.available(actor, case).filter(case=case).first()
    except PermissionDenied:
        bid = None
    if bid is None:
        return {}
    out = {}
    file = bid_sharing.visible_attachment(actor, bid)
    if file is not None:
        held = Evidence.objects.filter(case=case, pk=sources.get('requirements'), source=BID_SOURCE).first()
        if sources.get('requirements') is None or held is not None:
            body = {'stands_for': 'requirements', 'received_bid_intake': bid.current_intake_id, 'file_name': file.name,
                    'file_sha256': file.sha256,
                    'text': bid_sharing.original_document_text(actor, bid)[:BID_TEXT_CHARS],
                    'note': 'The received bid document counts as this project’s requirements (design engineer, 7 December 2026).'}
            if held is None or refresh and json.loads(held.body) != body:
                out['requirements'] = add_evidence(actor, case.pk, 'requirements', json.dumps(body, sort_keys=True), BID_SOURCE).pk
    held = Evidence.objects.filter(case=case, pk=sources.get('sow'), source=SCOPE_SOURCE).first()
    if sources.get('sow') is None or held is not None:
        scope = row.scope
        if held is None or refresh and json.loads(held.body)['project_scope'] != scope.pk:
            out['sow'] = add_evidence(actor, case.pk, 'sow', json.dumps(
                {'stands_for': 'sow', 'project_scope': scope.pk, 'scope': {k: scope.payload[k] for k in (
                    'design_deliverables', 'development_deliverables', 'modules', 'out_of_scope')},
                 'note': 'The scope the PM confirmed; the SOW is drafted from it, in PSL’s layout, once the price is approved.'},
                sort_keys=True), SCOPE_SOURCE).pk
    return out


def bid_sources_for(actor, case, row, sources, refresh):
    """The bid's sources for a confirmation: followed to a replaced document or a changed scope while no proposal rests on them."""
    from .models import RFPCase
    if not RFPCase.objects.filter(case=case, current_intake__isnull=False).exists():
        return {}
    from .commercial_models import CommercialCase
    return bid_sources(actor, case, row, sources, refresh=refresh or not CommercialCase.objects.filter(case=case, current__isnull=False).exists())


@transaction.atomic
def link_estimate_sources(actor, case_id):
    """For a line whose estimate was confirmed before the link existed: link the confirmed estimate as the missing sources, and a received
    bid's document as the requirements, as the PM. Returns the new commercial inputs, or None when there is nothing to link."""
    from . import commercial_intake as intake
    case = lock_case(actor, case_id, 'commercial.prepare')
    _pm(actor, case)
    head, row = intake.latest(case), current_estimates(case)
    sources = intake.read(actor, case, head) if head else None
    if row is None or not psl_line(case, sources) or sources.get('inputs') != row.inputs_id:
        return None
    linked = estimate_sources(actor, case, row, sources, refresh=False)
    linked.update(bid_sources_for(actor, case, row, sources, refresh=False))
    if not linked:
        return None
    case.refresh_from_db(fields=['revision'])
    new = intake.capture(actor, case.pk, dict(sources, **linked), head.pk, case.revision)
    event(actor, case, 'commercial.estimate_sources_linked', estimates=row.pk, intake=new.pk, kinds=sorted(linked))
    wake_line(case)
    return new


# What the Costing station says while it is the current one (7 Dec 2026): never a bare "Waiting". The work's own finding, in words, with who acts.
SOURCE_WORDS = {'plan': 'the delivery plan', 'engineering_estimate': 'the engineering estimate', 'security_estimate': 'the security estimate',
                'inputs': 'the costing inputs', 'requirements': 'the requirements', 'sow': 'the SOW source document'}
CALCULATING = 'Calculating the cost from PSL’s costing rule. Nothing is needed from you now.'


def _named(text):
    names = list(dict.fromkeys(SOURCE_WORDS.get(k.strip(), k.strip().replace('_', ' ')) for k in text.split('(')[0].split(',') if k.strip()))
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def costing_words(status, finding):
    """The Costing station's state in plain words and who can move it on, from the work's status and finding."""
    finding = (finding or '').strip()
    if status in ('queued', 'ready', 'running') or finding.startswith(('Calculate through', 'Recalculate')):
        return CALCULATING
    if 'rule/oracle' in finding or 'costing rule' in finding.lower() and 'set up' in finding.lower():
        return 'Waiting for the PMO Lead and Finance to confirm PSL’s costing rule (Setup, Costing rule). The cost is calculated as soon as they do.'
    if finding.startswith('Costing awaits source information: '):
        return (f'Waiting for {_named(finding.split(": ", 1)[1])} on this line’s commercial inputs. The PM adds them; '
                'the cost is calculated as soon as they are in.')
    if finding.startswith('Commercial preparation awaits source information: '):
        return (f'The cost is calculated. The proposal waits for {_named(finding.split(": ", 1)[1])} on this line’s commercial inputs; '
                'the PM adds them.')
    if finding.startswith('Declared costing has unknown'):
        return ('The calculation met an unknown amount, so there is no price yet. The PM checks the estimate’s days and running costs; '
                'the PMO Lead and Finance check the costing rule’s rates.')
    if finding.startswith('Required source evidence is stale: '):
        return f'Waiting for a current copy of {_named(finding.split(": ", 1)[1])}. The PM records it again.'
    return f'Waiting: {finding}' if finding else CALCULATING


def _open_revision(case, revision_id, redraft=False):
    from . import commercial
    from .commercial_models import BaselineAdoption
    revision = commercial.current_revision(case, revision_id)
    if commercial.terminal(revision) or BaselineAdoption.objects.filter(revision=revision).exists():
        raise ValidationError('This proposal is closed; a revised proposal carries its own billing split and SOW.')
    version = document_of(revision)
    # 8 Dec 2026: only the overview may change after the SOW was drafted, and only to answer the client's request for changes
    if version is not None and not (redraft and changes_asked(revision, version) is not None):
        raise ValidationError('The SOW is already drafted from this proposal.')
    return revision


@transaction.atomic
def record_split(actor, case_id, revision_id, value, operation_key, expected, predecessor_id=None):
    case = lock_case(actor, case_id, 'commercial.prepare')
    payload = checked_split(value)
    _pm(actor, case)
    revision = _open_revision(case, revision_id)
    from .proposal_discount import level_price
    if payload['price_level'] != 'standard' and level_price(revision, payload['price_level']) is None:
        raise ValidationError(f'The costing has no known {LEVEL_NAMES[payload["price_level"]]} price, so it cannot be chosen. '
                              'Choose Standard, or check the costing rule.')
    row, new = _append(BillingSplit, actor, case, {'revision': revision}, payload, operation_key, expected, predecessor_id, 'billing split')
    if not new:
        return row
    if revision.decisions.exists():
        raise ValidationError('The billing split is part of the commercial approval, and decisions have started on this '
                              'proposal. A revised proposal can carry a different split.')
    row.save()
    event(actor, case, 'commercial.billing_split_recorded', revision=revision.pk, split=row.pk, replaces=row.predecessor_id,
          price_level=payload['price_level'])
    case.refresh_from_db(fields=['revision'])
    bump(case)
    return row


def document_of(revision):
    """The latest SOW version drafted from this proposal, or None."""
    from .commercial_models import CommercialDocumentBinding
    bound = CommercialDocumentBinding.objects.filter(revision=revision).select_related('version').order_by('-pk').first()
    return bound.version if bound else None


@transaction.atomic
def record_narrative(actor, case_id, revision_id, value, operation_key, expected, predecessor_id=None):
    case = lock_case(actor, case_id, 'commercial.prepare')
    payload = checked_narrative(value)
    _pm(actor, case)
    revision = _open_revision(case, revision_id, redraft=True)
    _cited(case, payload['source_ids'])
    row, new = _append(SowNarrative, actor, case, {'revision': revision}, payload, operation_key, expected, predecessor_id, 'SOW overview')
    if not new:
        if row.payload == payload and str(row.operation_key) != str(operation_key) and changes_asked(revision, document_of(revision)) is not None:
            raise ValidationError('This is the overview the client asked to change. Change it to answer their notes, then save it.')
        return row
    row.evidence = add_evidence(actor, case.pk, 'sow_narrative', json.dumps({'narrative': payload, 'revision': revision.pk}, sort_keys=True),
                                f'psl-sow-narrative/v1:{revision.pk}')
    row.save()
    event(actor, case, 'commercial.sow_narrative_recorded', revision=revision.pk, narrative=row.pk, drafted_by_agent=payload['drafted_by_agent'])
    case.refresh_from_db(fields=['revision'])
    bump(case)
    return row


PATHS = {'rfp': 'Answering a client RFP', 'direct': 'Direct proposal'}


def path(case):
    """('rfp' | 'direct', plain words): a project with a received bid answers the client's RFP; otherwise the SOW is the proposal."""
    key = 'direct' if bid_state(case) == 'none' else 'rfp'
    return key, PATHS[key]


def closure(case, revision):
    """How the line closed without a signed SOW, with its written reason, or None.

    Path 1: the bid's recorded loss (the RFP loss disposition and its lessons). Path 2: the client's recorded decline of the
    delivered SOW (the client response, with its reason and proof). Both are append-only records; nothing is erased.
    """
    from .commercial_models import ClientResponse
    from .models import RFPDisposition
    lost = RFPDisposition.objects.filter(rfp__case=case, kind='loss_archive').select_related('outcome', 'lessons').order_by('-pk').first()
    if lost is not None:
        reason = lost.outcome.note or (lost.lessons.body[:400] if lost.lessons else '')
        return {'kind': 'bid_lost', 'reason': reason or 'The bid was lost.', 'at': lost.created_at}
    declined = (ClientResponse.objects.filter(revision=revision, kind='declined').order_by('-pk').first() if revision else None)
    if declined is not None:
        return {'kind': 'client_declined', 'reason': declined.note, 'at': declined.created_at}
    return None


# The formal RFP path: the bid response uses the line's approved price (design engineer, 5 Dec 2026).

BID_TERMS_SOURCE = 'psl-costing-line/v1:'


def _current_id(case):
    from .commercial_models import CommercialCase
    return CommercialCase.objects.filter(case=case).values_list('current_id', flat=True).first()


def line_data(case):
    """The project's current commercial inputs (read by the services, not a reader), or {} when there are none or they cannot be read."""
    from adapters.commercial_intake import CommercialIntakeAdapter
    from . import commercial_intake as intake
    head = intake.latest(case)
    if head is None:
        return {}
    try:
        return CommercialIntakeAdapter().read(head)['sources'] or {}
    except (ValidationError, KeyError, TypeError, ValueError):
        return {}


def uses_psl_line(case):
    """True when the project's current commercial inputs select PSL's SOW template (read by the services, not a reader)."""
    data = line_data(case)
    return bool(data) and psl_line(case, data)


def line_revision(case):
    """The line's latest project proposal (a proposal with a billing split, not a bid response), or None."""
    from .commercial_models import CommercialRevision
    return (CommercialRevision.objects.filter(dossier__case=case, billing_splits__isnull=False, rfpresponse__isnull=True)
            .order_by('-pk').first())


def approved_price(case):
    """(revision, currency, amount) of the line's fully approved proposal, or a ValidationError saying what is missing."""
    from . import commercial
    from .sow_document import price
    revision = line_revision(case)
    if revision is None:
        raise ValidationError('Propose the price and billing split on the Costing line first.')
    try:
        commercial.valid_approvals(revision)
    except (ValidationError, PermissionDenied):
        raise ValidationError('The proposal on the Costing line is not fully approved yet.') from None
    found = price(revision)
    if found is None:
        raise ValidationError('The approved proposal has no known price.')
    return revision, found[0], found[1]


def _scope_text(case):
    scope = current_scope(case)
    if scope is None:
        return ''
    p = scope.payload
    rows = [r['title'] for r in p['design_deliverables'] + p['development_deliverables']] + [r['title'] for r in p['modules']]
    return ('Scope: ' + '; '.join(rows) + '. Out of scope: ' + '; '.join(p['out_of_scope']) + '.')[:3000]


@transaction.atomic
def record_bid_terms(actor, case_id, expected):
    """The bid's public price and scope, from the line's approved proposal, for the RFP response line to send."""
    from .rfp_pricing import QUOTE
    from .sow_document import money
    case = lock_case(actor, case_id, 'commercial.prepare', expected)
    _pm(actor, case)
    if bid_state(case) != 'open':
        raise ValidationError('Only a project answering an open RFP sends a bid response.')
    revision, currency, amount = approved_price(case)
    split = current_split(revision)
    stages = '; '.join(f'{s["percent"]}% {s["name"]} ({s["trigger"]})' for s in split.payload['billing_stages'])
    terms = (f'Total {money(currency, amount)}, net of taxes and expenses. Billing: {stages}. ' + _scope_text(case)).strip()[:4000]
    body = json.dumps({'schema': QUOTE, 'amount': format(amount, 'f'), 'currency': currency, 'basis': 'whole_contract', 'terms': terms},
                      sort_keys=True)
    row = add_evidence(actor, case.pk, 'rfp_commercial_terms', body, BID_TERMS_SOURCE + str(revision.pk))
    event(actor, case, 'commercial.bid_terms_prepared', revision=revision.pk, terms=row.pk, amount=format(amount, 'f'))
    return row


def require_bid_terms(case, terms):
    """On a project on this line, the bid response must send the line's approved price (called by rfp.prepare_response)."""
    if not uses_psl_line(case):
        return
    from .rfp_pricing import QUOTE, read
    revision, currency, amount = approved_price(case)
    quoted = read(terms, QUOTE)
    if terms.source != BID_TERMS_SOURCE + str(revision.pk) or quoted['amount'] != amount or quoted['currency'] != currency:
        raise ValidationError('Send the price approved on the Costing line: prepare the bid price from the approved proposal.')


def sent_bid_price(case):
    """(currency, amount) of the latest bid response sent to the client, or None."""
    from .models import RFPSubmission
    from .rfp import public_terms_for
    from .rfp_pricing import QUOTE, read
    submission = RFPSubmission.objects.filter(response__rfp__case=case).select_related('response__commercial').order_by('-pk').first()
    if submission is None:
        return None
    try:
        quoted = read(public_terms_for(submission.response), QUOTE)
    except ValidationError:
        return None
    return (quoted['currency'], quoted['amount']) if quoted else None


def bid_price_check(case):
    """{'sent', 'approved', 'differs'} in words when a bid response was sent on this line's path, else None."""
    from .sow_document import money
    sent = sent_bid_price(case)
    if sent is None:
        return None
    try:
        _, currency, amount = approved_price(case)
        approved = money(currency, amount)
    except ValidationError:
        currency, amount, approved = None, None, None
    return {'sent': money(*sent), 'approved': approved, 'differs': (currency, amount) != sent}


# Station 6 on this line (STATION-f-bidoutcome, 7 Dec 2026): the client's decision recorded from the Costing line's own page.

def bid_submission(case):
    """The latest bid response sent to the client on this project, or None."""
    from .models import RFPSubmission
    return RFPSubmission.objects.filter(response__rfp__case=case).order_by('-pk').first()


def outside_bid_reason(case):
    """Why a bid with no recorded submission cannot take its outcome on the Costing line yet, or None when it can: the line's
    price is fully approved and no bid response work carries the bid (that work records its own outcome)."""
    from apps.workflows import factory_rfp
    from apps.workflows.models import FactoryWork
    if FactoryWork.objects.filter(case=case, definition=factory_rfp.DEFINITION).exists():
        return 'The bid response has not been sent yet, so there is no decision to record.'
    try:
        approved_price(case)
    except ValidationError:
        return 'The price is not fully approved yet, so there is no decision to record.'
    return None


def decided_at(day):
    """When the client decided, from the date the PM gives: now for today, else the end of that day. Never a future date."""
    from datetime import datetime, time
    now = timezone.now()
    today = timezone.localdate(now)
    if day > today:
        raise ValidationError('The date the client decided cannot be in the future.')
    return now if day == today else timezone.make_aware(datetime.combine(day, time(23, 59, 59)))


@transaction.atomic
def record_bid_outcome(actor, case_id, result, day, role, evidence_id, note_text, expected):
    """The client's decision on the bid, on the RFP's own records: the outcome against the bid response sent, then its disposition.

    Won hands the line's approved proposal on to the SOW (rfp.dispose calls after_win). Lost closes the line with the reason
    given: the outcome's note, also kept as the bid's lessons. Every rule is the RFP services' own (who may record an outcome,
    its proof, its time after the submission); nothing is deleted. A bid sent outside the factory (no recorded submission and no
    bid response work) records the decision on the bid itself, once the line's price is fully approved: Won needs the date and the
    client's award letter, Lost needs only the reason (the note; the date defaults to today, and no file is needed).
    """
    from . import rfp
    if result not in ('won', 'lost'):
        raise ValidationError('Choose Won or Lost.')
    if result == 'won' and (day is None or evidence_id is None):
        raise ValidationError('The date and the award letter are needed to record Won.')
    case = lock_case(actor, case_id, 'rfp.outcome', expected)
    if bid_state(case) != 'open':
        raise ValidationError('The client’s decision on this bid is already recorded.' if bid_state(case) in ('won', 'lost')
                              else 'This project has no bid, so there is no bid outcome.')
    submission = bid_submission(case)
    if submission is None:
        outside_reason = outside_bid_reason(case)
        if outside_reason:
            raise ValidationError(outside_reason)
    outcome = rfp.outcome(actor, case.pk, submission.pk if submission else None, result, decided_at(day or timezone.localdate()), role, evidence_id,
                          note_text, case.revision, outside=submission is None)
    case.refresh_from_db(fields=['revision'])
    lessons = None
    if result == 'lost':
        lessons = add_evidence(actor, case.pk, 'rfp_lessons', json.dumps({'reason': note_text.strip(), 'outcome': outcome.pk}, sort_keys=True),
                               f'{BID_OUTCOME_SOURCE}{outcome.pk}', case.revision)
        case.refresh_from_db(fields=['revision'])
    rfp.dispose(actor, case.pk, outcome.pk, lessons.pk if lessons else None, case.revision)
    return outcome


BID_OUTCOME_SOURCE = 'psl-costing-line/v1:bid-lost:'


def after_win(actor, case):
    """After the bid is won: the line's approved proposal becomes the current proposal again, when it is the price sent.

    The bid response had its own proposal record for the bid's sign-off; the project SOW is drafted from the line's
    approved proposal. A different price is left for the PM to re-price and approve (the line says so).
    """
    from .commercial_models import CommercialCase
    if not uses_psl_line(case):
        return None
    check = bid_price_check(case)
    try:
        revision, _, _ = approved_price(case)
    except ValidationError:
        return None
    if check is None or check['differs']:
        return None
    dossier = CommercialCase.objects.select_for_update().get(case=case)
    if dossier.current_id != revision.pk:
        previous = dossier.current_id
        dossier.current = revision
        dossier.save(update_fields=['current'])
        event(actor, case, 'commercial.project_proposal_resumed', revision=revision.pk, bid_response_revision=previous)
    return revision


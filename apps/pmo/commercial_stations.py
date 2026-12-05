"""The Costing line's stations in PSL's way of working (design engineer, 5 Dec 2026).

The Costing and commercial submission line runs, in order:

1. Scope: the deliverables (design and development), core functional modules and what is out of scope. Tola proposes
   them from the received bid document and the requirements, cited; the PM confirms or edits. Versioned on the project.
2. Estimates: days per role from the team leads' estimates, recorded by the PM with proof (an uploaded estimate or the
   bid's recorded team input, apps/pmo/rfp.record_team_input), running costs and the milestones by week (Tola may propose
   them from the estimates). Confirming the estimates writes the costing inputs and links them to the line's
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
    return {'billing_stages': rows}


def checked_narrative(value):
    if not isinstance(value, dict):
        raise ValidationError('Enter the SOW overview.')
    return {'brief': _clean(value.get('brief'), LIMITS['brief'], 'a one-line brief for the cover'),
            'overview': _clean(value.get('overview'), LIMITS['overview'], 'the project overview'),
            'objectives': _titled(value, 'objectives', 'project objectives'),
            'source_ids': _sources(value), 'drafted_by_agent': value.get('drafted_by_agent') is True}


# The costing rule's roles (PSL's rate card).

def card(case, actor=None):
    """(role rows [(key, name)], card) of the line's costing rule from PSL's rate card; a ValidationError otherwise."""
    from . import costing
    from .project_rates import card_roles
    try:
        _, rule, _, _ = costing.configured(case, actor)
    except (ValidationError, PermissionDenied):
        raise ValidationError('Set up the costing rule first; the estimates are days per role of PSL’s rate card.') from None
    roles, value = card_roles(rule)
    if value is None:
        raise ValidationError('The estimates need the costing rule built from PSL’s rate card (Setup → Costing rule).')
    return [(key, name) for key, name, _ in roles], value


def checked_estimates(case, value, actor):
    from .rate_card import RUNNING_COSTS
    from .rfp_models import RFPContribution

    if not isinstance(value, dict):
        raise ValidationError('Enter the estimates.')
    roles, _ = card(case, actor)
    names = dict(roles)
    rows, seen = [], set()
    for index, row in enumerate(_list(value, 'roles', 'roles with days'), 1):
        if not isinstance(row, dict) or row.get('role_key') not in names or row['role_key'] in seen:
            raise ValidationError(f'Estimate {index}: choose a role of the rate card, once.')
        key = row['role_key']
        seen.add(key)
        days = row.get('days')
        if not isinstance(days, str) or not DAYS.fullmatch(days.strip()) or Decimal(days) <= 0:
            raise ValidationError(f'{names[key]}: enter the days as a number above 0, such as 20 or 12.5.')
        proof, contribution, upload = row.get('proof_evidence_id'), row.get('rfp_contribution_id'), row.get('proof_upload_id')
        if upload is not None:
            # The team lead's estimate as a file the PM uploaded: it becomes the proof record when the estimates are saved.
            from apps.agents.models import CaseUpload
            if type(upload) is not int or not CaseUpload.objects.filter(case=case, actor=actor, pk=upload).exists():
                raise ValidationError(f'{names[key]}: attach a file you uploaded to this project.')
            proof = {'upload': upload}
            party = _clean(row.get('source_party'), LIMITS['item'], f'who gave the estimate for {names[key]}')
        elif contribution is not None:
            found = RFPContribution.objects.filter(pk=contribution, intake__rfp__case=case).first() if type(contribution) is int else None
            if found is None:
                raise ValidationError(f'{names[key]}: choose the bid’s recorded team input.')
            party = found.source_party or found.team
            proof = found.evidence_id
        else:
            if type(proof) is not int or not public_evidence(Evidence.objects.filter(case=case, pk=proof)).exists():
                raise ValidationError(f'{names[key]}: attach the team lead’s estimate as proof.')
            party = _clean(row.get('source_party'), LIMITS['item'], f'who gave the estimate for {names[key]}')
        rows.append({'role_key': key, 'role': names[key], 'days': _number_text(Decimal(days.strip())),
                     'proof_evidence_id': proof, 'rfp_contribution_id': contribution, 'source_party': party})
    running = {}
    given = value.get('running_costs') or {}
    if not isinstance(given, dict):
        raise ValidationError('Enter the running costs.')
    for key, label in RUNNING_COSTS:
        amount = given.get(key, '0')
        if not isinstance(amount, str) or not MONEY.fullmatch(amount.strip()):
            raise ValidationError(f'{label}: enter an amount such as 0 or 250000.')
        running[key] = _number_text(Decimal(amount.strip()))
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


def bid_state(case):
    """'none' (no bid), 'won', 'lost' or 'open' for the project's bid."""
    from .models import RFPCase, RFPDisposition
    if not RFPCase.objects.filter(case=case).exists():
        return 'none'
    row = RFPDisposition.objects.filter(rfp__case=case).order_by('-pk').first()
    if row is None:
        return 'open'
    return 'won' if row.kind == 'route_a' else 'lost'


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
        return ('Estimates: waiting for the team leads’ estimates (days per role, with proof) and the milestones, '
                'recorded by the PM' + (' for the changed scope.' if estimates else '.'))
    if not estimates.payload['milestones']:
        return 'Estimates: waiting for the milestones with their start and end weeks (Tola can propose them from the estimates).'
    if data.get('inputs') != estimates.inputs_id:
        return 'Estimates: the costing inputs differ from the confirmed estimates; confirm the estimates again.'
    return None


def before_proposal(work, data):
    """Station 6 for a project answering an RFP, before its project proposal.

    The existing rule (apps/pmo/commercial.propose) keeps a pre-engagement proposal on the RFP response line, so on this
    line the proposal, its billing split and the SOW follow the win.
    """
    if not psl_line(work.case, data):
        return None
    state = bid_state(work.case)
    if state == 'open':
        return ('Bid outcome: the bid is priced and sent through the RFP response line; the proposal, its billing split '
                'and the SOW are prepared here once the bid is won.')
    if state == 'lost':
        return 'The bid was lost, so no proposal or SOW is prepared.'
    return None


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
        return 'Bid outcome: the SOW is prepared once the bid is won.'
    if state == 'lost':
        return 'The bid was lost, so no SOW is prepared.'
    if current_narrative(revision) is None:
        return 'SOW: waiting for the PM to check and save the overview and objectives (Tola drafts them from the bid and the scope).'
    from .sow_document import blockers
    found = blockers(work.case, revision)
    return ('SOW details needed: ' + ' '.join(found)) if found else None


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
        if (old.actor_id, old.payload, old.predecessor_id) != (actor.pk, payload, predecessor_id):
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
        return [(r['role_key'], r['days']) for r in value['roles']], value['running_costs']
    same = in_force is not None and in_force.scope_id == scope.pk and costed(in_force.payload) == costed(payload)
    if same:
        # Only the milestones changed: the costing inputs (and so the price and its approvals) stay as they are.
        inputs = in_force.inputs
    else:
        # New days, running costs or scope: new costing inputs, so a new calculation and a new proposal to approve.
        _, rate_card = card(case, actor)
        rows = inputs_for(rate_card, {r['role_key']: r['days'] for r in payload['roles']}, payload['running_costs'])
        inputs = add_evidence(actor, case.pk, 'p14_inputs', json.dumps(rows, separators=(',', ':')), 'psl-estimates/v1')
    for row in payload['roles']:
        if isinstance(row['proof_evidence_id'], dict):
            from apps.agents.models import CaseUpload
            file = CaseUpload.objects.get(case=case, pk=row['proof_evidence_id']['upload'])
            row['proof_evidence_id'] = add_evidence(actor, case.pk, 'team_estimate', json.dumps(
                {'role': row['role'], 'source_party': row['source_party'], 'file': {'upload_id': file.pk, 'name': file.name,
                 'sha256': file.sha256, 'size': file.size}}, sort_keys=True), 'psl-estimates/v1:proof').pk
    proof = add_evidence(actor, case.pk, 'project_estimates', json.dumps({'estimates': payload, 'scope': scope.pk}, sort_keys=True),
                         'psl-estimates/v1')
    row = ProjectEstimates.objects.create(case=case, scope=scope, evidence=proof, inputs=inputs, payload=payload,
                                          sha256=digest(payload), operation_key=operation_key, actor=actor, predecessor=in_force)
    if not same:
        case.refresh_from_db(fields=['revision'])
        from .commercial_models import CommercialCase
        sources = intake.read(actor, case, head)
        # The proposal in force is the predecessor of the re-priced one (a changed scope prepares a revised proposal).
        current = CommercialCase.objects.filter(case=case).values_list('current_id', flat=True).first()
        intake.capture(actor, case.pk, dict(sources, inputs=inputs.pk, predecessor_id=current), head.pk, case.revision)
    event(actor, case, 'commercial.estimates_recorded', estimates=row.pk, scope=scope.pk, inputs=inputs.pk, replaces=row.predecessor_id)
    case.refresh_from_db(fields=['revision'])
    bump(case)
    return row


def _open_revision(case, revision_id):
    from . import commercial
    from .commercial_models import BaselineAdoption, CommercialDocumentBinding
    revision = commercial.current_revision(case, revision_id)
    if commercial.terminal(revision) or BaselineAdoption.objects.filter(revision=revision).exists():
        raise ValidationError('This proposal is closed; a revised proposal carries its own billing split and SOW.')
    if CommercialDocumentBinding.objects.filter(revision=revision).exists():
        raise ValidationError('The SOW is already drafted from this proposal.')
    return revision


@transaction.atomic
def record_split(actor, case_id, revision_id, value, operation_key, expected, predecessor_id=None):
    case = lock_case(actor, case_id, 'commercial.prepare')
    payload = checked_split(value)
    _pm(actor, case)
    revision = _open_revision(case, revision_id)
    row, new = _append(BillingSplit, actor, case, {'revision': revision}, payload, operation_key, expected, predecessor_id, 'billing split')
    if not new:
        return row
    if revision.decisions.exists():
        raise ValidationError('The billing split is part of the commercial approval, and decisions have started on this '
                              'proposal. A revised proposal can carry a different split.')
    row.save()
    event(actor, case, 'commercial.billing_split_recorded', revision=revision.pk, split=row.pk, replaces=row.predecessor_id)
    case.refresh_from_db(fields=['revision'])
    bump(case)
    return row


@transaction.atomic
def record_narrative(actor, case_id, revision_id, value, operation_key, expected, predecessor_id=None):
    case = lock_case(actor, case_id, 'commercial.prepare')
    payload = checked_narrative(value)
    _pm(actor, case)
    revision = _open_revision(case, revision_id)
    _cited(case, payload['source_ids'])
    row, new = _append(SowNarrative, actor, case, {'revision': revision}, payload, operation_key, expected, predecessor_id, 'SOW overview')
    if not new:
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

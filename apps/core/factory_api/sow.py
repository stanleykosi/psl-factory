"""The Costing line's stations in PSL's way of working and the client SOW in PSL's layout (5 Dec 2026).

The panel shows the line's path ("Answering a client RFP" or "Direct proposal") and its records: the scope (station 1),
the estimates and milestones (station 2), the billing split on the proposal (station 4) and the SOW overview (station 7),
with what still stops the SOW, how the line closed if it did, and the PDF. The PM saves each record; Tola drafts the
scope, the milestones and the overview for the PM to check. The organisation's office address is recorded for it (PSL's is
permanent) and Setup loads PSL's SOW template for every project; Finance reads the signed SOW's billing split. Every rule is the service's
(apps/pmo/commercial_stations.py, apps/pmo/sow_document.py); the PDF is adapters/sow_pdf.py.
"""
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date, parse_datetime

from apps.core.services import add_evidence, event
from apps.documents.models import Template
from apps.identity.services import require, visible_cases
from apps.pmo import billing_suggestion, commercial, commercial_intake, commercial_stations as stations, proposal_discount as discount_native, sow_document as native
from apps.pmo.rate_card import RUNNING_COSTS
from apps.policy.services import decision_authority
from apps.workflows import factory_commercial
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryWork

from .commands import require_line
from .commercial_decisions import approvals as approval_rows
from .delivery import RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj
from .proposal_discount import allowed, current_proposal, person
from .received_bids import DOCUMENT
from .reviews import VERSIONS

SHORT = {**TEXT, 'maxLength': 400}
ITEM = {**TEXT, 'maxLength': 160}
TITLED = obj({'title': {**TEXT, 'maxLength': 120}, 'description': SHORT})
WEEK = {'type': 'integer', 'minimum': 1, 'maximum': stations.MAX_WEEKS}
WEEKS = {'type': 'integer', 'minimum': 1, 'maximum': 3000}
MILESTONE = obj({'name': ITEM, 'start_week': WEEK, 'end_week': WEEK})
STAGE = obj({'name': ITEM, 'percent': {'type': 'string', 'pattern': r'^\d{1,3}(\.\d{1,2})?$'}, 'trigger': ITEM})
DAYS = {'type': 'string', 'pattern': r'^\d{1,4}(\.\d{1,3})?$'}
AMOUNT = {'type': 'string', 'pattern': r'^\d{1,15}(\.\d{1,2})?$'}
SOURCES = {'source_ids': array(ID, limit=20), 'drafted_by_agent': BOOLEAN}
SCOPE = {'design_deliverables': array(TITLED, limit=6), 'development_deliverables': array(TITLED, limit=6),
         'modules': array(TITLED, limit=8), 'out_of_scope': array(ITEM, limit=14), **SOURCES}
PEOPLE = {'type': 'integer', 'minimum': 1, 'maximum': stations.PEOPLE_MOST}
REASON = {'type': 'string', 'maxLength': 160}
BY = choice('tola', 'person')
# The confirming person and time are the record (6 Dec 2026): a row takes no proof upload.
ROLE_IN = obj({'role_key': TEXT, 'people': PEOPLE, 'days_each': DAYS, 'reason': REASON, 'proposed_by': BY}, optional=('reason', 'proposed_by'))
ROLE_OUT = obj({'role_key': TEXT, 'role': TEXT, 'people': PEOPLE, 'days_each': TEXT, 'total_days': TEXT, 'reason': REASON, 'proposed_by': BY,
                'proof_evidence_id': nullable(ID), 'rfp_contribution_id': nullable(ID), 'source_party': nullable(TEXT)})
MAYBE_AMOUNT = {'type': 'string', 'pattern': r'^(\d{1,15}(\.\d{1,2})?)?$'}
RUNNING = obj({key: AMOUNT for key, _ in RUNNING_COSTS})
# An empty running cost is allowed on the wire so the service can say "enter 0 if there is none" (unknown is never zero).
RUNNING_IN = obj({key: MAYBE_AMOUNT for key, _ in RUNNING_COSTS})
ESTIMATES = {'roles': array(ROLE_IN, limit=20), 'running_costs': RUNNING_IN, 'milestones': array(MILESTONE, limit=14),
             'milestones_drafted_by_agent': BOOLEAN}
ESTIMATE_DRAFT = {'roles': array(obj({'role_key': TEXT, 'people': PEOPLE, 'days_each': DAYS, 'reason': REASON}), limit=20),
                  'running_costs': RUNNING_IN, **SOURCES}
SPLIT = {'billing_stages': array(STAGE, limit=6)}
# 7 Dec 2026 (STATION-f-price): the price the split is billed on, one of the costing rule's three (Standard when not given)
LEVEL = choice(*stations.PRICE_LEVELS)
OVERVIEW = {'brief': {**TEXT, 'maxLength': 300}, 'overview': {**TEXT, 'maxLength': 3000}, 'objectives': array(TITLED, limit=6), **SOURCES}
RECORDED = {'id': ID, 'recorded_by': TEXT, 'recorded_at': DATETIME}
SOURCE = obj({'key': TEXT, 'label': TEXT, 'evidence_id': nullable(ID)})
STATION_KEYS = [key for key, _ in stations.STATIONS]
STATION = obj({'key': choice(*STATION_KEYS), 'label': TEXT, 'status': choice('done', 'current', 'todo')})
NEXT_STEP = obj({'text': TEXT, 'for_you': BOOLEAN, 'target': nullable(choice('scope', 'estimates', 'split', 'approvals', 'bid', 'overview')),
                 'button': nullable(TEXT)})
WHO = {'PM': 'the project’s PM', 'PMO Lead': 'the PMO Lead', 'Head of PMO': 'the PMO Lead', 'Finance': 'Finance', 'CEO': 'the CEO'}


def _row(row, **more):
    return {'id': row.pk, 'recorded_by': person(row.actor), 'recorded_at': row.created_at, **row.payload, **more} if row else None


def _estimates(row, scope, working_days, weeks=True):
    """The saved estimates as people x days each (an older estimate of days only reads as one person), with who confirmed and when."""
    raw_running = row.payload.get('running_costs') or {}
    running = {key: raw_running.get(key, '0') for key, _ in RUNNING_COSTS}
    payload = dict(row.payload, roles=stations.role_rows(row.payload), running_costs=running)
    return _row(row, **{**payload, 'for_current_scope': bool(scope and row.scope_id == scope.pk),
                        'confirmed_by': payload.get('confirmed_by') or person(row.actor),
                        'confirmed_at': payload.get('confirmed_at') or row.created_at,
                        'indicative_weeks': stations.indicative_weeks(payload, working_days) if weeks else None})


def record_blocker(actor, case):
    if not (allowed(require, actor, case, 'commercial.prepare') and allowed(require, actor, case, 'evidence.add')
            and allowed(decision_authority, actor, case, 'PM')):
        return 'Only the project’s PM records the scope, estimates, billing split and SOW overview.'
    return None


def proposal_blocker(revision):
    if revision is None:
        return 'No proposal is ready yet.'
    if commercial.terminal(revision):
        return 'This proposal is closed; a revised proposal carries its own billing split and SOW.'
    version = stations.document_of(revision)
    if version is not None and stations.changes_asked(revision, version) is None:
        return 'The SOW is already drafted from this proposal.'
    return None


CHANGES = obj({'id': ID, 'asked_at': DATETIME, 'client_name': nullable(TEXT), 'client_title': nullable(TEXT), 'notes': nullable(TEXT),
               'recorded_by': TEXT, 'recorded_at': DATETIME, 'evidence_id': nullable(ID),
               'files': array(obj({'id': ID, 'name': TEXT, 'size': ID}), limit=12), 'overview_saved': BOOLEAN})


def changes_view(actor, case, revision, version):
    """8 Dec 2026 (STATION-f-sow): the client's request for changes to the delivered SOW, as this reader may read it, or None.

    The notes and files are the private client response's: a reader without that authority sees that changes were asked, not the notes.
    """
    from apps.pmo import commercial_client_response as witness
    asked = stations.changes_asked(revision, version)
    if asked is None:
        return None
    out = {'id': asked.pk, 'asked_at': asked.created_at, 'client_name': None, 'client_title': None, 'notes': None,
           'recorded_by': person(asked.actor), 'recorded_at': asked.created_at, 'evidence_id': None, 'files': [],
           'overview_saved': False}
    narrative, bound = stations.current_narrative(revision), native.for_version(version)
    out['overview_saved'] = bool(narrative and bound and narrative.pk != bound.narrative_id)
    metadata = witness.latest(case)
    try:
        value, response = witness.read(actor, case, metadata)
    except (PermissionDenied, ValidationError):
        return out
    if response.pk != asked.pk:
        return out
    out.update(asked_at=parse_datetime(value['responded_at']) or asked.created_at, client_name=value['client_name'],
               client_title=value.get('client_title'), notes=asked.note, evidence_id=metadata.pk)
    try:
        out['files'] = [{'id': row.pk, 'name': row.name, 'size': row.size} for row in witness.proof_rows(actor, case, metadata)]
    except (PermissionDenied, ValidationError):
        pass
    return out


def intake_data(actor, work):
    try:
        return commercial_intake.read(actor, work.case, commercial_intake.latest(work.case))
    except (ValidationError, PermissionDenied):
        return None


def send_stage(case, version):
    """Where the SOW stands on its way to the client: 'sent' (the factory's receipt or the PM's record), 'manual' (the PM records the send) or 'factory'."""
    from apps.pmo import sow_sent
    if version is not None and sow_sent.delivered(version) is not None:
        return 'sent'
    return 'factory' if sow_sent.sending_set_up(case) else 'manual'


def next_step(key, mine, d, rows):
    """What this reader does at the current station, in plain words: {text, for_you, target, button}. Presentation of the stations' own rules."""
    def step(text, for_you=False, target=None, button=None):
        return {'text': text, 'for_you': for_you, 'target': target, 'button': button}
    if d['closure']:
        return step('This line is closed. The reason is below.')
    if key is None:
        return step('The SOW is signed. Nothing more is needed on this line.')
    if key == 'scope':
        return (step('Ask Tola to propose the scope, then check and confirm it.', True, 'scope', 'Go to the scope') if mine
                else step('Waiting for the project’s PM to confirm the scope.'))
    if key == 'estimates':
        return (step('Ask Tola to propose the estimate, adjust people and days, then confirm it', True, 'estimates', 'Go to the estimates') if mine
                else step('Waiting for the project’s PM to confirm the estimates.'))
    if key == 'costing':
        # 7 Dec 2026: what the calculation is doing or waiting for, and who moves it on (never a bare "Waiting")
        return step(stations.costing_words(d.get('work_status'), d.get('finding')))
    if key == 'split':
        return (step('Propose the billing split: the stages and when each is billed, adding up to 100%.', True, 'split', 'Go to the billing split') if mine
                else step('Waiting for the project’s PM to propose the billing split.'))
    if key == 'approvals':
        waiting = next((row for row in rows if row['status'] == 'waiting'), None)
        if waiting is None:
            return step('The proposal was returned or refused. The PM records a revised scope or estimates.')
        if waiting['can_decide']:
            return step('Your approval is needed: check the price and billing split, then approve, return or refuse.', True, 'approvals', 'Go to the approval')
        return step(f'Waiting for {WHO.get(waiting["role"], waiting["role"])} to approve the price and billing split.')
    if key == 'bid':
        if (d.get('bid_outcome') or {}).get('can_record'):
            return step('Record the client’s decision on the bid: won or lost.', True, 'bid', 'Go to the bid outcome')
        if d['bid']:
            return step('The bid response is out. Waiting for the client’s decision on the bid.')
        return (step('The approvals are in. Prepare the bid price from the approved proposal, then send the bid to the client.',
                     True, 'bid', 'Go to the bid price') if d['can_prepare_bid_price']
                else step('Waiting for the project’s PM to prepare the bid price from the approved proposal.'))
    if key == 'sow':
        if d['overview'] is None:
            return (step('Ask Tola to draft the SOW overview and objectives, then check and save them.', True, 'overview', 'Go to the SOW overview') if mine
                    else step('Waiting for the project’s PM to save the SOW overview.'))
        if d.get('changes_asked'):
            saved = d['changes_asked']['overview_saved']
            if saved:
                return step('The overview is saved. The SOW is being drafted again; it needs a new review before it goes back to the client.')
            return (step('The client asked for changes. Ask Tola to redraft the overview and objectives with their notes, then check and save them.',
                         True, 'overview', 'Go to the SOW overview') if mine
                    else step('The client asked for changes. Waiting for the project’s PM to redraft the overview with Tola.'))
        return step('The SOW is being drafted in PSL’s layout. What still stops it is listed below.' if d['blockers'] else 'The SOW is being drafted in PSL’s layout.')
    if key == 'review':
        # the controlled-document review of the exact SOW version (the review form sits in the approvals panel)
        return (step('Review the SOW before it goes to the client: approve, return or refuse it.', True, 'approvals', 'Go to the SOW review') if d.get('can_review_sow')
                else step(f'Waiting for {WHO[stations.SOW_REVIEWER]} to review the SOW.'))
    if key == 'signs':
        # 8 Dec 2026: the PM's real step. Where the factory sends the SOW there is nothing to do until it has gone out.
        sent = d.get('sow_sent')
        if sent == 'sent':
            return (step('Record the client’s answer to the SOW.', True) if mine
                    else step('The SOW is with the client. Waiting for the project’s PM to record the client’s answer.'))
        if sent == 'manual':
            return (step('Record that the SOW was sent to the client.', True) if mine
                    else step('Waiting for the project’s PM to record that the SOW was sent to the client.'))
        return step('The factory is sending the SOW to the client. Then the project’s PM records the client’s answer.')
    return step('Waiting for the SOW to be sent and signed by the client.')


BID_OUTCOME = obj({
    'can_record': BOOLEAN, 'record_reason': nullable(TEXT), 'sent_at': nullable(DATETIME),
    'recorded': nullable(obj({'result': choice('won', 'lost'), 'decided_at': DATETIME, 'note': TEXT, 'by': TEXT, 'at': DATETIME,
                              'file': nullable(TEXT)})),
    'approved_by': array(obj({'role': TEXT, 'by': TEXT, 'at': DATETIME}), limit=4)})


def outcome_role(actor, case):
    """The RFP outcome role this reader holds (the RFP's own configuration), or None."""
    from .bid_responses import outcome_choices
    roles = outcome_choices(actor, case)['roles']
    return roles[0] if roles else None


def bid_outcome(actor, case):
    """7 Dec 2026 (STATION-f-bidoutcome): what the Bid outcome station draws on the RFP path: whether this reader may record the
    client's decision (and why not), the decision once recorded, and who approved the price that was sent. None on a direct proposal."""
    from apps.pmo.models import RFPOutcome
    state = stations.bid_state(case)
    if state == 'none':
        return None
    submission = stations.bid_submission(case)
    reason = ('The client’s decision is recorded.' if state in ('won', 'lost')
              else stations.outside_bid_reason(case) if submission is None else None)
    if reason is None and not (allowed(require, actor, case, 'evidence.add') and outcome_role(actor, case)):
        reason = 'Only the person named to record the bid’s outcome records the client’s decision.'
    found = (RFPOutcome.objects.filter(Q(submission__response__rfp__case=case) | Q(rfp__case=case), result__in=('won', 'lost'))
             .select_related('actor', 'evidence').order_by('-pk').first()) if state in ('won', 'lost') else None
    recorded = None
    if found is not None:
        try:
            name = json.loads(found.evidence.body).get('name') if found.evidence else None
        except ValueError:
            name = None
        recorded = {'result': found.result, 'decided_at': found.observed_at, 'note': None if found.note == WON_NOTE else found.note, 'by': person(found.actor),
                    'at': found.created_at, 'file': name if isinstance(name, str) else None}
    revision = stations.line_revision(case)
    decisions = commercial.latest_decisions(revision) if revision else {}
    # every approver in the order the approvals run (the PM first), the PM included
    order = {role: n for n, role in enumerate(commercial.ROLES)}
    approved = [{'role': role, 'by': person(row.actor), 'at': row.created_at}
                for role, row in sorted(decisions.items(), key=lambda item: order.get(item[0], len(order)))
                if row.verdict == 'approve'][:4]
    return {'can_record': reason is None, 'record_reason': reason, 'sent_at': submission.submitted_at if submission else None,
            'recorded': recorded, 'approved_by': approved}


def bid_document(actor, case):
    """6 Dec 2026: whether this reader may replace the bid's document (the PMO Lead who assigns it, or its PM), and the bid's replacements."""
    from apps.pmo import rfp_replace_document as replacing

    found = replacing.state(actor, case)
    return None if found is None else {**found, 'replacements': replacing.replacements(case.rfpcase)[:50]}


def prepared_by(case, revision):
    """7 Dec 2026 (STATION-f-sowreview): the "Prepared by" line the SOW prints (the PM who saved the overview, the organisation, its office), or None while any part is unknown."""
    narrative = stations.current_narrative(revision) if revision else None
    name, office = (native.preparer(narrative.actor)['name'] if narrative else ''), native.office_address(case)
    return f'{name}, {native.ORGANISATION}, {office}' if name and office else None


@endpoint(response=obj({
    **VERSIONS, 'path': choice('rfp', 'direct'), 'path_label': TEXT, 'psl_layout': nullable(BOOLEAN),
    'stations': array(STATION, limit=10), 'current_station': nullable(choice(*STATION_KEYS)), 'next_step': nullable(NEXT_STEP), 'waiting': nullable(TEXT),
    'can_record': BOOLEAN, 'record_reason': nullable(TEXT),
    'scope': nullable(obj({**RECORDED, **SCOPE})),
    'estimates': nullable(obj({**RECORDED, 'roles': array(ROLE_OUT, limit=20), 'running_costs': RUNNING,
                               'milestones': array(MILESTONE, limit=14), 'milestones_drafted_by_agent': BOOLEAN, 'for_current_scope': BOOLEAN,
                               'confirmed_by': TEXT, 'confirmed_at': DATETIME, 'indicative_weeks': nullable(WEEKS)})),
    'working_days': nullable(WEEKS),
    'roles': array(obj({'key': TEXT, 'name': TEXT}), limit=20), 'roles_problem': nullable(TEXT),
    'running_cost_labels': array(obj({'key': TEXT, 'label': TEXT})),
    'proposal_id': nullable(ID), 'proposal_number': nullable(ID), 'total': nullable(TEXT), 'proposal_reason': nullable(TEXT),
    'split': nullable(obj({**RECORDED, **SPLIT, 'price_level': LEVEL})), 'split_locked': BOOLEAN,
    # 10 Dec 2026: Tola's suggested billing stages (a name and when it is billed; the share is left for the PM: PSL to confirm)
    'suggested_billing_stages': array(obj({'name': TEXT, 'percent': {'type': 'string', 'maxLength': 0}, 'trigger': TEXT}), limit=6),
    'overview': nullable(obj({**RECORDED, **OVERVIEW})), 'prepared_by': nullable(TEXT), 'changes_asked': nullable(CHANGES),
    'blockers': array(TEXT), 'closure': nullable(obj({'kind': choice('bid_lost', 'client_declined'), 'reason': TEXT, 'at': DATETIME})),
    'sources': array(SOURCE, limit=20), 'document_version_id': nullable(ID), 'pdf_url': nullable(TEXT),
    'bid': nullable(obj({'sent': TEXT, 'approved': nullable(TEXT), 'differs': BOOLEAN})), 'can_prepare_bid_price': BOOLEAN,
    'bid_document': nullable(DOCUMENT), 'bid_outcome': nullable(BID_OUTCOME)}),
    summary="Read the Costing line's scope, estimates, billing split and SOW overview, what still stops the SOW, and its PDF")
def detail(request, work_id):
    return read(request.user, work_id)


def read(actor, work_id):
    """The Costing page as this person reads it; the alerts ask it whose turn it is (apps/core/turn_pages)."""
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    case = work.case
    revision = current_proposal(work)
    blocker = record_blocker(actor, case)
    data = intake_data(actor, work)
    scope, estimates = stations.current_scope(case), stations.current_estimates(case)
    from apps.pmo.rate_card import running_lines
    try:
        card_roles, rate_card, card_rule = stations.card(case, actor)
        roles, problem = [{'key': k, 'name': n} for k, n in card_roles], None
        working_days = rate_card.get('working_days')
        active_running = running_lines(rate_card, rule=card_rule.payload)
    except ValidationError as exc:
        roles, problem, working_days, active_running = [], exc.messages[0], None, RUNNING_COSTS
    total = None
    if revision is not None and allowed(require, actor, case, 'commercial.prepare'):
        price = native.price(revision)
        total = native.money(*price) if price else None
    version = factory_commercial.document(work)
    pinned = native.for_version(version)
    if total is None and pinned:
        # The SOW as sent carries its own price; its PDF is served to the same readers, so the page shows it too.
        total = (pinned.payload.get('pricing') or {}).get('total_text')
    found = native.blockers(case, revision) if not pinned else []
    key, label = stations.path(case)
    layout = stations.psl_line(case, data) if data is not None else None
    rows, current, step = [], None, None
    out = {
        'expected_revision': work.revision, 'case_revision': case.revision, 'path': key, 'path_label': label,
        'psl_layout': layout,
        'waiting': work.finding or None if work.status == 'waiting' else None,
        'can_record': blocker is None, 'record_reason': blocker,
        'scope': _row(scope),
        'estimates': _estimates(estimates, scope, working_days, weeks=not problem) if estimates else None,
        'working_days': working_days,
        'roles': roles, 'roles_problem': problem,
        'running_cost_labels': [{'key': k, 'label': v} for k, v in active_running],
        'proposal_id': revision.pk if revision else None, 'proposal_number': revision.number if revision else None,
        'total': total, 'proposal_reason': proposal_blocker(revision),
        'split': _row(stations.current_split(revision), price_level=discount_native.price_level(revision)) if revision else None,
        'split_locked': bool(revision and revision.decisions.exists()),
        'suggested_billing_stages': billing_suggestion.suggest(case) if revision else [],
        'overview': _row(stations.current_narrative(revision)),
        'prepared_by': prepared_by(case, revision),
        'changes_asked': changes_view(actor, case, revision, version) if layout else None,
        'blockers': found, 'closure': stations.closure(case, revision),
        'sources': [{'key': r['key'], 'label': r['label'], 'evidence_id': r['evidence_id']}
                    for r in native.carried_forward(actor, case, revision)][:20] if blocker is None else [],
        'document_version_id': version.pk if pinned else None,
        'pdf_url': f'/api/v1/work/{work.pk}/sow/pdf' if pinned or (blocker is None and revision is not None and not found) else None,
        'bid': stations.bid_price_check(case) if key == 'rfp' else None,
        'can_prepare_bid_price': blocker is None and key == 'rfp' and stations.bid_state(case) == 'open' and allowed(stations.approved_price, case),
        'bid_document': bid_document(actor, case) if key == 'rfp' else None,
        'bid_outcome': bid_outcome(actor, case) if key == 'rfp' else None,
    }
    # 6 Dec 2026: the server says where the line stands and what this reader does next; the page only draws it.
    if layout:
        # the line's own proposal, even after the bid response has moved the case's current proposal on
        rows, current = stations.progress(case, data, factory_commercial.proposal(work), version)
        projection = factory_commercial.projection(actor, work) if current in ('approvals', 'review') else None
        approvals = approval_rows(actor, work, projection) if current == 'approvals' else []
        step = next_step(current, blocker is None, {**out, 'can_review_sow': bool(projection and projection['can_document_review']),
                                                         'work_status': work.status, 'finding': work.finding,
                                                         'sow_sent': send_stage(case, version) if current == 'signs' else None}, approvals)
    return {**out, 'stations': rows, 'current_station': current, 'next_step': step}


KEYED = {'operation_key': UUID, 'predecessor_id': nullable(ID)}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'scope'}, **VERSIONS, **KEYED, **SCOPE}),
    obj({'action': {'const': 'estimates'}, **VERSIONS, **KEYED, **ESTIMATES}),
    obj({'action': {'const': 'billing_split'}, **VERSIONS, **KEYED, 'proposal_id': ID, **SPLIT, 'price_level': LEVEL}, optional=('price_level',)),
    obj({'action': {'const': 'overview'}, **VERSIONS, **KEYED, 'proposal_id': ID, **OVERVIEW}),
    obj({'action': {'const': 'bid_price'}, **VERSIONS}),
    obj({'action': {'const': 'bid_outcome'}, **VERSIONS, 'result': choice('won', 'lost'), 'decided_on': {'type': 'string', 'format': 'date'},
         'upload_id': ID, 'note': {'type': 'string', 'maxLength': 4000}}, optional=('decided_on', 'upload_id')),
]}, response=RESPONSE, status=201,
    summary="The PM saves the scope, the estimates and milestones, the billing split or the SOW overview, or prepares the bid price from the approved proposal")
@transaction.atomic
def save(request, work_id, *, body):
    actor = request.user
    bound = require_line(actor, work_id, factory_commercial.DEFINITION)
    work = FactoryWork.objects.select_for_update().select_related('case').get(pk=bound.pk)
    if work.revision != body['expected_revision'] or work.cancel_requested:
        raise ValidationError('STALE_VERSION: refresh the exact commercial work')
    action = body['action']
    if action == 'bid_price':
        row = stations.record_bid_terms(actor, work.case_id, body['case_revision'])
        event(actor, work.case, 'factory.commercial_station', work=work.pk, record=row.pk, command=action)
        return recorded(work, row)
    if action == 'bid_outcome':
        row = record_outcome(actor, work, body)
    else:
        row = record_station(actor, work, action, body)
    work.revision += 1
    if work.status == 'waiting':
        work.status = 'ready'
        work.finding = ''
    work.save()
    event(actor, work.case, 'factory.commercial_station', work=work.pk, record=row.pk, command=action)
    wake_waiting(work.pk)
    return recorded(work, row)


WON_NOTE = 'Recorded as won. No note was added.'


def record_outcome(actor, work, body):
    """Station 6: the award letter (or the client's message) becomes the outcome's proof, then the RFP services record the decision."""
    from .work_proofs import owned_pdf
    case = work.case
    role = outcome_role(actor, case)
    if role is None:
        raise PermissionDenied('Only the person named to record the bid’s outcome records the client’s decision.')
    submission = stations.bid_submission(case)
    won = body['result'] == 'won'
    # Won, or any outcome of a bid with a recorded submission, needs the date and the client's file; a direct Lost needs only the reason
    if (won or submission is not None) and (not body.get('decided_on') or body.get('upload_id') is None):
        raise ValidationError('The date and the award letter are needed to record Won.' if won
                              else 'The date and the client’s message are needed to record Lost.')
    day = parse_date(body['decided_on']) if body.get('decided_on') else None
    if body.get('decided_on') and day is None:
        raise ValidationError('Enter the date the client decided.')
    evidence = None
    if body.get('upload_id') is not None:
        proof = owned_pdf(actor, case, body['upload_id'])
        evidence = add_evidence(actor, case.pk, 'rfp_outcome', json.dumps({**proof, 'submission': submission.pk if submission else None,
                                                                            'outcome': body['result'], 'decided_on': body.get('decided_on')},
                                                                           sort_keys=True),
                                f"bid-outcome-copy/v1:{proof['upload_id']}", body['case_revision'])
    case.refresh_from_db(fields=['revision'])
    note = body['note'].strip()
    if won and not note:
        note = WON_NOTE   # the Won note is optional on the board; the outcome record needs one, so a plain default is kept (never shown as the PM's words)
    if not won and not note:
        raise ValidationError('Give the reason the bid was lost: the project closes with it.')
    return stations.record_bid_outcome(actor, case.pk, body['result'], day, role, evidence.pk if evidence else None, note, case.revision)


def record_station(actor, work, action, body):
    fields = {'scope': SCOPE, 'estimates': ESTIMATES, 'billing_split': {**SPLIT, 'price_level': LEVEL}, 'overview': OVERVIEW}[action]
    value = {key: body[key] for key in fields if key in body}
    args = (body['operation_key'], body['case_revision'], body['predecessor_id'])
    if action in ('billing_split', 'overview'):
        revision = current_proposal(work)
        if revision is None or revision.pk != body['proposal_id']:
            raise ValidationError('STALE_VERSION: choose this work’s current proposal')
        record = stations.record_split if action == 'billing_split' else stations.record_narrative
        return record(actor, work.case_id, revision.pk, value, *args)
    record = stations.record_scope if action == 'scope' else stations.record_estimates
    return record(actor, work.case_id, value, *args)


DRAFTS = {'anyOf': [obj(SCOPE), obj(ESTIMATE_DRAFT), obj({'milestones': array(MILESTONE, limit=14), **SOURCES}), obj(OVERVIEW)]}


@endpoint(method='POST', request=obj({**VERSIONS, 'kind': choice('scope', 'estimates', 'milestones', 'overview')}),
          response=obj({'kind': choice('scope', 'estimates', 'milestones', 'overview'), 'draft': DRAFTS, 'sources': array(SOURCE, limit=24)}),
          summary="Ask Tola to draft the scope, the estimates, the milestones or the SOW overview for the PM to check (nothing is saved)")
def draft(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    if body['expected_revision'] != work.revision or body['case_revision'] != work.case.revision:
        raise ValidationError('STALE_VERSION: This work changed since the page loaded. Reload the page, then ask Tola again.')
    blocker = record_blocker(actor, work.case)
    if blocker:
        raise PermissionDenied(blocker)
    from apps.agents.sow_writer import propose
    proposal, records = propose(actor, work.case, current_proposal(work), body['kind'])
    return {'kind': body['kind'], 'draft': proposal,
            'sources': [{'key': r['key'], 'label': r['label'], 'evidence_id': r['evidence_id']} for r in records][:24]}


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type='application/pdf',
          summary="Download the SOW in PSL's Scope of Work layout: the drafted client version, or the PM's preview")
def pdf(request, work_id):
    from adapters import sow_pdf

    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    case = work.case
    pinned = native.for_version(factory_commercial.document(work))
    if pinned:
        require(actor, case, 'document.read')
        document, preview = pinned.payload, False
    else:
        revision = current_proposal(work)
        if record_blocker(actor, case) or revision is None:
            raise PermissionDenied
        document, preview = native.build(case, revision), True
    response = HttpResponse(sow_pdf.render(document, preview=preview), content_type='application/pdf')
    name = 'scope-of-work-preview.pdf' if preview else f'scope-of-work-v{pinned.version.number}.pdf'
    response['Content-Disposition'] = f'attachment; filename="{name}"'
    return response


# Setup: the organisation's office address (read only; PSL's is permanent) and PSL's SOW template.

def home_case(actor, case_id):
    from apps.identity.factory_access import readable_cases

    return get_object_or_404(readable_cases(actor), pk=case_id)


@endpoint(response=obj({'office_address': nullable(TEXT), 'template_loaded': BOOLEAN, 'can_load_template': BOOLEAN,
                        'template_label': TEXT}),
          summary="Read the organisation's office address printed on every SOW, and whether PSL's SOW template is loaded")
def organisation(request, case_id):
    actor = request.user
    case = home_case(actor, case_id)
    require(actor, case, 'policy.read')
    return {'office_address': native.office_address(case),
            'template_loaded': Template.objects.filter(case=case, definition__layout=native.LAYOUT).exists(),
            'can_load_template': allowed(require, actor, case, 'document.template') and allowed(require, actor, case, 'evidence.add'),
            'template_label': native.TEMPLATE_LABEL}


@endpoint(method='POST', request=obj({'action': {'const': 'load_template'}}), response=obj({'record_id': nullable(ID)}), status=201,
    summary="Load PSL's SOW template for the organisation: this workspace and every project of it")
@transaction.atomic
def change_organisation(request, case_id, *, body):
    from apps.policy.organisation_rules import apply_templates_from

    actor = request.user
    case = home_case(actor, case_id)
    require(actor, case, 'document.template')
    row = native.load_template(actor, case)
    if row is None:
        raise Problem(409, 'conflict', "PSL's SOW template is already loaded for the organisation.")
    apply_templates_from(case)
    return {'record_id': row.pk}


@endpoint(response=obj({'stages': nullable(obj({'currency': TEXT, 'total': TEXT, 'version_id': ID, 'proposal_number': ID,
                                                 'stages': array(obj({'name': TEXT, 'percent': TEXT, 'trigger': TEXT, 'amount': TEXT}))}))}),
          summary="Finance reads the signed SOW's billing split as the source for setting up billing (no invoice is made)")
def signed_stages(request, case_id):
    from apps.identity.factory_access import readable_cases
    actor = request.user
    case = get_object_or_404(readable_cases(actor), pk=case_id, kind='project')
    return {'stages': native.signed_billing_stages(actor, case)}

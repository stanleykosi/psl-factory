"""What a line's own page says to this person where the work page's general "it is yours" does not speak for it.

The Costing, change, issue and closure pages offer their actions from their own reads and permissions. Each answer here is taken
from that same read or permission for this person. Anything not listed keeps the work page's next step (apps/core/work_turns).
A station that is not one of the line's own names one step inside it (apps/core/turn_words.SUBSTATIONS): the work's own records
decide it, never who is reading, so every reader gets the same one.
"""
from collections import namedtuple

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.identity.services import can

# station: where the page shows the work. for_you: may this person act there. row: the station's record. sentence: set only where
# the line's table sentence would be untrue.
Answer = namedtuple('Answer', 'station for_you row sentence', defaults=(None,))

# A decision or record still to be made; "Approved", "Received" and the like are done.
OPEN = ('Waiting', 'Needs review')
NOT_READABLE = (Http404, PermissionDenied, ValidationError)
PREPARE_BID = 'Prepare the bid price and send the bid to the client.'
SEND_BID = 'Send the bid to the client, then record their decision: won or lost.'
HANDOVER = {'undecided': 'Choose the handover route in the signed contract.',
            'review_contract': 'Check the updated contract of a handover.',
            'awaiting_receipt': 'Confirm when Support receives a handover.'}


def answer(actor, work, row, station, for_you):
    found = PAGES.get(work.definition)
    return found(actor, work, row, station, for_you) if found else Answer(station, for_you, row)


def _costing(actor, work, row, station, for_you):
    from apps.core.factory_api import sow

    try:
        page = sow.read(actor, work.pk)
    except NOT_READABLE:
        return Answer(station, False, row)
    step = page['next_step']
    if step is None:   # not in PSL's layout: the page draws the work's own next step
        return Answer(station, for_you, row)
    station, mine, sentence = page['current_station'], step['for_you'], None
    if station == 'bid':
        outcome = page['bid_outcome'] or {}
        sent = outcome.get('sent_at')   # a bid response on record: the client has it (PSL to confirm)
        mine = mine and not sent
        sentence = SEND_BID if outcome.get('can_record') else PREPARE_BID
    elif station == 'signs':
        row = dict(row, client_step=step['text'] if mine else None)
    return Answer(station, mine, row, sentence)


def _change(actor, work, row, station, for_you):
    from apps.core.factory_api import changes as page_api
    from apps.pmo.change_impacts import latest_assessments
    from apps.pmo.changes import CONTRIBUTORS
    from apps.pmo.models import ChangeExecutionEvent

    try:
        page = page_api.read(actor, work.pk)
    except NOT_READABLE:
        return Answer(station, False, row)
    mine = False
    if station == 'impact':
        if page['impact']:
            done = {r['team'] for r in page['impact'] if r['status'] == 'Recorded'
                    and None not in (r['cost_impact'], r['timeline_impact'], r['client_facing'])}
        else:
            done = {a.contributor for a in latest_assessments(row['change']['version'])
                    if None not in (a.cost_impact, a.timeline_impact, a.client_facing)}
        # With every team recorded and the work still here, an impact has to be done again.
        open_teams = set(CONTRIBUTORS) - done or set(CONTRIBUTORS)
        mine = bool(open_teams.intersection(page['assessors']))
    elif station == 'decide':
        mine = any(d['verdicts'] and d['status'] in OPEN for d in page['decisions'])
    elif station == 'authorize' and page['authorization_id'] is None:
        if page['authorization_choices']:   # recorded, not yet chosen for this work
            return Answer('select', can(actor, work.case, 'factory.manage') and can(actor, work.case, 'evidence.add'), row)
        mine = page['can_authorize'] and not page['commercial_required']
    elif station in ('notice', 'execution') and page['stage'] in ('notice', 'go_live'):
        mine = any(d['verdicts'] for d in page['documents'] if d['purpose'] == page['stage'])
        station = 'go_live' if page['stage'] == 'go_live' else station
    elif station == 'execution' and page['stage'] == 'execution':
        done = set(ChangeExecutionEvent.objects.filter(authorization_id=page['authorization_id']).values_list('kind', flat=True))
        needed = []   # the order changes.record_execution insists on
        if 'plan_updated' not in done:
            needed.append('change.manage')
        elif 'implemented' not in done:
            needed.append('change.progress:Engineering')
        elif 'testing_validated' not in done:
            needed.append('change.progress:QA')
        if 'documentation_updated' not in done:
            needed.append('change.manage')
        mine = any(can(actor, work.case, action) for action in needed)
    elif station == 'close':
        mine = page['can_close'] and page['closure_id'] is None
    return Answer(station, mine, row)


def _issues(actor, work, row, station, for_you):
    """Close: QA and the PM each log the closure of a resolved issue on the project's Issues page."""
    from apps.pmo.models import IssueClosureEntry
    from apps.policy.services import decision_authority

    issue = (row.get('issues') or {}).get('issue')
    if station != 'close' or issue is None:
        return Answer(station, for_you, row)
    mine = False
    if issue.current.status == 'Resolved' and can(actor, work.case, 'issue.close_log'):
        logged = set(IssueClosureEntry.objects.filter(state=issue.current).values_list('role', flat=True))
        for role in ('PM', 'QA'):
            if role not in logged:
                try:
                    decision_authority(actor, work.case, role)
                    mine = True
                except (PermissionDenied, ValidationError):
                    pass
    return Answer(station, mine, row)


def _closure(actor, work, row, station, for_you):
    """Finance confirms on the closure's own route, which asks its own permission."""
    from apps.pmo import delivery_closure

    if station != 'finance':
        return Answer(station, for_you, row)
    dossier = row['closure']['dossier']
    if not can(actor, work.case, 'delivery.finance_confirm'):
        return Answer(station, False, row)
    try:
        delivery_closure.finance_inputs(dossier)
    except (PermissionDenied, ValidationError):
        return Answer(station, False, row)   # there is nothing to confirm yet
    try:
        delivery_closure.current_finance_confirmation(dossier)
    except (PermissionDenied, ValidationError):
        return Answer(station, True, row)
    return Answer(station, False, row)


def _handover(actor, work, row, station, for_you):
    """A contract that routes the handover itself asks the PM for something other than Support's reply."""
    state = (row.get('handover') or {}).get('contract_state')
    return Answer(station, for_you, row, HANDOVER.get(state) if station == 'ack' else None)


def _escalation(actor, work, row, station, for_you):
    """A note sent back stays on the draft station until someone asks Tola to write it again."""
    back = (row.get('escalation') or {}).get('rework')
    return Answer('returned' if station == 'draft' and back and not back['asked'] else station, for_you, row)


def _report(actor, work, row, station, for_you):
    """A report sent back stays on the review station with no open review: it is its preparer's again. While Tola has a request
    to write it (weekly only), it is hers: nobody is told until that fails or ends."""
    from apps.agents.weekly_writer import ACTIVE

    if work.weekly_writing.filter(status__in=ACTIVE).exists():
        return Answer('update', False, row)
    panel = row.get('reporting') or {}
    if station == 'review' and panel.get('return_review') and not panel.get('review_verdicts'):
        station = 'returned'
    return Answer(station, for_you, row)


PAGES = {
    'commercial/v1': _costing,
    'pmo-change/v1': _change,
    'pmo-issues/v1': _issues,
    'delivery-closure/v1': _closure,
    'delivery-handover/v1': _handover,
    'pmo-escalation/v1': _escalation,
    'pmo-weekly-report/v1': _report,
    'pmo-leadership-report/v1': _report,
}

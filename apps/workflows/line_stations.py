"""Each line's own stations on the work page, and the reader's real next step (design engineer, 6 Dec 2026: "Yes, all lines").

A line declares its stations in order, as its line board draws them (design/canvas/project/LINE-<line>-desktop and, for Finance,
design/canvas/finance/project/LINE-finance-<line>-desktop): a key, the plain name, who acts (an agent, a person or the factory
itself), what the person does and what everyone else waits for, and the work page panel that holds the station's form. A small
function per line says which stations are done, read from that line's own records: the work's presentation row (the line's
projection already built it) and the line's native records. Nothing here decides or changes anything: the stations are a reading
of existing records, and the next step reads the shared permission answer the presentation row already carries (`needs_me`).

The walk is the Costing line's (apps/pmo/commercial_stations.progress): the first station not done is the current one, and a later
station never shows done before it, so an earlier record that no longer counts cannot look finished. A station the line's path
does not take is 'skipped' ("not on this path"). The Verify station (or the last one, on a line with none) is done only when the work
is verified and nothing it relied on has changed: the factory's own check is the line's finish. A record that cannot be read counts as not done; unknown is never done.
"""
from collections import namedtuple

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError

SKIP = 'skipped'
AGENT, PERSON, AUTO = 'agent', 'person', 'auto'
UNREADABLE = (ValidationError, PermissionDenied, ObjectDoesNotExist, KeyError, AttributeError, TypeError, IndexError)

# kind: AGENT (role is the agent's name), PERSON or AUTO (the factory or a configured operator). role: who acts, in plain words.
# act: what that person does, said to them. wait: for a person, what everyone else waits for them to do ("Waiting for the PMO Lead
# to <wait>."); for an agent or the factory, what it is doing ("Tola is <wait>."). panel: the work page panel holding the
# station's form or record, where the Next step button goes. button: that button's words.
Station = namedtuple('Station', 'key label kind role act wait panel button', defaults=(None, None))

LINES = {}
# lines whose finish is their own native record, not the factory's check: an issue is done when it is Closed (QA's and the PM's closure log)
NATIVE_FINISH = {'pmo-issues/v1'}


def line(definition, *stations):
    """Registers a line's stations and the function that reads which are done: derive(work, row) -> {key: bool | SKIP}."""
    def register(derive):
        LINES[definition] = (stations, derive)
        return derive
    return register


def agent(key, label, name, wait):
    return Station(key, label, AGENT, name, f'{name} carries on by itself. If it stops, choose Continue background work in the More menu.', wait)


def auto(key, label, wait, role='the factory'):
    return Station(key, label, AUTO, role, 'The factory carries on by itself. If it stops, choose Continue background work in the More menu.', wait)


def verify(label='Verify', wait='checking the result and its receipts'):
    return auto('verify', label, wait)


# --- shared readings ---------------------------------------------------------------------------------------------------------

def approved(version):
    """True when the version's latest review approves it (a return or refusal after an approval undoes it)."""
    if version is None:
        return False
    return version.reviews.order_by('-pk').values_list('verdict', flat=True).first() == 'approve'


def investigated(work):
    """The line's agent has finished an investigation (ACT04) for this work."""
    return work.activities.filter(kind='ACT04', status='succeeded').exists()


def uncertain(jobs):
    from .factory import uncertain_job
    return any(uncertain_job(job) for job in jobs or ())


def sending(jobs, receipts=()):
    """'publish' and 'check' for a line that sends a document: sent once a send has run or a receipt is in; the delivery check is
    on the path only while a send's result is unknown."""
    return {'publish': bool(receipts) or any(job.status == 'confirmed' for job in jobs or ()),
            'check': False if uncertain(jobs) else SKIP}


def verified(work, row):
    return work.status == 'verified' and not row.get('readiness_changed')


# --- the walk and the next step ----------------------------------------------------------------------------------------------

def invoice_preparation_steps(work, row):
    """Use the precise intake and release gate behind the three public stations."""
    preparation = (row.get('preparation_selection') or getattr(work, 'request', None) or {}).get('preparation')
    replacements = {}
    if isinstance(preparation, dict):
        usage = preparation.get('kind') == 'usage'
        source = 'accepted usage' if usage else 'the billing preparation'
        replacements['evidence'] = agent('evidence', f'Check {source}', 'Chidi', f'checking {source}')
        replacements['match'] = agent('match', 'Check the billing terms', 'Chidi', f'matching {source} to the billing terms')
        replacements['draft'] = agent('draft','Draft the invoice','Chidi',f'drafting the invoice from {source}')
    if not row.get('jobs') and work.status in ('ready', 'waiting'):
        decisions = row.get('invoice_decisions')
        latest = decisions[0] if decisions else None
        if row.get('can_release_invoice') or (latest and latest.verdict == 'approve' and (latest.authority or {}).get('invoice_finance_lead')):
            replacements['issue'] = Station('issue', 'Confirm issue', PERSON, 'a Finance Lead',
                                            'Choose Issue invoice to assign its number. Send the client copy separately.',
                                            'confirm issue of the approved invoice')
    return tuple(replacements.get(s.key, s) for s in INVOICE_STEPS)


def stations_of(work, stations):
    """The line's stations for this work: an income detail on the schedules line keeps the line's own five."""
    if work.definition == 'finance-schedules/v1' and (work.request or {}).get('kind') == 'income':
        return INCOME_STATIONS
    return stations


def progress(work, row):
    """The line's stations in order, each 'done', 'current', 'todo' or 'skipped', and the current key (None: all done).
    None for a line with no registered stations."""
    entry = LINES.get(work.definition)
    if entry is None:
        return None
    stations, derive = entry
    stations = stations_of(work, stations)
    try:
        done = derive(work, row)
    except UNREADABLE:
        done = {}
    # the factory's own check finishes the line: the 'verify' station (or, on a line with none, the last one) is done only when
    # the work is verified and nothing it relied on has changed
    last = 'verify' if any(s.key == 'verify' for s in stations) else stations[-1].key
    if done.get(last) != SKIP and work.definition not in NATIVE_FINISH:
        done[last] = done.get(last, True) is True and verified(work, row)
    current, rows = None, []
    for s in stations:
        flag = done.get(s.key, False)
        if flag == SKIP:
            status = SKIP
        elif current is None and flag is not True:
            current, status = s.key, 'current'
        else:
            status = 'done' if current is None else 'todo'
        rows.append({'key': s.key, 'label': s.label, 'role': s.role, 'agent': s.kind == AGENT or _chidi_reads(work, row, s.key), 'status': status})
    return rows, current


def _chidi_reads(work, row, key):
    """The ledger's first station before Chidi has recorded his reading: it is his until then, not a person's."""
    return (work.definition == 'finance-ledger/v1' and key == 'observe'
            and ((row.get('ledger') or {}).get('native') or {}).get('stage') == 'capture')


def _step(text, for_you=False, target=None, button=None):
    return {'text': text, 'for_you': for_you, 'target': target, 'button': button}


# FL4, FL5 and FL8 (14 Dec 2026): these three Finance lines say the reader's own turn from the grant each station needs, and the first
# station of each says "Chidi is working" while the agent reads.
FINANCE_STATION_LINES = ('finance-ppe/v1', 'finance-schedules/v1', 'finance-forecast/v1')


def finance_step(work, row, current, station, panels, actor):
    """{text, for_you, target, button} for a station of FL4, FL5 or FL8, or None for the generic wording."""
    from . import finance_line_records as records
    if actor is None or (work.definition == 'finance-schedules/v1' and (work.request or {}).get('kind') == 'income'):
        return None
    key, definition = station.key, work.definition
    panel = row.get({'finance-ppe/v1': 'ppe', 'finance-schedules/v1': 'schedules', 'finance-forecast/v1': 'forecast'}[definition]) or {}
    stage = ((panel.get('status') if definition == 'finance-forecast/v1' else panel.get('native')) or {}).get('stage')
    target = station.panel if station.panel in panels else None
    waiting = None
    mine = False
    if key in ('register', 'inventory', 'inputs') and not investigated(work):
        waiting = 'Chidi is reading the ' + {'register': 'asset register', 'inventory': 'workbook', 'inputs': 'open invoices and payments'}[key] + '. Nothing is needed from you now.'
    elif key == 'register':
        mine = records.may_record(actor, work, 'register')
    elif key == 'inventory':
        mine = records.may_record(actor, work, 'inventory')
    elif key == 'ask':
        mine = records.may_record(actor, work, 'requests')
    elif key == 'wait':
        mine = records.may_record(actor, work, 'reminder')
        if not mine:
            waiting = 'Waiting for the schedule owners to send what they were asked for.'
    elif key == 'inputs':
        mine = records.may_record(actor, work, 'inputs')
    elif key == 'opening':
        mine = records.may_record(actor, work, 'opening')
    elif key == 'review' and definition == 'finance-forecast/v1' and stage in (None, 'source', 'calculate', 'rework'):
        waiting = 'The factory is calculating the forecast. Nothing is needed from you now.'
    elif key in ('review_register', 'review', 'versions'):
        mine = bool(row.get('needs_me'))
    elif key in ('actuals', 'roll'):
        mine = records.holds(actor, work.case, 'finance.forecast.actual' if key == 'actuals' else 'finance.forecast.capture')
    if waiting:
        return _step(waiting)
    if not mine:
        if key in ('register', 'inventory', 'ask', 'inputs', 'opening', 'roll', 'actuals'):
            return _step(f'Waiting for {station.role} to {station.wait}.')
        return None
    return _step(station.act, True, target, station.button if target else None)


def invoice_check(work):
    """Use the recorded wait reason, never assume that every wait means a human review."""
    if work.definition != 'pmo-finance/v1' or work.status != 'waiting' or work.cancel_requested:
        return None
    return {
        'Checking the source evidence.': 'checking',
        'The source findings need a decision from the information reviewer.': 'review',
        'A specialist report or coordinator check could not be verified. Check the current evidence before continuing.': 'paused',
    }.get(work.finding)


def next_step(work, row, current, panels, actor=None):
    """What this reader does now, in plain words: {text, for_you, target, button}. `panels` are the work page's panel keys.

    for_you is the presentation row's `needs_me`: the line's own permission and assignment answer for this reader. The invoice
    line's Send and Paid come after the factory's work, so they ask the reader's own Finance permission (`actor`)."""
    stations, _ = LINES[work.definition]
    stations = stations_of(work, stations)
    if work.status == 'cancelled':
        return _step('This work was stopped. Its history is kept below.')
    if work.status == 'followup_needed':
        return _step('This work was stopped after its result went out. Follow it up from the delivered record.')
    stopped = ((row.get('forecast') or {}).get('status') or {}).get('not_worked_out')
    if work.definition == 'finance-forecast/v1' and stopped:
        from . import finance_line_records as records
        # Hers only where the figures on this page put it right; a set-up or access stop names who does.
        mine = bool(row['forecast']['status'].get('fix_in_figures')) and (
            records.may_record(actor, work, 'inputs') if actor else bool(row.get('needs_me')))
        target = 'forecast-stations' if mine and 'forecast-stations' in panels else None
        return _step(stopped, mine, target, 'Go to the forecast' if target else None)
    # A forecast nobody can approve says why, not "approve or return it".
    held = ((row.get('forecast') or {}).get('status') or {}).get('approval_held')
    if work.definition == 'finance-forecast/v1' and held and current == 'review':
        return _step(held)
    if work.definition == 'finance-forecast/v1' and current == 'review':
        from . import factory_forecast, finance_line_records as records
        back = factory_forecast.returned_words(work, actor)
        if back:
            mine = records.may_record(actor, work, 'inputs') if actor else False
            target = 'forecast-stations' if mine and 'forecast-stations' in panels else None
            return _step(back, mine, target, 'Go to the forecast' if target else None)
    check = invoice_check(work)
    if check == 'review':
        return _step('Invoice preparation is paused until the billing evidence is checked.')
    if check == 'paused':
        return _step('An invoice check could not finish. Review the reason before continuing.')
    if check == 'checking':
        return _step('Chidi is checking the billing evidence. This page will update when the checks finish.')
    if work.definition == 'pmo-finance/v1' and current == 'prepare' and not row.get('jobs'):
        from .factory import INVOICE_ISSUE_WAIT_STATES
        if row.get('can_release_invoice'):
            return _step('Review the approved amount, then choose Issue invoice to assign its number. Send the client copy separately.', True)
        if getattr(work, 'finding', '') in INVOICE_ISSUE_WAIT_STATES:
            return _step('Waiting for a Finance Lead to confirm issue to the PSL register.')
    if row.get('invoice_sending') and not row.get('review_needs_update'):
        return _step('Chidi is checking the invoice register. Wait for its number before sending a client copy.')
    changed = row.get('books_changed')
    if changed:   # the ledger line's own words; its first station carries the button
        press = 'Check the new figures.' if changed['changed'] else 'Check the newest reading.'
        return _step(f'{changed["words"]} {changed["why"] or press}', changed['can_start'])
    state = None
    if work.definition == 'finance-schedules/v1' and (work.request or {}).get('kind') == 'income' and actor is not None:
        from . import factory_schedules
        state, review = factory_schedules.now(work, actor)
        if state in ('returned', 'withdrawn'):   # before the changed-record words, so the work page and the monthly card agree
            return _step(factory_schedules.now_words(state, review), bool(row.get('needs_me')))
    if row.get('readiness_changed'):
        mine = bool(row.get('can_reassess') or row.get('needs_me'))
        return _step('A record this work relied on has changed. Check the change before the work goes on.' if mine
                     else 'A record this work relied on has changed. Waiting for the line’s owner to check it.', mine)
    if row.get('can_reconcile') or work.status == 'waiting_effect':
        mine = bool(row.get('can_reconcile'))
        return _step('We don’t know whether the last send arrived. Check it before anything is sent again.' if mine
                     else 'We don’t know whether the last send arrived. Waiting for it to be checked.', mine)
    if current is None:
        return _step('Done. Nothing more is needed on this line.')
    station = next(s for s in stations if s.key == current)
    # An approved cash forecast that must be approved again before it is sent says so here and on its monthly card. Where the set-up
    # would stop it anyway, that reason shows instead.
    status = (row.get('forecast') or {}).get('status') or {}
    again = status.get('waits') or status.get('approve_again')
    if work.definition == 'finance-forecast/v1' and again:
        mine = bool(row.get('needs_me'))
        target = 'forecast-stations' if mine and 'forecast-stations' in panels else None
        return _step(again, mine, target, 'Go to the forecast' if target else None)
    if work.definition in FINANCE_STATION_LINES:
        step = finance_step(work, row, current, station, panels, actor)
        if step is not None:
            return step
    if work.definition == 'pmo-finance/v1':
        from apps.finance import invoice_stations
        text, mine = invoice_stations.next_step(work, row, current, actor)
        target = station.panel if mine and station.panel in panels else None
        return _step(text, mine, target, station.button if target else None)
    if work.definition == 'pmo-weekly-report/v1' and current == 'publish' and (row.get('reporting') or {}).get('record_mode'):
        mine = bool(row['reporting']['can_record_sent'])   # 9 Dec 2026: sending is not set up; the PM records the send
        target = 'weekly-report' if mine and 'weekly-report' in panels else None
        return _step('Record that the report was sent to the client.' if mine
                     else 'Waiting for the project’s PM to record that the report was sent to the client.', mine, target, 'Go to the record' if target else None)
    if work.definition == 'pmo-minutes/v1' and current == 'draft' and ((row.get('minutes') or {}).get('native') or {}).get('review_request_needed'):
        mine = bool(row['minutes'].get('can_request_review'))   # 10 Dec 2026: the draft is ready; the PM sends it to the PMO Lead for review
        target = 'minutes' if mine and 'minutes' in panels else None
        return _step('Send the draft minutes to the PMO Lead for review.' if mine
                     else 'Waiting for the project’s PM to send the minutes for review.', mine, target, 'Go to the draft' if target else None)
    if work.definition == 'pmo-minutes/v1' and current == 'send' and (row.get('minutes') or {}).get('record_mode'):
        mine = bool(row['minutes']['can_record_sent'])   # 10 Dec 2026: sending is not set up; the PM records the send
        target = 'minutes' if mine and 'minutes' in panels else None
        return _step('Send the approved minutes, then record who they went to.' if mine
                     else 'Waiting for the project’s PM to record that the minutes were sent.', mine, target, 'Go to the record' if target else None)
    if work.definition == 'pmo-escalation/v1':
        panel = row.get('escalation') or {}
        mode = (panel.get('sending') or {}).get('mode')
        if current == 'send' and mode == 'record':
            mine = bool(panel['sending']['can_record_sent'])   # 9 Dec 2026: sending is not set up; the PM records the send
            target = 'escalation' if mine and 'escalation' in panels else None
            return _step('Send the approved note, then record who it went to.' if mine
                         else 'Waiting for the project’s PM to record that the note was sent.', mine, target, 'Go to the record' if target else None)
        if current == 'send':
            return _step('The factory is sending the communication. Nothing is needed from you now.')
        if current == 'draft':
            if panel.get('document') is None:
                return _step('Tola is drafting the communication. Nothing is needed from you now.')
            mine = bool(row.get('needs_me')) and bool(panel.get('can_request_review') or (panel.get('rework') or {}).get('can_write_again'))   # 10 Dec 2026: the PM's turn on this very station
            target = 'escalation' if mine and 'escalation' in panels else None
            return _step('Check Tola’s draft, then send it for review.' if mine else 'Waiting for the project’s PM to check the draft and send it for review.',
                         mine, target, 'Go to the draft' if target else None)
    if _chidi_reads(work, row, current) and row['ledger'].get('stalled'):
        return _step(row['ledger']['finding'], bool(row.get('needs_me')))
    if _chidi_reads(work, row, current):
        books = row['ledger'].get('books')
        what = (f'the {books["month"]} books{" again" if books["again"] else ""}' if books else 'the supplied reference')
        return _step(f'Chidi is reading {what}. Nothing is needed from you now.')   # 14 Dec 2026: the working state of the first station
    mine = bool(row.get('needs_me'))
    mine = mine and state != 'working'   # an income schedule: the app takes the next step itself
    if (work.definition == 'pmo-finance/v1' and station.kind in (AGENT, AUTO)
            and getattr(getattr(work, 'background_progress', None), 'status', None) in ('queued', 'running')):
        mine = False
    if work.definition == 'pmo-finance/v1' and current == 'issue' and station.kind == PERSON:
        mine = bool(row.get('can_release_invoice'))
    if work.definition == 'engagement/v1':
        mine = current in (row.get('engagement') or {}).get('acts', ())   # 10 Dec 2026: the reader's turn on this very station
    if work.definition == 'finance-ledger/v1' and current in ('trial', 'units', 'unitreview'):
        mine = current in ((row.get('ledger_flow') or {}).get('acts') or ())   # 14 Dec 2026: the reader's turn on this very station
    if work.definition in ('finance-payroll/v1', 'finance-bu/v1'):
        mine = current in (row.get('finance_acts') or ())   # 14 Dec 2026: the reader's turn on this very station
    if work.definition == 'planning/v1':
        mine = current in (row.get('plan') or {}).get('acts', ())   # 10 Dec 2026: the PM's turn on this very station
    if work.definition == 'delivery-go-live/v1' and current == 'send' and not (row.get('go_live') or {}).get('sending_set_up'):
        mine = bool((row.get('go_live') or {}).get('can_record_sent'))
        target = 'go-live-signoff' if mine and 'go-live-signoff' in panels else None
        return _step('Record that the go-live document was sent to the client.' if mine
                     else 'Waiting for the project’s PM to record that the go-live document was sent to the client.',
                     mine, target, 'Go to the record' if target else None)
    if work.definition == 'delivery-release/v1' and current == 'release':
        mine = bool((row.get('delivery') or {}).get('can_record'))   # 10 Dec 2026: the reader may prepare or record the release
    if not mine:
        if station.kind == AGENT:
            return _step(f'{station.role} is {station.wait}. Nothing is needed from you now.')
        if station.kind == AUTO:
            return _step(f'The factory is {station.wait}. Nothing is needed from you now.')
        return _step(f'Waiting for {station.role} to {station.wait}.')
    target = station.panel if station.panel in panels else None
    if row.get('client_step') and current == 'signs':   # 8 Dec 2026: the PM's real step on Client signs, the same words as the SOW read
        return _step(row['client_step'], True, target, station.button if target else None)
    return _step(station.act, True, target, station.button if target else None)


# --- Pre-sale lines ----------------------------------------------------------------------------------------------------------

# Costing (commercial/v1): PR #262's stations (apps/pmo/commercial_stations.STATIONS, agreed 5 Dec 2026) with the SOW review as its
# own station as LINE-commercial draws it ("Review the SOW", PMO Lead). A line in PSL's layout reads them richer from its SOW read.
@line('commercial/v1',
      Station('scope', 'Scope', PERSON, 'the project’s PM', 'Ask Tola to propose the scope, then check and confirm it.', 'confirm the scope', 'sow', 'Go to the scope'),
      Station('estimates', 'Estimates', PERSON, 'the project’s PM', 'Ask Tola to propose the estimate, adjust people and days, then confirm it.',
              'confirm the estimates', 'sow', 'Go to the estimates'),
      auto('costing', 'Costing', 'calculating the cost from PSL’s rate card'),
      Station('split', 'Price & billing split', PERSON, 'the project’s PM', 'Propose the billing split: the stages and when each is billed, adding up to 100%.',
              'propose the billing split', 'sow', 'Go to the billing split'),
      Station('approvals', 'Approvals', PERSON, 'the approvers', 'Check the price and billing split, then approve, return or refuse.',
              'approve the price and billing split', 'commercial-decisions', 'Go to the approval'),
      Station('bid', 'Bid outcome', PERSON, 'the client', 'Record the client’s decision on the bid.', 'decide on the bid'),
      Station('sow', 'SOW', PERSON, 'the project’s PM', 'Check and save the SOW overview so Tola can draft the SOW.', 'prepare the SOW', 'sow', 'Go to the SOW'),
      Station('review', 'SOW review', PERSON, 'the PMO Lead', 'Review the SOW before it goes to the client: approve, return or refuse it.',
              'review the SOW', 'commercial-decisions', 'Go to the SOW review'),
      Station('signs', 'Client signs', PERSON, 'the client', 'Record the client’s answer to the SOW.', 'sign the SOW', 'commercial-response', 'Go to the client’s response'))
def _costing(work, row):
    from apps.pmo import commercial_stations as stations
    from . import factory_commercial
    # 7 Dec 2026: the line's own commercial inputs, not read as the person who started the work (one without the costing source
    # read saw no inputs, so the bar showed Estimates while the SOW read showed Bid outcome); the reader's access is checked by the read itself
    rows, _ = stations.progress(work.case, stations.line_data(work.case), factory_commercial.proposal(work), factory_commercial.document(work))
    done = {r['key']: r['status'] == 'done' for r in rows}
    done.setdefault('bid', SKIP)   # the bid outcome is a station of the RFP path only
    return done


# RFP response (rfp-response/v1). Board: LINE-rfp-response (9 steps). Native: factory_rfp.eligible.
@line('rfp-response/v1',
      agent('investigate', 'Investigate', 'Tola', 'reading the RFP and its sources'),
      agent('prepare', 'Prepare the response', 'Tola', 'preparing the response'),
      Station('review', 'Response review', PERSON, 'the PMO Lead and Engineering Lead', 'Review the response, then approve or return it.',
              'review the response', 'bid-answers', 'Go to the response'),
      Station('approvals', 'Commercial approvals', PERSON, 'the PM, PMO Lead and CEO', 'Check the price, then approve or return it.',
              'approve the price', 'bid-pricing', 'Go to the price'),
      agent('draft', 'Draft the submission', 'Tola', 'drafting the submission'),
      Station('docreview', 'Submission review', PERSON, 'the document reviewer', 'Review the submission pack, then approve or return it.',
              'review the submission pack', 'bid-submission', 'Go to the submission'),
      auto('submit', 'Submit', 'submitting the reviewed pack to the client', 'the configured publisher'),
      Station('outcome', 'Record the outcome', PERSON, 'the PM', 'Record the client’s decision on the bid (won, lost or pending) with its proof.',
              'record the client’s decision', 'bid-outcomes', 'Go to the outcome'),
      auto('handoff', 'Hand off or archive', 'handing the won project on, or archiving the loss'))
def _rfp(work, row):
    from apps.documents.controlled import validate_review
    from apps.pmo import commercial, rfp
    r = row.get('rfp') or {}
    response, document, submission, outcome = r.get('response'), r.get('document'), r.get('submission'), r.get('outcome')
    reviewed = agreed = False
    if response is not None:
        try:
            rfp.reviewed(response)
            reviewed = True
            commercial.valid_approvals(response.commercial, commercial.RFP_ROLES)
            agreed = True
        except UNREADABLE:
            pass
    pack = submission is not None
    if not pack and document is not None:
        try:
            pack = validate_review(work.case, document) is not None
        except UNREADABLE:
            pass
    return {'investigate': investigated(work) or response is not None, 'prepare': response is not None,
            'review': reviewed or submission is not None, 'approvals': agreed or submission is not None,
            'draft': document is not None or submission is not None, 'docreview': pack, 'submit': submission is not None,
            'outcome': outcome is not None and outcome.result in ('won', 'lost')}


# Engagement (engagement/v1). Board: L04 Engagement (3 stations, 10 Dec 2026). Tola's reading and the planning packet are the first
# station's "Tola is working" state. The PM's details come first; the PMO Lead's PM step is skipped when the PM is already named (the
# project's one appointment); registering starts Planning. Native: factory_engagement.native.
@line('engagement/v1',
      Station('details', 'Project details', PERSON, 'the project’s PM', 'Check Tola’s project details, then confirm them.', 'confirm the project details',
              'engagement', 'Go to the project details'),
      Station('assign', 'Assign the PM', PERSON, 'the engagement assigner', 'Record the project’s accountable PM.', 'assign the PM',
              'engagement', 'Go to the PM'),
      Station('registered', 'Registered', PERSON, 'the engagement registrar', 'Register the project, then Planning starts.', 'register the project',
              'engagement', 'Go to the registration'))
def _engagement(work, row):
    state = row['engagement']
    if state.get('changed'):
        return {}
    registered = bool(state['registration'])
    return {'details': bool(state.get('details')) or registered,
            'assign': SKIP if state.get('assignment_automatic') else bool(state['assignment']),
            'registered': registered and bool(state['planning_work'])}


# --- PMO lines ---------------------------------------------------------------------------------------------------------------

# Weekly client report (pmo-weekly-report/v1). Boards: L10 Weekly client report (4 stations, 10 Dec 2026): the week (Tola collects the
# records), the update (Tola writes and assembles it on the client template; the PM changes the words), the PMO Lead's review and the send.
# The delivery check and the receipts check are the send's own, so a send whose result is unknown shows on the send.
@line('pmo-weekly-report/v1',
      agent('week', 'The week', 'Tola', 'collecting the week’s meetings, actions, milestones, issues and changes'),
      agent('update', 'The update', 'Tola', 'writing the update and assembling the report on the client template'),
      Station('review', 'PMO Lead review', PERSON, 'the PMO Lead', 'Review the report, then approve, return or refuse it.', 'review the report',
              'weekly-report', 'Go to the review'),
      auto('publish', 'Send to the client', 'sending the report to the client', 'the configured publisher'))
def _weekly(work, row):
    panel = row['reporting']
    version = panel['document']
    return {'week': bool(panel['data'].get('manifest')) or version is not None, 'update': version is not None,
            'review': approved(version) or bool(panel['receipts']),
            # 9 Dec 2026: where sending is not set up the PM records the send; that record is the 'publish' step
            'publish': panel.get('sent_record') is not None if panel.get('record_mode') else sending(panel['jobs'], panel['receipts'])['publish']}


# Leadership report (pmo-leadership-report/v1). Board: L11 Leadership report (4 stations, 10 Dec 2026): the period, the draft, the review (monthly
# reports only) and publish. Tola's gathering is the first station; the delivery check and the receipts check are the publish station's
# own, so a send whose result is unknown shows on Publish. Native: factory_leadership.projection.
@line('pmo-leadership-report/v1',
      agent('period', 'The period', 'Tola', 'gathering the period’s records'),
      agent('draft', 'Draft', 'Tola', 'drafting the report'),
      Station('review', 'Review', PERSON, 'the leadership reviewer', 'Review the report, then approve, return or refuse it.', 'review the report',
              'leadership-report', 'Go to the review'),
      auto('publish', 'Publish', 'sending the report to its recipients', 'the configured publisher'))
def _leadership(work, row):
    panel = row['reporting']
    version = panel['document']
    monthly = work.request.get('kind') != 'internal_tuesday'
    return {'period': investigated(work) or version is not None, 'draft': version is not None,
            'review': (approved(version) or bool(panel['receipts'])) if monthly else SKIP, 'publish': sending(panel['jobs'], panel['receipts'])['publish']}


# Minutes (pmo-minutes/v1). Board: L08 Minutes (5 stations, 10 Dec 2026): the meeting (Tola reads the notes), decisions and actions (the PM
# confirms), the draft, the PMO Lead's review (client minutes only) and send (client minutes only; the factory's check is the send's own).
# Native: factory_minutes.report (confirmation, draft, publication, complete).
def _minutes_audience(work, version):
    """Who the minutes are for: the draft's audience, else the one chosen at the start (the work's request holds only the meeting
    reference, so reading it from there made the client review and publish steps look "not on this path")."""
    if version is not None:
        return version.audience
    import json
    try:
        return json.loads(work.source_head.body).get('audience')
    except (AttributeError, TypeError, ValueError):
        return None


@line('pmo-minutes/v1',
      agent('meeting', 'The meeting', 'Tola', 'reading the meeting notes'),
      Station('actions', 'Decisions & actions', PERSON, 'the person who records meetings', 'Check Tola’s decisions and actions, then confirm them.',
              'confirm the decisions and actions', 'minutes', 'Go to the decisions and actions'),
      agent('draft', 'Draft minutes', 'Tola', 'drafting the minutes'),
      Station('review', 'PMO Lead review', PERSON, 'the PMO Lead', 'Review the minutes before they go to the client, then approve or return them.',
              'review the minutes', 'minutes', 'Go to the review'),
      auto('send', 'Send', 'sending the minutes', 'the configured publisher'))
def _minutes(work, row):
    panel = row['minutes']
    stage = panel['native']['stage']
    binding = panel['document']
    version = binding.version if binding else None
    client = _minutes_audience(work, version) == 'client'
    confirmed = stage != 'confirmation' or bool(panel['confirmation'])
    # internal minutes have no review or send: they are filed, and the factory's check finishes the line, so the draft is done only then
    return {'meeting': bool(panel.get('extraction')) or investigated(work) or confirmed, 'actions': confirmed,
            'draft': stage == 'complete' or (stage == 'publication' and not panel['native'].get('review_request_needed')) if client else stage == 'complete',
            'review': (stage == 'complete' or approved(version) or bool(panel['jobs'])) if client else SKIP,
            'send': (stage == 'complete' or any(job.status == 'confirmed' for job in panel['jobs'])) if client else SKIP}


# Issue follow-up (pmo-issues/v1). Board: L06 Log an issue (3 stations, 10 Dec 2026). The issue is logged before the work starts, so
# station 1 is Tola reading it; the owner acknowledges and reports; the PM's closure is the factory's own check (verified).
@line('pmo-issues/v1',
      agent('investigate', 'The issue', 'Tola', 'reading the issue'),
      Station('owner', 'Owner acknowledges and reports', PERSON, 'the issue’s owner', 'Acknowledge the issue and report your progress, with proof.',
              'acknowledge the issue and report progress', 'issue-followup', 'Go to the issue'),
      Station('close', 'Close', PERSON, 'the project’s PM', 'Check the issue is resolved, then close it.', 'close the issue', 'issue-followup', 'Go to the issue'))
def _issues(work, row):
    panel = row['issues']
    issue = panel.get('issue')
    status = issue.current.status if issue is not None else (panel.get('native') or {}).get('status')   # the issue's own record, even when the reading failed
    # the stations follow the issue's own status, never "a response exists" or the work's verified check: Acknowledge, Started and
    # Progress updates keep the line with the owner; the owner's resolution moves it to Close; only the closure log (Closed) finishes it.
    # An update moves the work to a new source, so any finished reading by Tola counts for station 1.
    return {'investigate': panel.get('investigation') is not None or investigated(work),
            'owner': status in ('Resolved', 'Closed'), 'close': status == 'Closed'}


# Change request (pmo-change/v1). Board: L07 Request a change (7 stations, 10 Dec 2026). The change is logged before the work starts, so
# station 1 is always done; the go-live note is part of Execution and evidence; the factory's own check is Close's finish.
# Native: factory_change.report (impact, authorization, notice, execution, go_live, signatures, complete).
CHANGE_ORDER = ('impact', 'authorization', 'notice', 'execution', 'go_live', 'signatures', 'complete')


@line('pmo-change/v1',
      Station('change', 'The change', PERSON, 'the project’s PM', 'Check the change, then confirm it.', 'confirm the change', 'change', 'Go to the change'),
      Station('impact', 'Impact', PERSON, 'Engineering, QA, Infra and Security (recorded by the PM)', 'Record each team’s impact on cost, time and the client.',
              'record their impact', 'change', 'Go to the impact'),
      Station('decide', 'Decide', PERSON, 'the deciders', 'Record each decider’s decision on the change, with proof.', 'decide the change',
              'change', 'Go to the decisions'),
      Station('authorize', 'Authorise', PERSON, 'the change authoriser', 'Authorise the decided change.', 'authorise the change', 'change', 'Go to the authorisation'),
      Station('notice', 'Change notice', PERSON, 'the PMO Lead', 'Review the change notice, then approve or return it.', 'review the change notice',
              'change', 'Go to the notice'),
      Station('execution', 'Execution and evidence', PERSON, 'the PM with Engineering and QA', 'Record the change being carried out, with proof.',
              'record the execution evidence', 'change', 'Go to the execution'),
      Station('close', 'Close with signatures', PERSON, 'the PM', 'Record the PM’s and the client’s signatures to close the change.', 'close the change',
              'change', 'Go to the closure'))
def _change(work, row):
    from apps.pmo import changes
    panel = row['change']
    stage = panel['status']['stage']
    at = CHANGE_ORDER.index(stage) if stage in CHANGE_ORDER else -1
    decided = at > 1
    if at == 1:
        try:
            changes.authorization_inputs(work.case, panel['version'])
            decided = True
        except UNREADABLE:
            pass
    return {'change': True, 'impact': at > 0, 'decide': decided, 'authorize': at > 1, 'notice': at > 2, 'execution': at > 4}


# Emergency change (pmo-emergency/v1). Board: L12 Emergency (5 stations, 10 Dec 2026). Tola's investigation is the first station; the
# preauthorisation decision and the explicit authorisation are one station; recording the outcome and its mandatory review are one;
# the retrospective decisions (with the reconciliation) are one; Tola's report, its review and the publication check are the last.
# Native: factory_emergency.report (preauthorization or refused, implementation, retrospective, report, complete).
@line('pmo-emergency/v1',
      agent('happened', 'What happened', 'Tola', 'investigating the incident and the change'),
      Station('preauth', 'Preauthorise', PERSON, 'the Incident Lead, Engineering Lead or CTO', 'Decide whether the emergency change may go ahead.',
              'decide on the emergency change', 'emergency', 'Go to the decision'),
      Station('outcome', 'Outcome', PERSON, 'the emergency authoriser, then the recorder and the reviewer',
              'Record what was actually implemented and when, then confirm it.', 'record and confirm what was implemented', 'emergency', 'Go to the outcome'),
      Station('retro', 'Retrospective decision', PERSON, 'the Product or Engineering Lead', 'Record the retrospective decision.', 'decide the retrospective',
              'emergency', 'Go to the retrospective'),
      Station('report', 'Report', PERSON, 'Tola, then the PMO Lead', 'Review the retrospective report, then approve or return it.',
              'draft and review the retrospective report', 'emergency', 'Go to the review'))
def _emergency(work, row):
    from apps.pmo.emergency_models import EmergencyReview
    panel = row['emergency']
    status = panel['status']
    stage = status['stage']
    later = stage in ('retrospective', 'report', 'complete')
    reviewed = later and EmergencyReview.objects.filter(outcome_id=status.get('outcome')).exists()
    return {'happened': investigated(work) or stage not in ('source', 'preauthorization', 'refused'),
            'preauth': stage in ('implementation', 'retrospective', 'report', 'complete'),
            'outcome': reviewed or stage in ('report', 'complete'), 'retro': stage in ('report', 'complete'),
            'report': stage == 'complete'}


# Escalation (pmo-escalation/v1). Board: L09 Escalation (5 stations, 10 Dec 2026): the problem (the one-step start, then Tola reading the issue's
# record), the decision, the PM's draft check and send for review, the PMO Lead's review, and the send with its confirmation. The delivery check
# and the factory's own verification belong to the Send station. Native: factory_escalation.report (decision, returned, not_escalated,
# communication, complete). A decision not to escalate ends the line: the later stations are not on its path.
@line('pmo-escalation/v1',
      agent('problem', 'The problem', 'Tola', 'reading the problem'),
      Station('decide', 'Decide to escalate', PERSON, 'the project’s PM or a PMO Lead', 'Decide whether to escalate this to the client.',
              'decide whether to escalate', 'escalation', 'Go to the decision'),
      Station('draft', 'Draft the message', PERSON, 'the project’s PM', 'Check Tola’s draft, then send it for review.',
              'check the draft and send it for review', 'escalation', 'Go to the draft'),
      Station('review', 'Review', PERSON, 'the PMO Lead', 'Review the communication, then approve or return it.',
              'review the communication', 'escalation', 'Go to the review'),
      Station('send', 'Send and confirm', PERSON, 'the project’s PM', 'Send the approved note, then record who it went to.',
              'send the note and confirm it', 'escalation', 'Go to the record'))
def _escalation(work, row):
    panel = row['escalation']
    stage = (panel.get('native') or {}).get('stage')
    if stage == 'not_escalated':
        return {'problem': True, 'decide': True, **dict.fromkeys(('draft', 'review', 'send'), SKIP)}
    version = panel['document']
    talking = stage in ('communication', 'complete')
    client = (panel.get('native') or {}).get('request') is not None and work.request.get('target') == 'Client'
    # An internal note needs no client decision, and no review when its template says so (a client note is always reviewed).
    reviewless = version is not None and version.audience != 'client' and version.template.definition.get('internal_review_required') is False
    mode = panel['sending']
    rework = panel.get('rework')
    # the PM's own step: the draft is checked and sent for review (or, after a return, written again) before the review can start
    drafted = talking and version is not None and not (panel.get('review_request_needed') and not reviewless) and not (rework and not rework['asked'])
    # 9 Dec 2026: where sending is not set up the PM records the send; that record is the 'send' station and there is no delivery check
    sent = mode['sent'] is not None if mode['mode'] == 'record' else sending(panel['jobs'], panel['receipts'])['publish']
    return {'problem': investigated(work) or talking, 'decide': talking if client else SKIP, 'draft': drafted,
            'review': SKIP if reviewless else stage == 'complete' or talking and (approved(version) or bool(panel['jobs'])), 'send': sent}


# --- Delivery lines ----------------------------------------------------------------------------------------------------------

# Planning (planning/v1). Board: L05 Planning (3 stations, 10 Dec 2026). Tola's reading, the department requests and the readiness record
# are the first station's "Tola is working" state. The PM confirms Tola's plan from Costing (or, without Costing, the departments record
# their input), the PM agrees the baseline from the client-signed SOW, and the factory hands the plan to delivery. Native: factory_planning.eligible.
@line('planning/v1',
      Station('plan', 'Plan', PERSON, 'the project’s PM', 'Check Tola’s plan, then confirm it.', 'confirm the plan',
              'planning-owner-requests', 'Go to the plan'),
      Station('baseline', 'Baseline agreed', PERSON, 'the project’s PM', 'Record how the client agreed the baseline.', 'agree the baseline',
              'planning-owner-requests', 'Go to the baseline'),
      auto('handoff', 'Hand off to delivery', 'handing the plan to delivery'))
def _planning(work, row):
    from apps.pmo.models import DeliverySource
    requests = row.get('department_requests') or []
    plan = row.get('plan') or {}
    handed = DeliverySource.objects.filter(dossier__case=work.case, kind='scope_baseline', evidence__kind='planning_readiness',
                                           evidence__created_at__gte=work.created_at).exists()
    asked = bool(requests) and all(r['status'] == 'referenced_accepted' for r in requests)
    return {'plan': bool(plan.get('confirmed')) or asked or handed, 'baseline': bool(plan.get('baseline')) or handed, 'handoff': handed}


# Release readiness (delivery-release/v1). Board: L13 Release (3 stations, 10 Dec 2026): Tola's progress check of the release evidence, the PMO Lead's
# readiness decision (the Planning exit decision, with its native authority and independence checks) and recording the release. Preparing release
# readiness is the release recorder's first step on the last station. Native: factory_delivery.checks and prepared, pmo.delivery.release_observations.
@line('delivery-release/v1',
      agent('progress', 'Progress', 'Tola', 'checking the design, test and client testing evidence'),
      Station('decision', 'Readiness decision', PERSON, 'the PMO Lead', 'Review the release readiness, then approve it or return it.',
              'decide the release readiness', 'release-register', 'Go to the decision'),
      Station('release', 'Record the release', PERSON, 'the release recorder', 'Record the actual release with its proof.', 'record the release',
              'release-register', 'Go to the release'))
def _release(work, row):
    panel = row['delivery']
    decided = panel['checks'].get('planning_decision', {}).get('status') == 'ready'
    return {'progress': decided or panel['checks'].get('planning_sources', {}).get('status') == 'ready', 'decision': decided,
            'release': bool(panel.get('released'))}


# Go-live acceptance (delivery-go-live/v1). Board: L14 Go-live acceptance (4 stations, 10 Dec 2026): Tola's investigation and draft are
# the first station; Review, Send to the client and Signatures follow, with the factory's own verification finishing Signatures.
# Native: factory_go_live.projection.
@line('delivery-go-live/v1',
      agent('document', 'Go-live document', 'Tola', 'drafting the go-live document'),
      Station('review', 'Review', PERSON, 'the document reviewer', 'Review the go-live document, then approve or return it.',
              'review the go-live document', 'go-live-signoff', 'Go to the review'),
      auto('send', 'Send to the client', 'sending the go-live document to the client', 'the configured publisher'),
      Station('signatures', 'Signatures', PERSON, 'the PM', 'Record the PM’s and the client’s signatures with their proof.',
              'record the signatures', 'go-live-signoff', 'Go to the signatures'))
def _go_live(work, row):
    panel = row['go_live']
    version = panel['document']
    return {'document': version is not None,
            'review': approved(version) or panel['publication'] is not None or bool(panel.get('sent_record')),
            'send': bool(panel['delivery_complete'] or panel.get('sent_record')),
            'signatures': bool(panel['acceptance'])}


# Hypercare (delivery-hypercare/v1). Board: L15 Hypercare (2 stations, 10 Dec 2026): Observations (release, acceptance and stability
# readings) and Evaluate (hypercare criteria evaluation and verification). Native: factory_hypercare checks and assessment.
@line('delivery-hypercare/v1',
      Station('observations', 'Observations', PERSON, 'the PM, Engineering and Infrastructure',
              'Record the release, acceptance and stability observations.', 'record the hypercare observations',
              'stability', 'Go to the observations'),
      agent('evaluate', 'Evaluate', 'Tola', 'evaluating the stability observations'))
def _hypercare(work, row):
    panel = row['hypercare']
    ready = {name: check.get('status') == 'ready' for name, check in panel['checks'].items()}
    assessment = panel['assessment']
    return {'observations': (ready.get('release', False) and ready.get('acceptance', False) and ready.get('stability', False)) or assessment is not None,
            'evaluate': assessment is not None and assessment.snapshot.get('qualified') is True}


# Support handover (delivery-handover/v1). Board: L16 Support handover (4 stations, 10 Dec 2026): Handover pack, Review, Send, and
# Support acknowledges (finished by the factory's own verification). A project whose signed contract routes the handover itself
# skips Review and Send so the PM confirms Support's receipt.
@line('delivery-handover/v1',
      agent('pack', 'Handover pack', 'Tola', 'preparing the support handover pack'),
      Station('review', 'Review', PERSON, 'the document reviewer', 'Review the handover pack, then approve or return it.',
              'review the handover pack', 'support-replies', 'Go to the review'),
      auto('send', 'Send', 'sending the handover pack to Support', 'the configured publisher'),
      Station('ack', 'Support acknowledges', PERSON, 'Support', 'Record Support’s reply: received, or the gaps they found.',
              'acknowledge the handover', 'support-replies', 'Go to the acknowledgement'))
def _handover(work, row):
    panel = row['handover']
    if panel.get('contract_state'):
        return {'pack': True, 'review': SKIP, 'send': SKIP, 'ack': panel['contract_state'] in ('received', 'direct')}
    version, receipts = panel['document'], panel['receipts']
    return {'pack': version is not None,
            'review': approved(version) or panel['publication'] is not None,
            'send': bool(receipts),
            'ack': bool(receipts) and all(x['ack'] and x['ack'].data['status'] == 'received' for x in receipts)}


# Archive (delivery-archive/v1). Board: L17 Project archive (2 stations, 10 Dec 2026): Inventory (Tola's check of the project's
# artifacts) and Archive (the storage rule, archiving and verification). Native: factory_archive checks and assessed.
@line('delivery-archive/v1',
      agent('inventory', 'Inventory', 'Tola', 'checking the project’s artifacts'),
      Station('archive', 'Archive', PERSON, 'the project’s PM', 'Check the storage rule and archive the project’s artifacts.',
              'archive the project’s artifacts', 'archive-files', 'Go to the archive'))
def _archive(work, row):
    panel = row['archive']
    archived = panel['assessment'] is not None
    return {'inventory': investigated(work) or panel['checks'].get('storage', {}).get('status') == 'ready' or archived,
            'archive': archived}


# Closure (delivery-closure/v1). Board: L18 Project closure (4 stations, 10 Dec 2026): Closure report, Finance confirms, Closure
# decision and Closed (finished by the factory's own verification). Native: factory_closure.projection.
@line('delivery-closure/v1',
      agent('report', 'Closure report', 'Tola', 'preparing the closure report'),
      Station('finance', 'Finance confirms', PERSON, 'Finance', 'Confirm the milestone notifications and financial records.',
              'confirm the financial records', 'closure-checklist', 'Go to Finance confirmation'),
      Station('decision', 'Closure decision', PERSON, 'the PMO Lead', 'Review the closure report, then close the project or return it.',
              'decide on the closure', 'closure-checklist', 'Go to the decision'),
      auto('closed', 'Closed', 'finalising the closure', 'the configured PM operator'))
def _closure(work, row):
    panel = row['closure']
    decided = panel['decision'] is not None and panel['decision'].data['verdict'] == 'approve' and not panel['needs_correction']
    closed = panel['closure'] is not None
    checks = (panel['report'] or {}).get('checks') or ()
    finance_check = next((c for c in checks if c.get('key') == 'finance'), None)
    finance_ok = bool(closed or (panel['report'] or {}).get('ready_to_prepare')
                      or (finance_check is not None and finance_check.get('status') in ('current', 'recorded')))
    return {'report': investigated(work) or panel['document'] is not None or finance_ok or closed,
            'finance': finance_ok and (panel['document'] is not None or closed),
            'decision': decided or closed,
            'closed': closed}


# --- Finance and HR lines ----------------------------------------------------------------------------------------------------

# Invoice (pmo-finance/v1). Boards: F01 · Invoicing (design/canvas/pm-lines/project/F01-invoice-*; 14 Dec 2026): three stations,
# Prepare, Send and Paid. The factory's ten invoice steps (INVOICE_STEPS, the earlier LINE-pmo-finance board) run behind Prepare;
# Send and Paid read the invoice's recorded sends and its plain state (apps/finance/invoice_stations).
INVOICE_STEPS = (
    agent('evidence', 'Check the milestone evidence', 'Chidi', 'checking the milestone evidence'),
    Station('supply', 'Supply missing evidence', PERSON, 'whoever holds the information', 'Supply the information Chidi asked for.',
            'supply the missing information'),
    agent('match', 'Match to the PMO handoff', 'Chidi', 'matching the evidence to the PMO handoff'),
    agent('draft', 'Draft the invoice', 'Chidi', 'filling the invoice in from the signed SOW and the plan'),
    agent('packet', 'Review packet', 'Chidi', 'putting the invoice together for approval'),
    auto('route', 'Route to a reviewer', 'sending the invoice to the Finance Lead for approval'),
    Station('review', 'Review the invoice', PERSON, 'the Finance Lead', 'Check Chidi’s invoice, then approve it.', 'approve the invoice'),
    auto('issue', 'Issue & deliver', 'giving the invoice its number and filing it', 'the configured Finance executor'),
    auto('check', 'Check delivery', 'checking the invoice was filed'),
    verify('Verify receipts', 'checking the issue and filing receipts'))


def invoice_steps(work, row):
    """The factory's ten invoice steps for this work: {key: bool | SKIP}."""
    from apps.finance.models import InvoiceDelivery, InvoiceReview
    tasks = row.get('tasks', ())
    asked = [t for t in tasks if t.kind == 'factory_information']
    reviews = [t for t in tasks if t.kind == 'factory_review']
    drafted = work.invoice_id is not None
    verdict = InvoiceReview.objects.filter(invoice_id=work.invoice_id).order_by('-pk').values_list('verdict', flat=True).first() if drafted else None
    return {'evidence': investigated(work) or drafted, 'supply': all(t.status != 'open' for t in asked) if asked else SKIP,
            'match': drafted, 'draft': drafted, 'packet': bool(reviews), 'route': bool(reviews), 'review': verdict == 'approve',
            'issue': drafted and InvoiceDelivery.objects.filter(invoice_id=work.invoice_id).exists(),
            'check': False if uncertain(row.get('jobs')) else SKIP}


def invoice_step(work, row):
    """The factory step the invoice is at behind Prepare (a Station of INVOICE_STEPS), or None once all ten are done. The same walk
    as `progress`: the first step not done is the current one, and Verify receipts is done only when the work is verified."""
    try:
        done = invoice_steps(work, row)
    except UNREADABLE:
        done = {}
    done['verify'] = verified(work, row)
    steps = invoice_preparation_steps(work, row)
    return next((s for s in steps if done.get(s.key, False) not in (True, SKIP)), None)


@line('pmo-finance/v1',
      Station('prepare', 'Prepare', PERSON, 'the Finance Lead', 'Check Chidi’s invoice, then approve it.', 'approve the invoice',
              'invoice-stations', 'Go to the invoice'),
      Station('send', 'Send', PERSON, 'Finance', 'Send the invoice from PSL Factory, or record how you sent it.',
              'send the invoice to the client', 'invoice-stations', 'Go to the send'),
      Station('paid', 'Paid', PERSON, 'Finance', 'Record the client’s payment when it arrives.', 'record the client’s payment',
              'invoice-stations', 'Go to the payment'))
def _invoice(work, row):
    from apps.finance import invoice_stations
    return invoice_stations.done(work, row)


# Management accounts (finance-accounts/v1). Boards: FL3 Management accounts (14 Dec 2026), eight stations. Native: factory_accounting.snapshot.
# Line up (Chidi's mapping; Send for review records the person's choices), Adjustments, the Finance reviewer's Review, then Notes, Balance
# sheet, Budget and Income breakdown (what a person records, apps/finance/accounts_stations), and Publish (the Finance Lead's decision, then
# the factory's sending and receipt check). A work that was never lined up through the stations (no record) keeps the older three-step walk:
# its Adjustments and later stations count as done once the reviews are.
@line('finance-accounts/v1',
      agent('lineup', 'Line up', 'Chidi', 'lining up the accounts'),
      Station('adjustments', 'Adjustments', PERSON, 'Finance', 'Check the reporting adjustments Chidi read, then save them.',
              'save the adjustments', 'accounting', 'Go to the adjustments'),
      Station('review', 'Review', PERSON, 'the Finance reviewer', 'Review the source, settings, adjustments or output in your task.',
              'review the accounts', 'accounting', 'Go to the review'),
      Station('notes', 'Notes', PERSON, 'Finance', 'Check Chidi’s notes, then save them for review.', 'save the notes', 'accounting', 'Go to the notes'),
      Station('balance', 'Balance sheet', PERSON, 'Finance', 'Check the balance sheet, then save the draft.', 'save the balance sheet', 'accounting',
              'Go to the balance sheet'),
      Station('budget', 'Budget', PERSON, 'Finance', 'Check the budget against November, then import it.', 'import the budget', 'accounting', 'Go to the budget'),
      Station('breakdown', 'Income breakdown', PERSON, 'Finance', 'Check the income by client, then save it.', 'save the income breakdown', 'accounting',
              'Go to the income breakdown'),
      Station('verify', 'Publish', PERSON, 'the Finance Lead', 'Publish the accounts. The factory then sends the PDF and checks each receipt.',
              'publish the accounts', 'accounting', 'Go to the publish'))
def _accounts(work, row):
    accounting = row['accounting']
    state = accounting['state']
    saved = accounting.get('stations') or set()
    reviews = state['reviews']
    reviewed = bool(reviews) and all(r['review']['valid'] for r in reviews)
    worked = 'lineup' in saved
    return {'lineup': worked or reviewed, 'adjustments': 'adjustments' in saved or (not worked and reviewed), 'review': reviewed,
            'notes': 'notes' in saved or (not worked and reviewed), 'balance': 'balance' in saved or (not worked and reviewed),
            'budget': 'budget' in saved or (not worked and reviewed), 'breakdown': 'breakdown' in saved or (not worked and reviewed),
            'verify': bool(state['document'])}


# Income detail and schedule inventory (finance-schedules/v1). Board: LINE-finance-schedules, and for the inventory FL5 (14 Dec 2026): Inventory,
# Ask the owners, Waiting for evidence, then the native review and the factory's check. Chidi's reading is the first station's working state.
# Native: factory_schedules.report (preparation, rebuild, returned, withdrawn, output_review, complete); the person's recordings:
# finance_line_records ('inventory', 'requests'). An income detail keeps the line's own five stations (INCOME_STATIONS).
INCOME_STATIONS = (
    agent('investigate', 'Investigate', 'Chidi', 'investigating the supplied detail'),
    auto('prepare', 'Prepare the schedule', 'preparing the schedule', 'the schedules preparer'),
    Station('review', 'Review the schedule', PERSON, 'the schedules reviewer', 'Review the schedule, then approve or return it.',
            'review the schedule', 'schedules-stations', 'Go to the review'),
    verify(),
    Station('export', 'Export (optional)', PERSON, 'the Finance adjuster', 'Export the verified schedule if you need it.', 'export the schedule',
            'schedules-stations', 'Go to the schedule'))


@line('finance-schedules/v1',
      Station('inventory', 'Inventory', PERSON, 'the Finance Lead', 'Check Chidi’s inventory of the other schedules, then save it.', 'save the inventory',
              'schedules-stations', 'Go to the inventory'),
      Station('ask', 'Ask the owners', PERSON, 'the Finance Lead', 'Check Chidi’s requests, change the words, then send them.', 'send the requests to the owners',
              'schedules-stations', 'Go to the requests'),
      Station('wait', 'Waiting for evidence', PERSON, 'the schedule owners', 'Remind the owners who have not answered.', 'send what they were asked for',
              'schedules-stations', 'Go to the evidence'),
      Station('review', 'Review the schedule', PERSON, 'the schedules reviewer', 'Review the schedule, then approve or return it.',
              'review the schedule', 'schedules-stations', 'Go to the review'),
      verify(),
      Station('export', 'Export (optional)', PERSON, 'the Finance adjuster', 'Export the verified schedule if you need it.', 'export the schedule',
              'finance-schedule', 'Go to the schedule'))
def _schedules(work, row):
    panel = row['schedules']
    stage = (panel.get('native') or {}).get('stage')
    if (work.request or {}).get('kind') == 'income':
        return {'investigate': investigated(work) or panel['schedule'] is not None, 'prepare': stage in ('output_review', 'complete', 'withdrawn'),
                'review': stage == 'complete', 'export': SKIP}
    from . import finance_line_records as records
    prepared = stage in ('output_review', 'complete')
    saved, asked = records.latest(work, 'inventory') is not None, records.latest(work, 'requests') is not None
    finished = stage == 'complete'
    sent = {r['schedule'] for r in (records.said(records.latest(work, 'requests')) or {}).get('payload', {}).get('requests', [])}
    answered = bool(sent) and sent <= set(records.replies(work))
    return {'inventory': saved or finished, 'ask': asked or finished, 'wait': prepared or answered, 'review': stage == 'complete', 'export': SKIP}


# Fixed asset schedule (finance-ppe/v1). Boards: FL4 Fixed assets (14 Dec 2026): Register, Review the register, Schedule, Review the schedule,
# Reviewed. Chidi's check of the register is the first station's working state; the person records that they checked it
# (finance_line_records 'register'). Native: factory_ppe.report (source_review, basis_review, returned, calculation, output_review, complete).
@line('finance-ppe/v1',
      Station('register', 'Register', PERSON, 'the Finance preparer', 'Check Chidi’s register, add any missing dates, then send it for review.',
              'check the asset register and send it for review', 'ppe-stations', 'Go to the register'),
      Station('review_register', 'Review the register', PERSON, 'the PPE reviewer', 'Review the asset register (and its dates if unclear), then approve or return it.',
              'review the asset register', 'ppe-stations', 'Go to the review'),
      auto('prepare', 'Schedule', 'preparing the asset schedule', 'the PPE preparer'),
      Station('review', 'Review the schedule', PERSON, 'the PPE reviewer', 'Review the asset schedule, then approve or return it.',
              'review the asset schedule', 'ppe-stations', 'Go to the review'),
      auto('verify', 'Reviewed', 'checking the reviewed schedule'))
def _ppe(work, row):
    from . import finance_line_records as records
    panel = row['ppe']
    stage = (panel.get('native') or {}).get('stage')
    scheduled = stage in ('calculation', 'output_review', 'complete') or stage == 'returned' and panel['schedule'] is not None
    sent = records.latest(work, 'register') is not None
    return {'register': scheduled or sent and stage != 'returned', 'review_register': scheduled,
            'prepare': stage in ('output_review', 'complete'), 'review': stage == 'complete'}


# Cash forecast (finance-forecast/v1). Boards: FL8 Cash forecast (14 Dec 2026): Money in and out, Opening cash, Review the forecast, Internal and
# group versions, Record the actuals, Roll forward. Chidi's reading is the first station's working state and the calculation follows the
# second station's record. The group review is on the group audience's own work. Native: factory_forecast (source, calculate, rework, review,
# group_policy, group_review, publication, complete); the person's recordings: finance_line_records ('inputs', 'opening').
FORECAST_ORDER = ('source', 'calculate', 'rework', 'review', 'group_policy', 'group_review', 'publication', 'complete')


@line('finance-forecast/v1',
      Station('inputs', 'Money in and out', PERSON, 'the forecast preparer', 'Check Chidi’s cash in and out, then save the inputs.', 'save the inputs',
              'forecast-stations', 'Go to the inputs'),
      Station('opening', 'Opening cash', PERSON, 'the forecast preparer', 'Check Chidi’s opening cash, then save it.', 'save the opening cash',
              'forecast-stations', 'Go to the opening cash'),
      Station('review', 'Review the forecast', PERSON, 'the forecast reviewer', 'Review the forecast, then approve or return it.',
              'review the forecast', 'forecast-stations', 'Go to the forecast'),
      Station('versions', 'Internal and group versions', PERSON, 'the Finance Lead', 'Check the internal version, then review the group version if there is one.',
              'review the internal and group versions', 'forecast-stations', 'Go to the versions'),
      Station('actuals', 'Record the actuals', PERSON, 'Finance', 'Record what actually happened and match it to the forecast.',
              'record and match the actuals', 'forecast-stations', 'Go to the actuals'),
      Station('roll', 'Roll forward', PERSON, 'the Finance Lead', 'Roll the unsettled items into the next forecast.', 'roll the items forward',
              'forecast-stations', 'Go to the roll'))
def _forecast(work, row):
    from . import finance_line_records as records
    panel = row['forecast']
    status = panel['status']
    at = FORECAST_ORDER.index(status['stage']) if status.get('stage') in FORECAST_ORDER else -1
    saved, opened = records.latest(work, 'inputs') is not None, records.latest(work, 'opening') is not None
    after = verified(work, row)
    run = panel.get('run')
    return {'inputs': saved or at > 3, 'opening': opened or at > 3, 'review': at > 3, 'versions': after,
            'actuals': after and bool(run is not None and run.result.get('actuals')), 'roll': False} | (
                {'actuals': SKIP, 'roll': SKIP} if status.get('audience') == 'group' else {})


# Ledger source reference (finance-ledger/v1). Boards: FL2 Ledger (14 Dec 2026): Check a transaction, Review the check. Native: factory_ledger
# (capture, observation, review, complete, held). Chidi reading the supplied reference is the working state of the first station. Trial balance,
# Business units and Review unit totals follow it on records a person makes (apps/finance/ledger_stations); the native verification of the
# reference does not wait for them, so they are read from those records and not from the work's status.
@line('finance-ledger/v1',
      Station('observe', 'Check a transaction', PERSON, 'the ledger verifier', 'Look the reference up in QuickBooks, then confirm what you saw.',
              'look up and confirm the reference', 'incumbent-reference', 'Go to the check'),
      Station('review', 'Review the check', PERSON, 'the ledger reviewer', 'Review the confirmed check, then approve it or send it back.',
              'review the check', 'incumbent-reference', 'Go to the review'),
      Station('trial', 'Trial balance', PERSON, 'the Finance preparer', 'Check Chidi’s read of the trial balance, then accept it.',
              'accept the trial balance', 'ledger-stations', 'Go to the trial balance'),
      Station('units', 'Business units', PERSON, 'the Finance preparer', 'Check Chidi’s business unit proposals, then send them for review.',
              'send the unit proposals for review', 'ledger-stations', 'Go to the business units'),
      Station('unitreview', 'Review unit totals', PERSON, 'the BU reviewer', 'Review the unit totals, then approve them or send them back.',
              'review the unit totals', 'ledger-stations', 'Go to the review'))
def _ledger(work, row):
    stage = (row['ledger'].get('native') or {}).get('stage')
    later = (row.get('ledger_flow') or {}).get('done') or {}
    # a month to be checked again is back at the first station, where the button is, however far the earlier check went
    return {'observe': stage in ('review', 'complete') and not row.get('books_changed'), 'review': stage == 'complete', 'trial': bool(later.get('trial')),
            'units': bool(later.get('units')), 'unitreview': bool(later.get('unitreview'))}


# Business-unit report (finance-bu/v1). Boards: FL7 Business-unit report (8 stations, 14 Dec 2026): Revenue split, Costs and shared costs,
# Totals against accounts, Year to date, Chart and commentary, Review the report, Publish, and Scope change (any time). Chidi's reading
# is each station's "Chidi is working" state. Native: factory_bu.report (source_review, calculate, result_review or historical_review,
# disclosure_held or publish, receipt, complete); Year to date, Chart and commentary, the report review and Scope change are saved by
# people (apps/workflows/finance_station_records) because PSL's rules for them are not set.
BU_AT = {'source_review': 1, 'calculate': 2, 'result_review': 3, 'historical_review': 3, 'disclosure_held': 4, 'publish': 4, 'receipt': 5,
         'complete': 6}
BU_PANEL = 'bu-stations'


def _bu_station(key, label, role, act, wait, button):
    return Station(key, label, PERSON, role, act, wait, BU_PANEL, button)


@line('finance-bu/v1',
      _bu_station('revenue', 'Revenue split', 'the Finance Lead', 'Check Chidi’s revenue split, decide any open account, then save it.',
                  'save the revenue split', 'Go to the revenue split'),
      _bu_station('costs', 'Costs and shared costs', 'the Finance preparer', 'Check Chidi’s costs and shared costs, then calculate the totals.',
                  'calculate the cost totals', 'Go to the costs'),
      _bu_station('totals', 'Totals against accounts', 'the BU reviewer', 'Review the totals against the accounts, then approve or return them.',
                  'review the totals', 'Go to the review'),
      _bu_station('ytd', 'Year to date', 'the Finance Lead', 'Check the year to date, then save it as a draft.', 'save the year to date',
                  'Go to the year to date'),
      _bu_station('chart', 'Chart and commentary', 'the Finance Lead', 'Check Chidi’s chart and commentary, then save the draft.',
                  'save the chart and commentary', 'Go to the chart'),
      _bu_station('review', 'Review the report', 'the BU reviewer', 'Review the report, then approve or return it.', 'review the report',
                  'Go to the review'),
      _bu_station('publish', 'Publish', 'the BU publisher', 'Publish the reviewed report to its recipients.', 'publish the report',
                  'Go to the publication'),
      _bu_station('scope', 'Scope change', 'the Finance Lead', 'Decide the reporting change that came in, or leave it.',
                  'decide the reporting change', 'Go to the scope change'))
def _bu(work, row):
    at = BU_AT.get(row.get('bu_stage') or (row.get('bu_observation') or {}).get('stage'), 0)
    saved = row.get('finance_saved') or {}
    scope = saved.get('scope')
    return {'revenue': at > 1, 'costs': at > 2, 'totals': at > 3, 'ytd': bool(saved.get('ytd')), 'chart': bool(saved.get('chart')),
            'review': bool(saved.get('report_review')), 'publish': at > 5, 'scope': SKIP if scope is None else scope == 'decided'}


# Payroll costs (finance-payroll/v1, restricted). Boards: FL6 Payroll costs (7 stations, 14 Dec 2026): Combine the files, Match to HR,
# Review the match, Review the totals, Publish the totals, BU staff costs and Other staff costs. Chidi's reading is each station's
# "Chidi is working" state. Native: factory_payroll.report (input_review, combine, combine_review, match, match_review, aggregate,
# aggregate_review, publish, receipt, complete); the reviewer's approval of the files and the combined sheet is part of Combine the files.
# BU staff costs and Other staff costs are saved by people (apps/workflows/finance_station_records).
PAYROLL_ORDER = ('input_review', 'combine', 'combine_review', 'match', 'match_review', 'aggregate', 'aggregate_review', 'publish',
                 'receipt', 'complete')
PAYROLL_PANEL = 'payroll-stations'


def _payroll_station(key, label, role, act, wait, button):
    return Station(key, label, PERSON, role, act, wait, PAYROLL_PANEL, button)


@line('finance-payroll/v1',
      _payroll_station('combine', 'Combine the files', 'the payroll preparer', 'Check Chidi’s combined sheet, then combine the files.',
                       'combine the files', 'Go to the combined sheet'),
      _payroll_station('match', 'Match to HR', 'the payroll preparer', 'Check Chidi’s match to HR’s staff list, then send it for review.',
                       'send the match for review', 'Go to the match'),
      _payroll_station('match_review', 'Review the match', 'the payroll reviewer', 'Review the staff match, then approve or return it.',
                       'review the match', 'Go to the review'),
      _payroll_station('totals_review', 'Review the totals', 'the payroll reviewer', 'Review the totals, then approve or return them.',
                       'review the totals', 'Go to the review'),
      _payroll_station('publish', 'Publish the totals', 'the payroll publisher', 'Publish the reviewed totals to their recipients.',
                       'publish the totals', 'Go to the publication'),
      _payroll_station('bu_costs', 'BU staff costs', 'the Finance Lead', 'Check the staff costs for the BU report, then add them to the draft.',
                       'add the staff costs to the BU report draft', 'Go to the staff costs'),
      _payroll_station('other_costs', 'Other staff costs', 'the Finance Lead', 'Check the shared staff costs. Rules PSL has not set stay held.',
                       'save the other staff costs', 'Go to the other staff costs'))
def _payroll(work, row):
    stage = row.get('payroll_stage') or (row.get('payroll') or {}).get('stage')
    at = PAYROLL_ORDER.index(stage) if stage in PAYROLL_ORDER else 2 if stage in ('draft_match', 'draft_match_held') else -1
    saved = row.get('finance_saved') or {}
    return {'combine': at > 2, 'match': at > 4 or (at > 3 and bool(saved.get('match'))), 'match_review': at > 4, 'totals_review': at > 6,
            'publish': at > 7, 'bu_costs': bool(saved.get('bu_costs')), 'other_costs': bool(saved.get('other_costs'))}

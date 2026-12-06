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


def line(definition, *stations):
    """Registers a line's stations and the function that reads which are done: derive(work, row) -> {key: bool | SKIP}."""
    def register(derive):
        LINES[definition] = (stations, derive)
        return derive
    return register


def agent(key, label, name, wait):
    return Station(key, label, AGENT, name, f'Continue the background work (More) so {name} can carry on.', wait)


def auto(key, label, wait, role='the factory'):
    return Station(key, label, AUTO, role, 'Continue the background work (More) so the factory can carry on.', wait)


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

def progress(work, row):
    """The line's stations in order, each 'done', 'current', 'todo' or 'skipped', and the current key (None: all done).
    None for a line with no registered stations."""
    entry = LINES.get(work.definition)
    if entry is None:
        return None
    stations, derive = entry
    try:
        done = derive(work, row)
    except UNREADABLE:
        done = {}
    # the factory's own check finishes the line: the 'verify' station (or, on a line with none, the last one) is done only when
    # the work is verified and nothing it relied on has changed
    last = 'verify' if any(s.key == 'verify' for s in stations) else stations[-1].key
    if done.get(last) != SKIP:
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
        rows.append({'key': s.key, 'label': s.label, 'role': s.role, 'agent': s.kind == AGENT, 'status': status})
    return rows, current


def _step(text, for_you=False, target=None, button=None):
    return {'text': text, 'for_you': for_you, 'target': target, 'button': button}


def next_step(work, row, current, panels):
    """What this reader does now, in plain words: {text, for_you, target, button}. `panels` are the work page's panel keys.

    for_you is the presentation row's `needs_me`: the line's own permission and assignment answer for this reader."""
    stations, _ = LINES[work.definition]
    if work.status == 'cancelled':
        return _step('This work was stopped. Its history is kept below.')
    if work.status == 'followup_needed':
        return _step('This work was stopped after its result went out. Follow it up from the delivered record.')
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
    mine = bool(row.get('needs_me'))
    if not mine:
        if station.kind == AGENT:
            return _step(f'{station.role} is {station.wait}. Nothing is needed from you now.')
        if station.kind == AUTO:
            return _step(f'The factory is {station.wait}. Nothing is needed from you now.')
        return _step(f'Waiting for {station.role} to {station.wait}.')
    target = station.panel if station.panel in panels else None
    return _step(station.act, True, target, station.button if target else None)


# --- Pre-sale lines ----------------------------------------------------------------------------------------------------------

# Costing (commercial/v1): PR #262's stations (apps/pmo/commercial_stations.STATIONS, agreed 5 Dec 2026) with the SOW review as its
# own station as LINE-commercial draws it ("Review the SOW", PMO Lead). A line in PSL's layout reads them richer from its SOW read.
@line('commercial/v1',
      Station('scope', 'Scope', PERSON, 'the project’s PM', 'Ask Tola to propose the scope, then check and confirm it.', 'confirm the scope', 'sow', 'Go to the scope'),
      Station('estimates', 'Estimates', PERSON, 'the project’s PM', 'Record the team leads’ days per role with proof, then the milestones by week.',
              'record the team leads’ estimates', 'sow', 'Go to the estimates'),
      auto('costing', 'Costing', 'calculating the cost from PSL’s rate card'),
      Station('split', 'Price & billing split', PERSON, 'the project’s PM', 'Propose the billing split: the stages and when each is billed, adding up to 100%.',
              'propose the billing split', 'sow', 'Go to the billing split'),
      Station('approvals', 'Approvals', PERSON, 'the approvers', 'Check the price and billing split, then approve, return or refuse.',
              'approve the price and billing split', 'commercial-decisions', 'Go to the approval'),
      Station('bid', 'Bid outcome', PERSON, 'the client', 'Record the client’s decision on the bid.', 'decide on the bid'),
      Station('sow', 'SOW', PERSON, 'the project’s PM', 'Check and save the SOW overview so Tola can draft the SOW.', 'prepare the SOW', 'sow', 'Go to the SOW'),
      Station('review', 'SOW review', PERSON, 'the PMO Lead', 'Review the SOW before it goes to the client: approve, return or refuse it.',
              'review the SOW', 'commercial-decisions', 'Go to the SOW review'),
      Station('signs', 'Client signs', PERSON, 'the client', 'Record the client’s signature on the SOW.', 'sign the SOW', 'commercial-response', 'Go to the client’s response'))
def _costing(work, row):
    from apps.pmo import commercial_intake
    from apps.pmo import commercial_stations as stations
    from . import factory_commercial
    try:
        data = commercial_intake.read(work.actor, work.case, commercial_intake.latest(work.case)) or {}
    except UNREADABLE:
        data = {}
    rows, _ = stations.progress(work.case, data, factory_commercial.proposal(work), factory_commercial.document(work))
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


# Engagement (engagement/v1). Board: LINE-engagement (6 steps). Native: factory_engagement.native.
@line('engagement/v1',
      agent('investigate', 'Investigate', 'Tola', 'reading the engagement and its sources'),
      agent('packet', 'Planning packet', 'Tola', 'building the planning packet (unknowns are kept)'),
      Station('assign', 'Assign the PM', PERSON, 'the engagement assigner', 'Record the project’s accountable PM.', 'assign the PM',
              'engagement', 'Go to the engagement'),
      auto('planning', 'Start planning', 'starting the planning line'),
      Station('register', 'Register', PERSON, 'the engagement registrar', 'Register the engagement with its plan evidence.', 'register the engagement',
              'engagement', 'Go to the registration'),
      verify())
def _engagement(work, row):
    state = row['engagement']
    if state.get('changed'):
        return {}
    return {'investigate': investigated(work) or bool(state['planning_packet']), 'packet': bool(state['planning_packet']),
            'assign': bool(state['assignment']), 'planning': bool(state['planning_work']), 'register': bool(state['registration'])}


# --- PMO lines ---------------------------------------------------------------------------------------------------------------

# Weekly client report (pmo-weekly-report/v1). Board: LINE-pmo-weekly-report (7 steps).
@line('pmo-weekly-report/v1',
      auto('collect', 'Collect the week’s records', 'collecting the week’s meetings, actions, milestones, issues and changes'),
      Station('write', 'Write the update', PERSON, 'the PM', 'Write the status, risks, timeline and next steps, each citing a record.',
              'write the update', 'weekly-report', 'Go to the update'),
      agent('assemble', 'Assemble the report', 'Tola', 'assembling the report on the client template'),
      Station('review', 'PMO Lead review', PERSON, 'the PMO Lead', 'Review the report, then approve, return or refuse it.', 'review the report',
              'weekly-report', 'Go to the review'),
      auto('publish', 'Publish to the client', 'sending the report to the client', 'the configured publisher'),
      auto('check', 'Check delivery', 'checking whether the report arrived'),
      verify('Verify client receipts', 'checking the client’s receipts'))
def _weekly(work, row):
    panel = row['reporting']
    inputs = panel['data']['inputs']
    version = panel['document']
    return {'collect': bool(panel['data'].get('manifest')) or version is not None,
            'write': bool(inputs.get('content_id')) or version is not None, 'assemble': version is not None,
            'review': approved(version) or bool(panel['receipts']), **sending(panel['jobs'], panel['receipts'])}


# Leadership report (pmo-leadership-report/v1). Board: LINE-pmo-leadership-report (6 steps; the review is monthly only).
@line('pmo-leadership-report/v1',
      agent('gather', 'Gather the period’s records', 'Tola', 'gathering the period’s records'),
      agent('draft', 'Draft the report', 'Tola', 'drafting the report'),
      Station('review', 'Review', PERSON, 'the leadership reviewer', 'Review the report, then approve, return or refuse it.', 'review the report',
              'leadership-report', 'Go to the review'),
      auto('publish', 'Publish to recipients', 'sending the report to its recipients', 'the configured publisher'),
      auto('check', 'Check delivery', 'checking whether the report arrived'),
      verify('Verify recipient receipts', 'checking the recipients’ receipts'))
def _leadership(work, row):
    panel = row['reporting']
    version = panel['document']
    monthly = work.request.get('kind') != 'internal_tuesday'
    return {'gather': investigated(work) or version is not None, 'draft': version is not None,
            'review': (approved(version) or bool(panel['receipts'])) if monthly else SKIP, **sending(panel['jobs'], panel['receipts'])}


# Minutes (pmo-minutes/v1). Board: LINE-pmo-minutes (6 steps; the review is for client minutes only, and only published minutes
# are sent: "client minutes are published").
# Native: factory_minutes.report (confirmation, draft, publication, complete).
@line('pmo-minutes/v1',
      agent('suggest', 'Suggest decisions & actions', 'Tola', 'suggesting decisions and actions from the notes'),
      Station('confirm', 'Confirm decisions & actions', PERSON, 'the person who records meetings', 'Confirm the meeting’s decisions and actions.',
              'confirm the decisions and actions', 'minutes', 'Go to the minutes'),
      agent('draft', 'Draft the minutes', 'Tola', 'drafting the minutes'),
      Station('review', 'Review for the client', PERSON, 'the PMO Lead', 'Review the minutes before they go to the client, then approve or return them.',
              'review the minutes', 'minutes', 'Go to the review'),
      auto('publish', 'Publish', 'sending the minutes', 'the configured publisher'),
      verify())
def _minutes(work, row):
    panel = row['minutes']
    stage = panel['native']['stage']
    binding = panel['document']
    version = binding.version if binding else None
    client = work.request.get('audience') == 'client'
    confirmed = stage != 'confirmation' or bool(panel['confirmation'])
    return {'suggest': bool(panel.get('extraction')) or confirmed, 'confirm': confirmed, 'draft': stage in ('publication', 'complete'),
            'review': (stage == 'complete' or approved(version) or bool(panel['jobs'])) if client else SKIP,
            'publish': (stage == 'complete' or any(job.status == 'confirmed' for job in panel['jobs']))
            if client or work.request.get('publish') else SKIP}


# Issue follow-up (pmo-issues/v1). Board: LINE-pmo-issues (3 steps).
@line('pmo-issues/v1',
      agent('investigate', 'Investigate the issue', 'Tola', 'investigating the issue'),
      Station('owner', 'Owner acknowledges & reports', PERSON, 'the issue’s owner', 'Acknowledge the issue and report your progress, with proof.',
              'acknowledge the issue and report progress', 'issue-followup', 'Go to the issue'),
      verify('Verify the follow-up', 'checking the owner’s follow-up'))
def _issues(work, row):
    from .factory_issues import response
    panel = row['issues']
    native = panel.get('native') or {}
    return {'investigate': panel.get('investigation') is not None,
            'owner': bool(native.get('acknowledged')) and response(work) is not None}


# Change request (pmo-change/v1). Board: LINE-pmo-change (8 steps).
# Native: factory_change.report (impact, authorization, notice, execution, go_live, signatures, complete).
CHANGE_ORDER = ('impact', 'authorization', 'notice', 'execution', 'go_live', 'signatures', 'complete')


@line('pmo-change/v1',
      Station('impact', 'Assess impact', PERSON, 'Engineering, QA, Infra and Security (recorded by the PM)', 'Record each team’s impact on cost, time and the client.',
              'record their impact', 'change', 'Go to the impact'),
      Station('decide', 'Decide the change', PERSON, 'the deciders', 'Record each decider’s decision on the change, with proof.', 'decide the change',
              'change', 'Go to the decisions'),
      Station('authorize', 'Authorise', PERSON, 'the change authoriser', 'Authorise the decided change.', 'authorise the change', 'change', 'Go to the authorisation'),
      agent('notice', 'Change notice', 'Tola', 'drafting and sending the change notice'),
      Station('execution', 'Execution evidence', PERSON, 'the PM with Engineering and QA', 'Record the change being carried out, with proof.',
              'record the execution evidence', 'change', 'Go to the execution'),
      agent('golive', 'Go-live note', 'Tola', 'drafting and sending the go-live note'),
      Station('close', 'Close with signatures', PERSON, 'the PM', 'Record the PM’s and the client’s signatures to close the change.', 'close the change',
              'change', 'Go to the closure'),
      verify('Verify closure', 'checking the closure'))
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
    return {'impact': at > 0, 'decide': decided, 'authorize': at > 1, 'notice': at > 2, 'execution': at > 3, 'golive': at > 4, 'close': at > 5}


# Emergency change (pmo-emergency/v1). Board: LINE-pmo-emergency (7 steps).
# Native: factory_emergency.report (preauthorization or refused, implementation, retrospective, report, complete).
@line('pmo-emergency/v1',
      agent('investigate', 'Investigate', 'Tola', 'investigating the incident and the change'),
      Station('preauth', 'Preauthorise', PERSON, 'the Incident Lead, Engineering Lead or CTO', 'Decide whether the emergency change may go ahead.',
              'decide on the emergency change', 'emergency', 'Go to the decision'),
      Station('outcome', 'Authorise & record the outcome', PERSON, 'the emergency authoriser, then the recorder', 'Record what was actually implemented and when, with proof.',
              'record what was implemented', 'emergency', 'Go to the record'),
      Station('review', 'Review the outcome', PERSON, 'the reviewer', 'Review the recorded outcome, with proof.', 'review the outcome', 'emergency', 'Go to the review'),
      Station('retro', 'Retrospective decision', PERSON, 'the Product or Engineering Lead', 'Record the retrospective decision.', 'decide the retrospective',
              'emergency', 'Go to the retrospective'),
      agent('report', 'Draft the report', 'Tola', 'drafting the report'),
      auto('verify', 'Publish & verify', 'sending the report and checking its receipts'))
def _emergency(work, row):
    from apps.pmo.emergency_models import EmergencyReview
    panel = row['emergency']
    status = panel['status']
    stage = status['stage']
    later = stage in ('retrospective', 'report', 'complete')
    reviewed = later and EmergencyReview.objects.filter(outcome_id=status.get('outcome')).exists()
    return {'investigate': investigated(work) or stage not in ('source', 'preauthorization', 'refused'),
            'preauth': stage in ('implementation', 'retrospective', 'report', 'complete'), 'outcome': later,
            'review': reviewed or stage in ('report', 'complete'), 'retro': stage in ('report', 'complete'),
            'report': panel['document'] is not None}


# Escalation (pmo-escalation/v1). Board: LINE-pmo-escalation (7 steps). Native: factory_escalation.report (decision, returned,
# not_escalated, communication, complete). A decision not to escalate ends the line: the later stations are not on its path.
@line('pmo-escalation/v1',
      agent('investigate', 'Investigate', 'Tola', 'investigating the escalation'),
      Station('decide', 'Decide whether to escalate', PERSON, 'the PMO Lead', 'Decide whether to escalate this to the client.', 'decide whether to escalate',
              'escalation', 'Go to the decision'),
      agent('draft', 'Draft the communication', 'Tola', 'drafting the communication'),
      Station('review', 'Review the communication', PERSON, 'the PMO Lead', 'Review the communication, then approve, return or refuse it.',
              'review the communication', 'escalation', 'Go to the review'),
      auto('publish', 'Publish', 'sending the communication', 'the configured publisher'),
      auto('check', 'Check delivery', 'checking whether the communication arrived'),
      verify('Verify receipts', 'checking the recipients’ receipts'))
def _escalation(work, row):
    panel = row['escalation']
    stage = (panel.get('native') or {}).get('stage')
    if stage == 'not_escalated':
        return {'investigate': True, 'decide': True, **dict.fromkeys(('draft', 'review', 'publish', 'check', 'verify'), SKIP)}
    version = panel['document']
    talking = stage in ('communication', 'complete')
    return {'investigate': investigated(work) or talking, 'decide': talking, 'draft': talking and version is not None,
            'review': stage == 'complete' or talking and (approved(version) or bool(panel['jobs'])), **sending(panel['jobs'], panel['receipts'])}


# --- Delivery lines ----------------------------------------------------------------------------------------------------------

# Planning (planning/v1). Board: LINE-planning (6 steps). Native: factory_planning.eligible.
@line('planning/v1',
      agent('investigate', 'Investigate the packet', 'Tola', 'reading the planning packet'),
      auto('ask', 'Ask the departments', 'asking each department for its scope and estimates'),
      Station('record', 'Departments record input', PERSON, 'the department owners', 'Record your department’s input with its proof.',
              'record their input', 'planning-owner-requests', 'Go to your request'),
      agent('readiness', 'Prepare readiness', 'Tola', 'preparing the readiness record'),
      auto('handoff', 'Hand off to delivery', 'handing the plan to delivery'),
      verify())
def _planning(work, row):
    from apps.pmo.models import DeliverySource
    requests = row.get('department_requests') or []
    handed = DeliverySource.objects.filter(dossier__case=work.case, kind='scope_baseline', evidence__kind='planning_readiness',
                                           evidence__created_at__gte=work.created_at).exists()
    return {'investigate': investigated(work) or bool(requests), 'ask': bool(requests),
            'record': bool(requests) and all(r['status'] == 'referenced_accepted' for r in requests),
            'readiness': handed, 'handoff': handed}


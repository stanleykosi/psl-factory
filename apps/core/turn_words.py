"""Who is told "it is your turn" at each station of the PM lines, and the sentence they read.

One entry for every station of every PM line (apps/workflows/line_stations). A `Step` names who may be told, in tiers: the next
tier is asked only when nobody in the one before can act. Being named here never makes an alert on its own: the work page's own
answer for that person must also say it is their turn (apps/core/work_turns). A `Nobody` says why no one is told.

The sentences are fixed: no amount, no client name, no reason, nothing a person typed. "PSL to confirm" marks what is assumed.
"""
from collections import namedtuple

PM, PMO_LEAD, CEO, CTO = 'PM', 'PMO Lead', 'CEO', 'CTO'
ENGINEERING_LEAD, ENGINEERING, QA, PRODUCT = 'Engineering Lead', 'Engineering', 'QA', 'Product'
FINANCE_LEAD, ISSUE_OWNER, INCIDENT_LEAD = 'Finance Lead', 'issue owner', 'Incident Lead'
WHO = (PM, PMO_LEAD, CEO, CTO, ENGINEERING_LEAD, ENGINEERING, QA, PRODUCT, FINANCE_LEAD, ISSUE_OWNER, INCIDENT_LEAD)

# sentence: read by whoever acts. to: tiers of who may be told. review: when nobody can do it, the PMO Lead and the Admin are
# told. when(row): the station's own record says this is the person's step (required where an agent or the factory is named on the
# station, whose general "needs me" is ignored). record: the sentence for someone recording for a role that cannot sign in.
Step = namedtuple('Step', 'sentence to review when record', defaults=(False, None, None))
Nobody = namedtuple('Nobody', 'why')

TOLA = Nobody('Tola is working')
FACTORY = Nobody('the factory is working')
CLIENT = Nobody('the client has it')   # PSL to confirm for go-live signatures and the bid's outcome

CLIENT_ANSWER = 'Record the client’s answer to the SOW.'   # the work page's words once the SOW is with the client
NO_PM = 'This project has no PM. Name one so the work can go on.'
NO_REVIEWER = 'Nobody can do a review that is waiting. Name a reviewer in Setup, Who does what.'


def _panel(name, key):
    return lambda row: bool((row.get(name) or {}).get(key))


def _sow_not_sent(row):
    return bool(row.get('client_step')) and row['client_step'] != CLIENT_ANSWER


def _minutes_to_send_for_review(row):
    return bool(((row.get('minutes') or {}).get('native') or {}).get('review_request_needed'))


def _go_live_to_record(row):
    panel = row.get('go_live')
    return bool(panel) and not panel.get('sending_set_up')


_PM = ((PM,),)
_LEAD = ((PMO_LEAD,),)


def _review(sentence, **more):
    return Step(sentence, _LEAD, review=True, **more)


# Entries that are a step inside one of the line's stations, named for that station (apps/core/turn_pages).
SUBSTATIONS = {
    'pmo-weekly-report/v1': {'returned': 'review'},
    'pmo-leadership-report/v1': {'returned': 'review'},
    'pmo-escalation/v1': {'returned': 'draft'},
    'pmo-change/v1': {'select': 'authorize', 'go_live': 'execution'},
}

STEPS = {
    'commercial/v1': {
        'scope': Step('Confirm the scope of a costing.', _PM),
        'estimates': Step('Confirm the estimates of a costing.', _PM),
        'costing': FACTORY,
        'split': Step('Propose the billing split of a costing.', _PM),
        'approvals': Step('A price and billing split is waiting for your approval.', ((PM, PMO_LEAD, FINANCE_LEAD, CEO),)),
        # Until the client has the bid. Recording won or lost after that raises nothing (PSL to confirm).
        'bid': Step('Prepare the bid price and send the bid to the client.', ((PM,), (PMO_LEAD, CEO))),
        'sow': Step('Prepare a SOW.', _PM),
        'review': _review('A SOW is ready for your review.'),
        'signs': Step('Record that the SOW was sent to the client.', _PM, when=_sow_not_sent),
    },
    'rfp-response/v1': {
        'investigate': TOLA,
        'prepare': TOLA,
        'review': Step('A bid response is ready for your review.', ((PMO_LEAD, ENGINEERING_LEAD),), review=True),
        'approvals': Step('A bid price is waiting for your approval.', ((PM, PMO_LEAD, CEO),)),
        'draft': TOLA,
        'docreview': _review('A bid submission is ready for your review.'),
        'submit': FACTORY,
        'outcome': CLIENT,
        'handoff': FACTORY,
    },
    'engagement/v1': {
        'details': Step('Confirm the details of a new project.', ((PM,), (PMO_LEAD,))),
        'assign': Step('Name the PM of a new project.', ((PMO_LEAD, CEO),)),
        'registered': Step('Register a new project.', ((PM, PMO_LEAD),)),
    },
    'planning/v1': {
        'plan': Step('Confirm the plan of a project.', _PM, record='Record a department’s decision on a plan.'),
        'baseline': Step('Record how the client agreed the baseline.', _PM),
        'handoff': FACTORY,
    },
    'pmo-weekly-report/v1': {
        'week': TOLA,
        'update': TOLA,
        'review': _review('A weekly report is ready for your review.', when=_panel('reporting', 'review_verdicts')),
        'returned': Step('A weekly report was returned. Correct it and ask for review again.', _PM),
        'publish': Step('Record that the weekly report was sent to the client.', _PM, when=_panel('reporting', 'record_mode')),
    },
    'pmo-leadership-report/v1': {
        'period': TOLA,
        'draft': TOLA,
        'review': _review('A leadership report is ready for your review.', when=_panel('reporting', 'review_verdicts'),
                          record='Record the review of a monthly leadership report.'),
        # Whoever started it corrects it, and a PMO Lead may start this one: the page says which of the two can.
        'returned': Step('A leadership report was returned. Correct it and ask for review again.', ((PM,), (PMO_LEAD,))),
        'publish': FACTORY,
    },
    'pmo-minutes/v1': {
        'meeting': TOLA,
        'actions': Step('Confirm the decisions and actions of a meeting.', ((PM,), (PMO_LEAD,))),
        'draft': Step('Send draft minutes to the PMO Lead for review.', _PM, when=_minutes_to_send_for_review),
        'review': _review('Meeting minutes are ready for your review.'),
        'send': Step('Send the approved minutes, then record who they went to.', _PM, when=_panel('minutes', 'record_mode')),
    },
    'pmo-issues/v1': {
        'investigate': TOLA,
        'owner': Step('An issue is yours. Acknowledge it and report your progress.', ((ISSUE_OWNER,),)),
        'close': Step('Check a resolved issue, then log its closure.', ((PM, QA),)),
    },
    'pmo-change/v1': {
        'change': Step('Confirm a change request.', _PM),
        'impact': Step('Record each team’s impact of a change.', _PM),
        'decide': Step('A change is waiting for your decision.', ((PM, PMO_LEAD, CEO, CTO, PRODUCT, ENGINEERING_LEAD),),
                       record='Record a team’s decision on a change.'),
        'authorize': Step('A decided change is waiting for your authorisation.', ((PM, PMO_LEAD, CEO),)),
        'select': Step('Choose the recorded authorisation of a change so the work goes on.', _PM),
        'notice': _review('A change notice is ready for your review.'),
        'execution': Step('Record a change being carried out.', ((PM, ENGINEERING, QA),)),
        'go_live': _review('A change’s go-live note is ready for your review.'),
        'close': Step('Record the signatures that close a change.', _PM),   # PSL to confirm: told while a signature is awaited
    },
    'pmo-emergency/v1': {
        'happened': TOLA,
        'preauth': Step('An emergency change is waiting for your go-ahead.', ((INCIDENT_LEAD, ENGINEERING_LEAD, CTO),)),
        'outcome': Step('Record or confirm what an emergency change did.', ((PM, PMO_LEAD, ENGINEERING_LEAD, ENGINEERING, CTO),)),
        'retro': Step('An emergency change is waiting for your decision after the event.', ((PRODUCT, ENGINEERING_LEAD, CTO),)),
        'report': _review('An emergency report is ready for your review.', when=_panel('emergency', 'review_verdicts')),
    },
    'pmo-escalation/v1': {
        'problem': TOLA,
        'decide': Step('Decide whether to escalate a problem to the client.', ((PM,), (PMO_LEAD,))),
        'draft': Step('Check Tola’s draft escalation, then send it for review.', _PM),
        'returned': Step('An escalation was returned. Change the wording, then ask Tola to write it again.', _PM),
        'review': _review('An escalation is ready for your review.'),
        'send': Step('Send the approved escalation, then record who it went to.', _PM),
    },
    'delivery-release/v1': {
        'progress': TOLA,
        'decision': Step('A release is waiting for your readiness decision.', _LEAD),
        'release': Step('Record a release.', ((PM,), (PMO_LEAD,))),
    },
    'delivery-go-live/v1': {
        'document': TOLA,
        'review': _review('A go-live document is ready for your review.'),
        'send': Step('Record that the go-live document was sent to the client.', _PM, when=_go_live_to_record),
        'signatures': CLIENT,
    },
    'delivery-hypercare/v1': {
        'observations': Step('Record the observations after a release.', ((PM, ENGINEERING, ENGINEERING_LEAD),)),
        'evaluate': TOLA,
    },
    'delivery-handover/v1': {
        'pack': TOLA,
        'review': _review('A support handover pack is ready for your review.'),
        'send': FACTORY,
        'ack': Step('Record Support’s reply to a handover.', _PM, record='Record Support’s reply to a handover.'),
    },
    'delivery-archive/v1': {
        'inventory': TOLA,
        'archive': Step('Archive a project’s records.', _PM),
    },
    'delivery-closure/v1': {
        'report': TOLA,
        'finance': Step('Confirm the financial records of a project that is closing.', ((FINANCE_LEAD,),)),
        'decision': Step('A project closure is waiting for your decision.', _LEAD),
        'closed': FACTORY,
    },
}

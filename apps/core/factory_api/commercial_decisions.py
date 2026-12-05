"""The commercial approvals of a costing work: PM, then PMO Lead, then Finance, then CEO (design engineer, 5 Dec 2026).

The read says which approval waits, who gave each and whether the reader may give the next one; the write records it on
the native commercial decision, then the SOW review. Authority stays with the native checks: the D05 role assignment,
the order, the independence of the preparer and the decision matrix for a return or refusal.
"""
from django.core.exceptions import PermissionDenied, ValidationError

from apps.pmo import commercial
from apps.workflows import factory_commercial
from apps.workflows.factory_progress import wake_waiting

from .commands import require_line
from .delivery import NOTE, RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS


VERDICT = choice('approve', 'return', 'reject', 'withdraw')
APPROVAL = obj({'role': choice(*commercial.ROLES), 'status': choice('approved', 'waiting', 'not_yet', 'closed'),
                'by': nullable(TEXT), 'at': nullable(DATETIME), 'can_decide': BOOLEAN})


def person(user):
    return (user.get_full_name() or user.username).strip()


def approvals(actor, work, panel):
    revision = panel['commercial_revision']
    if revision is None:
        return []
    decisions = commercial.latest_decisions(revision)
    closed = commercial.terminal(revision)
    rows, waiting = [], False
    # 5 Dec 2026 (API 1.50.0): four approvals; a proposal the CEO approved under the earlier three-approval chain keeps
    # its three rows (no Finance row), as it needs no Finance approval.
    for role in commercial.required_roles(revision, decisions=decisions):
        decision = decisions.get(role)
        # 4 Dec 2026: an approval given before the client discount in force does not cover its price.
        approved = bool(decision and decision.verdict == 'approve' and not commercial.stale_approval(revision, decision))
        if approved:
            try:
                commercial.check_decision(decision)
            except (ValidationError, PermissionDenied):
                approved = False
        status = 'approved' if approved else 'closed' if closed else 'not_yet' if waiting else 'waiting'
        waiting = waiting or status == 'waiting'
        rows.append({'role': role, 'status': status, 'by': person(decision.actor) if approved else None,
                     'at': decision.created_at if approved else None,
                     'can_decide': status == 'waiting' and role in panel['decision_roles']})
    return rows


@endpoint(response=obj({**VERSIONS, 'proposal_number': nullable(ID), 'approvals': array(APPROVAL, limit=4),
                        'verdicts': array(VERDICT), 'document_version_id': nullable(ID), 'can_review_document': BOOLEAN}),
          summary='Read the commercial approvals (PM, then PMO Lead, then Finance, then CEO), who gave each and what the reader '
                  'may decide')
def detail(request, work_id):
    work = require_line(request.user, work_id, factory_commercial.DEFINITION)
    panel = factory_commercial.projection(request.user, work)
    revision, version = panel['commercial_revision'], panel['client_version']
    return {'expected_revision': work.revision, 'case_revision': work.case.revision,
            'proposal_number': revision.number if revision else None, 'approvals': approvals(request.user, work, panel),
            'verdicts': ['approve', 'return', 'reject'], 'document_version_id': version.pk if version else None,
            'can_review_document': panel['can_document_review']}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'decide'}, **VERSIONS, 'role': choice(*commercial.ROLES), 'verdict': VERDICT,
         'note': NOTE}),
    obj({'action': {'const': 'review_document'}, **VERSIONS, 'version_id': ID,
         'verdict': choice('approve', 'return', 'reject'), 'note': NOTE}),
]}, response=RESPONSE, status=201,
    summary='Record your commercial approval in its turn, or the PMO Lead review of the exact SOW')
def decide(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    if work.case.revision != body['case_revision']:
        raise ValidationError('STALE_VERSION: refresh the exact commercial work')
    if body['action'] == 'decide':
        row = factory_commercial.decide(actor, work.pk, body['expected_revision'], 'commercial', body['role'],
                                        body['verdict'], None, body['note'])
    else:
        row = factory_commercial.decide(actor, work.pk, body['expected_revision'], 'document', str(body['version_id']),
                                        body['verdict'], None, body['note'])
    wake_waiting(work.pk)
    return recorded(work, row)

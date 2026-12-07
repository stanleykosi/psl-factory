"""A different rate for one role on the costing work's project (4 Dec 2026).

The read lists the roles on the project's rate card with the card's monthly rate, the project's rate in force and any
request waiting for a decision; rates are shown only to people who may read the costing source. The writes are the PM's
request (with the reason and proof), the independent approval or return (the project's Head of PMO, or the CEO when the
Head of PMO asked), and the requester's withdrawal. Every rule is the service's (apps/pmo/project_rates.py).
7 Dec 2026: on a card of daily rates the `*_monthly` and `monthly_rate` fields carry daily rates; `rate_unit` says which.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.services import event
from apps.identity.services import require
from apps.pmo import costing_studio, project_rates as native
from apps.workflows import factory_commercial
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryWork

from .commands import require_line
from .delivery import RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, UUID, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS

MONEY = {'type': 'string', 'pattern': r'^\d{1,18}(\.\d{1,2})?$'}
NOTE = {**TEXT, 'maxLength': 4000}
FILES = array(obj({'name': TEXT}), limit=10)
APPROVED = obj({'id': ID, 'monthly_rate': TEXT, 'reason': TEXT, 'asked_by': TEXT, 'asked_at': DATETIME,
                'approved_by': TEXT, 'approved_at': DATETIME, 'note': TEXT, 'files': FILES})
WAITING = obj({'id': ID, 'monthly_rate': TEXT, 'reason': TEXT, 'asked_by': TEXT, 'asked_at': DATETIME, 'files': FILES,
               'decider': TEXT, 'can_decide': BOOLEAN, 'decide_reason': nullable(TEXT), 'can_withdraw': BOOLEAN})
ROLE = obj({'key': TEXT, 'name': TEXT, 'card_monthly': TEXT, 'project_monthly': TEXT, 'differs': BOOLEAN,
            'in_force': nullable(APPROVED), 'waiting': nullable(WAITING)})
DECIDED = obj({'id': ID, 'role': TEXT, 'monthly_rate': TEXT, 'verdict': choice(*native.VERDICTS), 'by': TEXT,
               'at': DATETIME, 'note': TEXT})


def person(user):
    return (user.get_full_name() or user.username).strip()


def allowed(check, *args):
    try:
        check(*args)
        return True
    except (ValidationError, PermissionDenied):
        return False


def money(value):
    return format(value, 'f')


def approved(row):
    return {'id': row.pk, 'monthly_rate': money(row.monthly_rate), 'reason': row.reason, 'asked_by': person(row.actor),
            'asked_at': row.created_at, 'approved_by': person(row.decision.actor), 'approved_at': row.decision.created_at,
            'note': row.decision.note, 'files': [{'name': f['name']} for f in native.proof_files(row.evidence)][:10]}


def waiting(actor, row):
    blocker = native.decide_blocker(actor, row)
    return {'id': row.pk, 'monthly_rate': money(row.monthly_rate), 'reason': row.reason, 'asked_by': person(row.actor),
            'asked_at': row.created_at, 'files': [{'name': f['name']} for f in native.proof_files(row.evidence)][:10],
            'decider': f'The project’s {native.reviewer_role(row.case, row.actor_id)}',
            'can_decide': blocker is None and not native.signed(row.case), 'decide_reason': blocker,
            'can_withdraw': actor.pk == row.actor_id}


@endpoint(response=obj({**VERSIONS, 'rates_visible': BOOLEAN, 'currency': nullable(TEXT), 'working_days': nullable(ID),
                        'rate_unit': nullable(choice('month', 'day')),
                        'roles': array(ROLE, limit=20), 'history': array(DECIDED, limit=20), 'fixed': BOOLEAN,
                        'can_request': BOOLEAN, 'request_reason': nullable(TEXT), 'note': nullable(TEXT)}),
          summary='Read the project’s rates by role: the card rate, any different rate in force and any request waiting')
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    case = work.case
    visible = allowed(require, actor, case, 'costing.source.read')
    rule = native.configured_rule(case, actor) if visible else None
    roles, card = native.card_roles(rule)
    blocker = native.request_blocker(actor, case, rule) if visible else 'Shown to people who can read the costing.'
    rows, history = [], []
    if card:
        force, open_ = native.in_force(case, rule), native.pending(case, rule)
        for key, name, monthly in roles:
            now = force.get(key)
            rows.append({'key': key, 'name': name, 'card_monthly': money(monthly),
                         'project_monthly': money(now.monthly_rate if now else monthly),
                         'differs': bool(now and native.differs(now)),
                         'in_force': approved(now) if now else None,
                         'waiting': waiting(actor, open_[key]) if key in open_ else None})
        decided = (native.ProjectRate.objects.filter(case=case, rule=rule, decision__isnull=False)
                   .select_related('decision__actor').order_by('-decision__pk')[:20])
        history = [{'id': row.pk, 'role': row.role_name, 'monthly_rate': money(row.monthly_rate),
                    'verdict': row.decision.verdict, 'by': person(row.decision.actor), 'at': row.decision.created_at,
                    'note': row.decision.note} for row in decided]
    note = None
    if visible and rule is not None and card is None:
        note = 'This project’s costing rule is not built from PSL’s rate card, so its rates cannot be changed here.'
    if visible:
        # 6 Dec 2026: a project that priced work with the earlier organisation rule keeps it and its figures.
        note = costing_studio.earlier_rule_note(case) or note
    return {'expected_revision': work.revision, 'case_revision': case.revision, 'rates_visible': visible,
            'currency': card['currency'] if card else None, 'working_days': card.get('working_days') if card else None,
            # 7 Dec 2026: a card of daily rates has no working days; its rates (and the ones asked for) are a day's
            'rate_unit': native.rate_unit(card) if card else None,
            'roles': rows, 'history': history, 'fixed': native.signed(case),
            'can_request': bool(card) and blocker is None, 'request_reason': blocker, 'note': note}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'request'}, **VERSIONS, 'role_key': TEXT, 'monthly_rate': MONEY, 'reason': NOTE,
         'upload_ids': array(ID, limit=10), 'operation_key': UUID}),
    obj({'action': choice('approve', 'return', 'withdraw'), **VERSIONS, 'rate_id': ID, 'note': NOTE}),
]}, response=RESPONSE, status=201,
    summary='Ask for a different rate for a role on this project (PM), or approve, return or withdraw that request')
@transaction.atomic
def decide(request, work_id, *, body):
    actor = request.user
    bound = require_line(actor, work_id, factory_commercial.DEFINITION)
    work = FactoryWork.objects.select_for_update().select_related('case').get(pk=bound.pk)
    if work.revision != body['expected_revision'] or work.cancel_requested:
        raise ValidationError('STALE_VERSION: refresh the exact commercial work')
    if body['action'] == 'request':
        row = native.request(actor, work.case_id, body['role_key'], body['monthly_rate'], body['reason'],
                             body['upload_ids'], body['operation_key'], body['case_revision'])
    else:
        row = native.decide(actor, work.case_id, body['rate_id'], body['action'], body['note'], body['case_revision'])
    work.revision += 1
    if work.status == 'waiting':
        work.status = 'ready'
        work.finding = ''
    work.save()
    event(actor, work.case, 'factory.commercial_project_rate', work=work.pk, record=row.pk, command=body['action'])
    wake_waiting(work.pk)
    return recorded(work, row)

"""Income schedule source corrections and reviewed adjustment handoffs."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.evidence_access import public_evidence
from apps.core.read_budget import limit_queries
from apps.core.read_observation import read_observation
from apps.finance import schedules
from apps.identity.services import can, effective_actions
from apps.policy.services import active_component, reference_values
from apps.workflows import factory_schedules as native
from apps.workflows.factory_execution import can_control

from .commands import require_line
from .delivery import PROOF, proof_rows, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS
from .work import WORK_RESULT


RELATIONSHIP = choice(*native.INCOME_RELATIONSHIPS)
ADJUSTMENT = choice('additive', 'reclassification')
TREATMENT = choice('already_represented', 'separately_justified')
REASON = {**TEXT, 'maxLength': 2000}
ROW_KEY = schedules.ROW['properties']['key']
REVIEW = choice('approve', 'return', 'reject', 'revoke')
AMOUNT = nullable({'type': 'string', 'maxLength': 128})
RESULT = obj({'status': choice('ready', 'held'), 'findings': array(TEXT), 'held': array(TEXT),
              'adjusted_total': AMOUNT, 'parent_amount': AMOUNT, 'parent_label': nullable(TEXT), 'additive_total': AMOUNT,
              'reclassification_total': AMOUNT, 'target_unit': nullable(TEXT),
              'coverage': nullable(choice('partial', 'declared_complete')), 'complete_inventory': nullable(BOOLEAN),
              'missing_required': array(ROW_KEY),
              'included_schedules': array(obj({'key': ROW_KEY, 'included': BOOLEAN, 'gaps': array(TEXT)}), limit=100)},
             optional=('parent_label',))
COMMANDS = {
    'resolve_duplicates': {'schedule_id': ID, 'decisions': array(obj({'key': ROW_KEY, 'treatment': TREATMENT}), limit=100),
                           'evidence_id': ID, 'reason': REASON},
    'resubmit_row': {'schedule_id': ID, 'return_id': ID, 'row_key': ROW_KEY, 'relationship': RELATIONSHIP},
    'export_adjustment': {'schedule_id': ID, 'kind': ADJUSTMENT, 'evidence_id': ID},
}


def review_options(actor, schedule, stage, last):
    if schedule is None or stage not in ('output_review', 'withdrawn', 'complete'):
        return []
    try:
        schedules.authority(actor, schedule)
    except (PermissionDenied, ValidationError):
        return []
    if last and last.verdict == 'approve':
        return ['revoke']
    return ['approve'] if stage == 'withdrawn' else ['approve', 'return', 'reject'] if stage == 'output_review' else []


def review_hold(case, kind, stage):
    if stage not in ('output_review', 'withdrawn'):
        return None
    try:
        rules = reference_values(active_component(schedules.AUTH, case))[0]
    except ValidationError:
        return 'review_rule_missing'
    if not any(kind in assignment['purposes'] for assignment in rules['assignments']):
        return 'reviewer_missing'
    return None


def evidence_rows(case, rows):
    """The records a decision can cite, named in words with their time: never a kind code, version or record number."""
    from django.utils import timezone

    from apps.finance import month_books
    from apps.finance.models import FinanceReview
    confirmations = [row for row in rows if row.source.startswith('hub-confirm:')]
    # A source can be typed by hand, so only a record a Finance review cites is called a confirmation.
    cited = set(FinanceReview.objects.filter(case=case, evidence_id__in=[row.pk for row in confirmations])
                .values_list('evidence_id', flat=True)) if confirmations else set()

    def label(row):
        if row.pk in cited:
            try:
                said = f'Account mapping for {month_books.month_label(row.source.split(":")[1])} confirmed'
            except (ValueError, IndexError):
                said = 'Finance review note'
        else:
            said = 'Adjustment record' if row.kind == 'finance_adjustment' else 'Finance review note'
        return said + ' · ' + timezone.localtime(row.created_at).strftime('%d %b %H:%M').lstrip('0')
    return [{**plain, 'label': label(row), 'at': row.created_at} for plain, row in zip(proof_rows(rows), rows)]


def summary(result):
    keys = ('status', 'adjusted_total', 'parent_amount', 'additive_total', 'reclassification_total', 'target_unit',
            'coverage', 'complete_inventory')
    named = {'parent_label': result['parent_label']} if result.get('parent_label') else {}
    return {**named, **{key: result.get(key) for key in keys}, 'findings': result['findings'], 'held': native.finding_words(result),
            'missing_required': result.get('missing_required', []),
            'included_schedules': [{key: row[key] for key in ('key', 'included', 'gaps')}
                                   for row in result.get('schedules', [])]}


@endpoint(response=obj({**VERSIONS, 'schedule_id': nullable(ID), 'kind': choice('income', 'inventory'), 'stage': TEXT,
    'finding': {'type': 'string'}, 'duplicates': array(ROW_KEY, limit=100),
    'returned': nullable(obj({'review_id': ID, 'rows': array(obj({'key': ROW_KEY, 'relationship': RELATIONSHIP}), limit=100)})),
    'review_id': nullable(ID), 'review_verdicts': array(REVIEW), 'can_export': BOOLEAN,
    'review_hold_code': nullable(choice('review_rule_missing', 'reviewer_missing')),
    'evidence': array(obj({**PROOF['properties'], 'label': TEXT, 'at': DATETIME}), limit=35), 'exports': array(obj({'id': ID, 'kind': ADJUSTMENT, 'adjustment_id': ID}), limit=20),
    'income': nullable(schedules.DETAIL), 'inventory': nullable(schedules.INVENTORY_BODY), 'result': nullable(RESULT)}),
    summary='Read the exact schedule, scoped duplicate and returned rows, reviews and adjustment handoffs')
@read_observation
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, native.DEFINITION)
    with transaction.atomic(), limit_queries(950):
        # The same authority the report action checks: stored grants and the person's role (the Finance Lead's, 19 Dec 2026).
        # A page view takes no command locks: the commands lock and check the case again, and refuse stale revisions.
        can_read = can(actor, work.case, 'schedules.report')
        schedules.readable(actor, work.case)
        if not can_read:
            selected = native.schedule(work, metadata_only=True)
            last_id = selected.reviews.order_by('-pk').values_list('pk', flat=True).first() if selected else None
            return {'expected_revision': work.revision, 'case_revision': work.case.revision,
                    'schedule_id': selected.pk if selected else None, 'kind': work.request['kind'],
                    'stage': 'restricted', 'finding': 'Schedule values require report access.',
                    'duplicates': [], 'returned': None, 'review_id': last_id, 'review_verdicts': [],
                    'review_hold_code': None, 'can_export': False, 'evidence': [], 'exports': [],
                    'income': None, 'inventory': None, 'result': None}
        current = native.schedule(work)
        facts = native.report(work, actor)
        last = current.reviews.order_by('-pk').first() if current else None
        stage = facts['stage']
        live = not work.cancel_requested and work.status not in ('cancelled', 'followup_needed')
        grants = effective_actions(actor, work.case, ('factory.manage', 'schedules.prepare', 'schedules.report',
            'finance.calculate', 'evidence.add', 'schedules.adjust', 'finance.adjust'))
        can_fix = live and native.may_correct(actor, work.case, native.DEFINITION, 'schedules.prepare') and (
            'factory.manage' not in grants or can_control(actor, work)) and {
            'schedules.prepare', 'schedules.report', 'finance.calculate', 'evidence.add',
        } <= grants
        returned = native.returned_income_review(current) if can_fix and stage in ('returned', 'source_correction') and actor.pk == work.actor_id else None
        exports = list(current.scheduleadjustment_set.order_by('-pk').values('id', 'kind', 'adjustment_id')[:20]) if current and can_read else []
        proof = public_evidence(work.case.evidence.filter(kind__in=('finance_review', 'finance_adjustment'))).only('id', 'kind', 'version', 'source', 'created_at')
        show_current = current and can_read and stage in ('source_correction', 'output_review', 'complete')
        payload = current.payload if show_current else None
        return {'expected_revision': work.revision, 'case_revision': work.case.revision,
                'schedule_id': facts['schedule'], 'kind': facts['kind'], 'stage': stage, 'finding': facts['finding'],
                'duplicates': [row['key'] for row in native.duplicate_rows(current)] if can_fix else [],
                'returned': {'review_id': returned.pk, 'rows': [{'key': row['key'], 'relationship': row['relationship']}
                                                               for row in current.payload['rows']]} if returned else None,
                'review_id': last.pk if last else None, 'review_verdicts': review_options(actor, current, stage, last) if live else [],
                'review_hold_code': review_hold(work.case, facts['kind'], stage) if can_read and live else None,
                'can_export': stage == 'complete' and facts['kind'] == 'income' and {'schedules.adjust', 'finance.adjust'} <= grants,
                'evidence': evidence_rows(work.case, list(proof.order_by('-pk')[:35])) if can_read else [], 'exports': exports,
                'income': payload if facts['kind'] == 'income' else None, 'inventory': payload if facts['kind'] == 'inventory' else None,
                'result': summary(current.result) if show_current else None}


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, **VERSIONS, **fields})
    for action, fields in COMMANDS.items()]}, response=obj({**WORK_RESULT['properties'], 'record_id': ID}), status=201,
    summary='Correct an exact held or returned row or export a reviewed reporting adjustment')
def command(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, native.DEFINITION)
    args = (actor, work.pk, body['expected_revision'], body['case_revision'], body['schedule_id'])
    action = body['action']
    if action == 'resolve_duplicates':
        choices = {item['key']: item['treatment'] for item in body['decisions']}
        if len(choices) != len(body['decisions']):
            raise ValidationError('Record each held row exactly once.')
        row = native.resolve_duplicates(*args, choices, body['evidence_id'], body['reason'])
    elif action == 'resubmit_row':
        row = native.resubmit_returned_row(*args, body['return_id'], body['row_key'], body['relationship'])
    else:
        row = native.export(*args, body['kind'], body['evidence_id'])
    return recorded(work, row)

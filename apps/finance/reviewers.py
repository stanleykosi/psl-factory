"""Who reviews Finance work (P54; design engineer, 19 Dec 2026: the Finance Lead reviews and approves everything in Finance, their own
work included, and the Admin sets these rules). One row per review. Setting them writes new versions of the existing review authority
components through the policy service. Existing assignments are preserved when a component covers only some reviews."""
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import event
from apps.policy.services import reference_values, register_reference, resolve, save_draft

MATRIX = 'D05.decision_action_matrix'
ANCHOR = 'finance-reviewers'
URL = '/setup/rules/finance#' + ANCHOR
TITLE = 'Who reviews Finance work'
ASK = 'Ask the Admin to set it in Setup › Finance rules, Who reviews Finance work.'
ACCOUNT_PURPOSES = ('source', 'mapping', 'formula', 'allocation', 'adjustment', 'output')
# key -> (the words on the page, the component)
REVIEWS = {
    'accounts': ('The account mapping and accounting adjustments', MATRIX),
    'ledger': ('Ledger sources', 'F01.review_authority'),
    'schedules': ('Schedules', 'SCHEDULES.review_authority'),
    'assets': ('Fixed assets', 'F07.review_authority'),
    'bu': ('Business unit totals', 'BU.review_authority'),
    'forecast': ('Cash forecasts', MATRIX),
}
MATRIX_PURPOSES = {'accounts': ACCOUNT_PURPOSES, 'forecast': ('forecast', 'forecast_rollover')}
PURPOSES = {'schedules': ['income', 'inventory'], 'assets': ['register', 'basis', 'schedule'],
            'bu': ['rule', 'staff', 'source', 'event', 'publish', 'historical']}


def _rule(case, key):
    """(the configuration in force, its values) or (None, None)."""
    found = resolve(REVIEWS[key][1], case)
    if found.status != 'ACTIVE':
        return None, None
    try:
        return found.configuration, reference_values(found.configuration)[0]
    except ValidationError:
        return None, None


def missing(case, key):
    _, value = _rule(case, key)
    if value is None:
        return True
    if key == 'schedules':
        return bool(_missing_purposes(value))
    if key in MATRIX_PURPOSES:
        named = {e['purpose'] for e in value.get('finance', []) if e['role'] == 'Finance' and 'approve' in e['actions']}
        return not named.issuperset(MATRIX_PURPOSES[key])
    return False


def _missing_purposes(value):
    covered = {p for row in value['assignments'] for p in row['purposes']}
    return [p for p in PURPOSES['schedules'] if p not in covered]


def _names(case, ids):
    people = get_user_model().objects.filter(pk__in=ids, is_active=True).order_by('pk')
    return [p.get_full_name() or p.get_username() for p in people]


def _who(case, key):
    from apps.policy.role_assignments import COMPONENT

    _, value = _rule(case, key)
    if value is None or (key in MATRIX_PURPOSES and missing(case, key)):
        return []
    if key in MATRIX_PURPOSES:
        found = resolve(COMPONENT, case)
        ids = [r['user_id'] for r in reference_values(found.configuration) if r['role'] == 'Finance'] if found.status == 'ACTIVE' else []
    elif key == 'ledger':
        ids = value['user_ids']
    else:
        ids = [a['user_id'] for a in value['assignments']]
    return _names(case, ids)


def _leads(case):
    from apps.policy.role_sync import automatic

    return sorted(user for role, user in automatic(case) if role == 'Finance')


def state(actor, case):
    from .books_rules import administers

    admin = administers(actor, case)
    ids = _leads(case)
    lead = _names(case, ids)
    rows = [{'key': key, 'label': label, 'set': not missing(case, key), 'who': _who(case, key)} for key, (label, _) in REVIEWS.items()]
    open_ = [r for r in rows if not r['set']]
    return {'title': TITLE, 'anchor': ANCHOR, 'rows': rows, 'lead': lead, 'lead_user_ids': ids,
            'can_set': admin and bool(lead) and len(lead) == len(ids) and bool(open_),
            'note': None if not open_ else 'No Finance Lead has joined yet, so there is no one to name.' if not lead
            else None if admin else 'Ask the Admin: only the Admin sets who reviews Finance work.'}


def _value(case, key, ids):
    if key == 'ledger':
        return {'independent_reviewer': True, 'user_ids': ids}
    if key == 'schedules':
        _, existing = _rule(case, key)
        if existing:
            missing = _missing_purposes(existing)
            assignments = [dict(row, purposes=list(row['purposes'])) for row in existing['assignments']]
            for user in ids:
                row = next((a for a in assignments if a['user_id'] == user), None)
                if row:
                    row['purposes'].extend(missing)
                else:
                    assignments.append({'user_id': user, 'role': 'Finance', 'purposes': missing})
            return dict(existing, assignments=assignments)
    body = {'independent_reviewer': True, 'assignments': [{'user_id': i, 'role': 'Finance', 'purposes': PURPOSES[key]} for i in ids]}
    return {'human_only': True, **body} if key == 'bu' else body


def _draft(actor, case, key, ids, decision):
    since = timezone.now() - timedelta(seconds=1)
    component = REVIEWS[key][1]
    if key in MATRIX_PURPOSES:
        return _draft_matrix(actor, case, decision, MATRIX_PURPOSES[key])
    if key == 'ledger':
        from apps.policy.ledger_drafts import draft_ledger_policy as draft
    elif key == 'schedules':
        from apps.policy.schedule_drafts import draft_schedule_policy as draft
    elif key == 'assets':
        from apps.policy.ppe_drafts import draft_ppe_policy as draft
    else:
        from apps.policy.bu_drafts import draft_bu_policy as draft
    return draft(actor, case.pk, component, _value(case, key, ids), decision.pk, since)


def _draft_matrix(actor, case, decision, purposes):
    """The decision matrix in force with a Finance entry added for each of these reviews that has none; every other entry is kept."""
    from .books_rules import _envelope
    from .psl_invoice_rules import MATRIX_MINIMUM, MATRIX_SCHEMAS, _matrix_record

    config, _ = _rule(case, 'accounts')
    content, schema = {}, MATRIX_MINIMUM
    if config is not None:
        record = _matrix_record(config)
        content, schema = dict(record.content), record.schema_ref
    needed = 'schema:psl/decision-actions/v7' if 'forecast' in purposes else 'schema:psl/decision-actions/v4'
    if MATRIX_SCHEMAS.index(schema) < MATRIX_SCHEMAS.index(needed):
        schema = needed
    content['finance'] = [dict(entry) for entry in content.get('finance', [])]
    for entry in content['finance']:
        if entry['role'] == 'Finance' and entry['purpose'] in purposes and 'approve' not in entry['actions']:
            entry['actions'] = [*entry['actions'], 'approve']
    named = {e['purpose'] for e in content.get('finance', []) if e['role'] == 'Finance'}
    content['finance'] = [*content.get('finance', []), *(
        {'purpose': p, 'role': 'Finance', 'actions': ['approve', 'return', 'reject'], 'allow_preparer_review': False}
        for p in purposes if p not in named)]
    record = register_reference(actor, case.pk, f'finance-reviewers:{uuid.uuid4()}', schema, content, decision.pk)
    case.refresh_from_db(fields=['revision'])
    return save_draft(actor, case.pk, _envelope(case, MATRIX, {
        'artifact_ref': record.ref, 'artifact_version': record.version, 'sha256': record.sha256, 'schema_ref': record.schema_ref}, decision))


def set_missing(actor, case, body):
    """The Admin names the Finance Lead for every review that has no rule. `missing` is what the page showed."""
    from . import books_rules as rules

    # books_rules.set_reviewers holds the transaction through the final activation.
    case = Case.objects.select_for_update().get(pk=case.pk)
    rules.require_home(case)
    if not rules.administers(actor, case):
        raise PermissionDenied('Only the Admin sets who reviews Finance work.')
    open_ = [key for key in REVIEWS if missing(case, key)]
    if sorted(body['missing']) != sorted(open_) or not open_:
        raise rules.Stale('These rules changed while you were looking. Reload and try again.')
    ids = _leads(case)
    if ids != body['expected_lead_ids'] or len(_names(case, ids)) != len(ids):
        raise rules.Stale('The Finance Lead changed. Reload and confirm who should review.')
    if not ids:
        raise ValidationError('No Finance Lead has joined yet, so there is no one to name.')
    for key in open_:
        decision = rules._decision(actor, actor, case, f'who reviews {REVIEWS[key][0].lower()} (the Finance Lead)',
                                   {'review': key, 'user_ids': ids})
        case.refresh_from_db(fields=['revision'])
        rules._in_force(actor, actor, case, _draft(actor, case, key, ids, decision))
        case.refresh_from_db(fields=['revision'])
    event(actor, case, 'policy.finance_reviewers_set', reviews=open_, user_ids=ids)

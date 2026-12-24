"""Setup › Finance rules: the ledger check rules, the account maps and the income detail rules (design engineer, 18 Dec 2026).

One read, one save and Chidi's draft of the account maps from the stored QuickBooks read, on the organisation's own workspace only. Every
value goes through the existing typed policy components (apps/finance/books_rules.py); who may set them is the same check there for this
route and any other path.
"""
from django.shortcuts import get_object_or_404

from apps.core.workbench import granted
from apps.finance import books_rules as rules

from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, Problem, array, choice, endpoint, nullable, obj

MONTH = {'type': 'string', 'pattern': r'^\d{4}-(0[1-9]|1[0-2])$'}
KEYED = {**TEXT, 'maxLength': 100}
STATUS = choice('set', 'not_set', 'confirm')
STAMP = {'status': STATUS, 'why': nullable(TEXT), 'version': nullable(REVISION), 'set_by': nullable(TEXT), 'set_at': nullable(DATETIME),
         'title': TEXT, 'anchor': TEXT}
LINE = obj({'key': KEYED, 'label': TEXT})
# A maps line says whether its accounts need a business unit: the income-statement lines do; the balance-sheet lines are company-wide.
MAP_LINE = obj({'key': KEYED, 'label': TEXT, 'needs_unit': BOOLEAN})
TREATMENT = choice('company', 'direct', 'pool')
RECORD = obj({'id': ID, 'title': {'type': 'string'}, 'at': DATETIME, 'by': nullable(TEXT)})
READ = obj({
    'reviewers': obj({'title': TEXT, 'anchor': TEXT, 'lead': array(TEXT, limit=20), 'lead_user_ids': array(ID, limit=20), 'can_set': BOOLEAN, 'note': nullable(TEXT),
                      'rows': array(obj({'key': KEYED, 'label': TEXT, 'set': BOOLEAN, 'who': array(TEXT, limit=50)}), limit=10)}),
    'organisation': TEXT, 'can_set': BOOLEAN, 'set_note': nullable(TEXT),
    'connection': nullable(obj({'provider': TEXT})),
    'ledger': obj({**STAMP, 'posted_by': nullable(TEXT), 'treatment': nullable(obj({'id': ID, 'title': {'type': 'string'}})),
                   'max_age_seconds': nullable(ID), 'suggested_max_age_seconds': ID, 'ages': array(obj({'seconds': ID, 'label': TEXT}), limit=len(rules.AGES)),
                   'treatments': array(RECORD, limit=25)}),
    'maps': obj({**STAMP, 'period': nullable(MONTH),
                 'rows': array(obj({'account': TEXT, 'name': nullable(TEXT), 'line': KEYED, 'line_label': TEXT, 'treatment': TREATMENT,
                                    'unit': nullable(TEXT), 'pool': nullable(TEXT)}), limit=rules.MAX_MAPPED),
                 'lines': array(MAP_LINE, limit=rules.MAX_MAPPED + len(rules.LINES)), 'units': array(TEXT, limit=12),
                 'pools': array(LINE, limit=len(rules.POOLS)),
                 'months': array(MONTH, limit=12), 'carry_to': array(MONTH, limit=6), 'can_draft': BOOLEAN, 'max': ID,
                 'controls': obj({'version': nullable(REVISION), 'require_source_total': nullable(BOOLEAN), 'tolerance': nullable(TEXT), 'bu_tolerance': nullable(TEXT)})}),
    'income': obj({**STAMP, 'period': nullable(MONTH), 'report_line': nullable(KEYED), 'line_label': nullable(TEXT),
                   'lines': array(LINE, limit=rules.MAX_MAPPED + len(rules.LINES))}),
    'pools': obj({**STAMP, 'period': nullable(MONTH),
                  'shared_weights': array(obj({'unit': TEXT, 'weight': nullable(TEXT)}), limit=12),
                  'staff_method': nullable(choice(*(k for k, _ in rules.STAFF_METHODS))),
                  'staff_method_label': nullable(TEXT),
                  'staff_methods': array(LINE, limit=len(rules.STAFF_METHODS))}),
})
VERSION = nullable(REVISION)
ROW = obj({'account': {**TEXT, 'maxLength': 160}, 'line': nullable(KEYED), 'treatment': nullable(TREATMENT), 'unit': nullable({**TEXT, 'maxLength': 40}),
           'pool': nullable(KEYED)}, optional=('pool',))
SAVE = {'oneOf': [
    obj({'rule': {'const': 'reviewers'}, 'expected_lead_ids': {**array(ID, limit=20), 'minItems': 1},
         'missing': {**array(KEYED, limit=10), 'minItems': 1}}),
    obj({'rule': {'const': 'ledger'}, 'version': VERSION, 'treatment': nullable(ID),
         'treatment_text': nullable({'type': 'string', 'maxLength': 4000}),
         'max_age_seconds': {'type': 'integer', 'enum': [seconds for seconds, _ in rules.AGES]}}),
    obj({'rule': {'const': 'maps'}, 'version': VERSION, 'period': MONTH, 'rows': {**array(ROW, limit=1000), 'minItems': 1}}),
    obj({'rule': {'const': 'carry'}, 'version': VERSION, 'period': MONTH}),
    obj({'rule': {'const': 'controls'}, 'version': VERSION, 'require_source_total': BOOLEAN, 'tolerance': {**TEXT, 'maxLength': 20},
         'bu_tolerance': nullable({**TEXT, 'maxLength': 20})}, optional=('bu_tolerance',)),
    obj({'rule': {'const': 'income'}, 'version': VERSION, 'report_line': KEYED}),
    obj({'rule': {'const': 'pools'}, 'version': VERSION,
         'shared_weights': {**array(obj({'unit': {**TEXT, 'maxLength': 40}, 'weight': {**TEXT, 'maxLength': 20}}), limit=12), 'minItems': 1},
         'staff_method': choice(*(k for k, _ in rules.STAFF_METHODS))}),
]}
# Chidi's suggestion for an income or cost account (engineering proposal): applied only when Finance accepts the suggestions.
SUGGESTION = obj({'treatment': TREATMENT, 'unit': nullable(TEXT), 'pool': nullable(KEYED)})
DRAFT = obj({'period': MONTH, 'checked_at': DATETIME, 'rows': array(obj({
    'account': TEXT, 'name': TEXT, 'number': nullable(TEXT), 'type': nullable(TEXT), 'line': nullable(KEYED), 'treatment': nullable(TREATMENT),
    'unit': nullable(TEXT), 'pool': nullable(TEXT), 'suggestion': nullable(SUGGESTION), 'why': TEXT}), limit=1000)})


def workspace(actor, case_id):
    return get_object_or_404(granted(actor, ['policy.read']), pk=case_id)


@endpoint(response=READ, summary='Read the Finance rules the month’s books need: ledger check rules, account maps and income detail rules')
def finance_rules(request, case_id):
    return rules.read(request.user, workspace(request.user, case_id))


@endpoint(method='POST', request=SAVE, response=READ, status=201,
          summary='Set a Finance rule as a new policy version (Finance Lead or administrator), or use the account maps for another month')
def save_finance_rule(request, case_id, *, body):
    actor = request.user
    case = workspace(actor, case_id)
    try:
        rules.save(actor, case, body)
    except rules.Stale as exc:
        raise Problem(409, 'stale_version', exc.messages[0]) from None
    return rules.read(actor, case)


@endpoint(response=DRAFT, query={'period': MONTH}, required_query=('period',),
          summary='Chidi’s draft account maps from the month’s stored QuickBooks chart of accounts (nothing is saved or read again)')
def maps_draft(request, case_id):
    case = workspace(request.user, case_id)
    return rules.proposal(request.user, case, request.GET.get('period', ''))

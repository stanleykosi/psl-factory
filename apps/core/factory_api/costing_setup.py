"""Setup: PSL's costing rule for the whole organisation (7 Dec 2026, CON-SP-RULE, boards SETUP-costing-f-desktop and -phone).

One rule: a daily rate per role, three margins (standard, baseline, floor) and a contingency on the team cost. Every change is
saved as a new draft version of the rule (apps/pmo/rate_card.py, confirmed by role), so a change carries no confirmation. The
PMO Lead confirms the rule; Finance then confirms its sample check (Developer 10 days and QA Tester 5 days, worked out by the
calculator every costing uses). Use for PSL needs both, and the confirmations are the proof: they record who and when, and
nothing is uploaded. The rule in use stays in use, with its audit history, until a newer version is put in use; using it also
moves every project that has not priced work yet onto it (6 Dec 2026).

Who may change, confirm and use the rule comes from the server's existing checks shared with the Django paths (`require` and
`apps/pmo/costing.authority`, which reads Who does what); nothing here names a person or supplies a rate, margin or approver.
7 Dec 2026 (design engineer): the PMO Lead and Finance change the values (Administration still may); the two confirmations
come from two different people, and whoever changed the rule may confirm as their own role; either confirmer (or
Administration) puts it in use once both have confirmed. The last two are engineering proposals to confirm with PSL.
A card saved before 7 Dec 2026 (monthly rates and working days) is shown as daily rates, mapped to the kobo as its rule has them.
"""
import json
import uuid
from decimal import Decimal
from io import BytesIO
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import FileResponse, Http404
from django.utils import timezone

from adapters import case_uploads
from adapters.costing import calculate
from apps.core.read_observation import read_observation
from apps.core.services import add_evidence, event
from apps.identity.factory_access import readable_cases
from apps.identity.services import require
from apps.pmo import costing as native, official_costing_workbook as official
from apps.pmo.costing_models import CostingOracle, CostingReview, CostingRule
from apps.pmo.rate_card import (CONTINGENCY_BASES, DEFAULT_CONTINGENCY_BASE, DEFAULT_CONTINGENCY_RATE, FINANCE_ROLE, MARGINS,
                                 OWNER_ROLE, as_daily, card_for, checked, inputs_for, rule_from_rate_card)
from apps.policy import organisation_rules, scopes
from apps.policy.costing_drafts import draft_costing_policy
from apps.policy.costing_validators import COMPONENT, SCHEMAS
from apps.policy.models import RegisteredReference
from apps.policy.services import active_component, decision_authority, reference_values, transition

from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, array, choice, endpoint, nullable, obj

RULE_REFERENCE = 'psl-rate-card'
CHECK_REFERENCE = 'psl-price-check'
# The board's sample check: a Developer for 10 days and a QA Tester for 5 (the first two roles when the card has neither).
SAMPLE = (('Developer', 10), ('QA Tester', 5))
AMOUNT = {'type': 'string', 'maxLength': 40}   # an empty rate reaches the service, which says why it is refused
ROLE_ROW = obj({'key': {**TEXT, 'maxLength': 60}, 'name': {'type': 'string', 'maxLength': 80}, 'daily_rate': AMOUNT})
CONTINGENCY = obj({'rate': AMOUNT, 'base': choice(*(key for key, _ in CONTINGENCY_BASES))})
CARD = obj({'roles': array(ROLE_ROW, limit=20), 'margins': obj({'standard': AMOUNT, 'baseline': AMOUNT, 'floor': AMOUNT}),
            'currency': {'type': 'string', 'minLength': 3, 'maxLength': 3}, 'contingency': CONTINGENCY},
           optional=('contingency',))
DEFAULT_CONTINGENCY = {'rate': DEFAULT_CONTINGENCY_RATE, 'base': DEFAULT_CONTINGENCY_BASE}
WHO = choice('finance')
CONFIRMATION = obj({'key': WHO, 'role': TEXT, 'status': choice('waiting', 'confirmed'), 'by': nullable(TEXT),
                    'at': nullable(DATETIME), 'people': array(TEXT, limit=20), 'yours': BOOLEAN, 'can': BOOLEAN,
                    'reason': nullable(TEXT)})
SAMPLE_LINE = obj({'key': TEXT, 'name': TEXT, 'days': TEXT, 'daily_rate': TEXT, 'cost': nullable(TEXT)})
PRICE = obj({'key': choice(*(key for key, _ in MARGINS)), 'margin': TEXT, 'value': nullable(TEXT)})
SAMPLE_CHECK = obj({'lines': array(SAMPLE_LINE, limit=2), 'team_cost': nullable(TEXT), 'contingency_rate': nullable(TEXT),
                    'contingency': nullable(TEXT), 'total_cost': nullable(TEXT), 'prices': array(PRICE, limit=3)})
EVENT = obj({'at': DATETIME, 'by': TEXT, 'text': TEXT})


def allowed(check, *args):
    try:
        check(*args)
        return True
    except (PermissionDenied, ValidationError):
        return False


def workspace(actor, case_id):
    case = readable_cases(actor).filter(pk=case_id, kind='project').first()
    if case is None:
        raise Http404
    native.readable(actor, case, True)
    return case


def newest(case, reference=RULE_REFERENCE):
    return CostingRule.objects.filter(case=case, reference=reference).order_by('-version').first()


def shown(case, official_rule):
    """The version the page shows: the newest hand-edited one, or the official workbook's rule when that is newer."""
    hand = newest(case)
    return official_rule if official_rule is not None and (hand is None or official_rule.pk > hand.pk) else hand


def current_version(case):
    """The version a page opened now shows (and so the one a save, confirmation or use may act on)."""
    workbook = official.current(case)
    return shown(case, workbook[0] if workbook else None)


def newest_check(rule):
    return CostingOracle.objects.filter(rule=rule, reference=CHECK_REFERENCE).order_by('-version').first() if rule else None


def person_name(user):
    return (user.get_full_name() or user.get_username()) if user else 'Unknown person'


def holders(case, role):
    """The names Who does what (D05) gives this role on the workspace, for "waiting for …"; none when it names nobody."""
    try:
        values = reference_values(active_component('D05.role_principal_assignments', case))
    except Exception:
        return []
    ids = [v['user_id'] for v in values if v['role'] == role]
    users = get_user_model().objects.filter(pk__in=ids, is_active=True).order_by('first_name', 'username')
    return [person_name(user) for user in users][:20]


def review_status(rule, oracle=None):
    try:
        return 'confirmed', native.confirmed(rule, oracle)
    except (PermissionDenied, ValidationError):
        return 'waiting', None


def in_use(case):
    """(rule id, ScopeVersion) of the costing rule the organisation uses from this workspace, or (None, None)."""
    for source in organisation_rules.active_sources(case.tenant, case.synthetic, components=[COMPONENT]):
        if source.configuration.component == COMPONENT and source.configuration.case_id == case.pk:
            return reference_values(source.configuration)[0]['rule_id'], source
    return None, None


def sample_inputs(card, rule):
    """The sample check's roles [(key, name, days)] and the calculator's input rows for them on this rule."""
    named = {row['name'].strip().lower(): row for row in card['roles']}
    picks = [named.get(name.lower()) for name, _ in SAMPLE]
    spare = iter(row for row in card['roles'] if row not in picks)
    picks = [row or next(spare, None) for row in picks]
    chosen = [(row['key'], row['name'], days) for row, (_, days) in zip(picks, SAMPLE) if row]
    return chosen, inputs_for(card, {key: days for key, _, days in chosen}, {}, rule=rule.payload)


def sample(card, rule):
    """The sample check worked out by the costing calculator on the exact saved rule: each line on its own, then together."""
    chosen, inputs = sample_inputs(card, rule)
    rates = {p['key']: p['value'] for p in rule.payload['parameters']}

    def team(values):   # a rule from before 5 Dec 2026 has no breakdown: with no running costs its project cost is the team's
        return values.get('resource_cost', values.get('project_cost'))

    def values(days):
        return {v['key']: v['value'] for v in calculate(rule.payload, inputs_for(card, days, {}, rule=rule.payload))['values']}

    lines = [{'key': key, 'name': name, 'days': str(days), 'daily_rate': rates[f'rate:{key}'],
              'cost': team(values({key: days}))} for key, name, days in chosen]
    total = {v['key']: v['value'] for v in calculate(rule.payload, inputs)['values']}
    return {'lines': lines, 'team_cost': team(total),
            'contingency_rate': card['contingency']['rate'] if 'contingency' in card else None,
            'contingency': total.get('contingency'), 'total_cost': total.get('project_cost'),
            'prices': [{'key': key, 'margin': card['margins'][key], 'value': total.get(f'price:{key}')} for key, _ in MARGINS]}


def history(case):
    """Who changed, confirmed and put each version in use, and when, newest first."""
    rules = {r.pk: r for r in CostingRule.objects.filter(case=case, reference__in=[RULE_REFERENCE, official.REFERENCE]).select_related('actor')
             .order_by('-version')[:30]}
    rows = [{'at': r.created_at, 'by': person_name(r.actor), 'text': f'Version {r.version} saved'} for r in rules.values()]
    reviews = (CostingReview.objects.filter(rule__in=list(rules), verdict='confirm').select_related('actor', 'rule')
               .order_by('-pk')[:60])
    # 7 Dec 2026: Finance's approval is one line (the sample check's); an earlier version keeps its two confirmations as they were
    rows += [{'at': row.created_at, 'by': person_name(row.actor),
              'text': (f'Version {row.rule.version} approved by Finance' if native.finance_only(row.rule.payload)
                       else f'Version {row.rule.version} confirmed as {"Finance" if row.oracle_id else "PMO Lead"}')}
             for row in reviews if row.oracle_id or not native.finance_only(row.rule.payload)]
    used = (RegisteredReference.objects.filter(case=case, schema_ref=SCHEMAS[COMPONENT][0]).select_related('evidence__created_by')
            .order_by('-pk')[:30])
    for row in used:
        rule = rules.get(row.content.get('rule_id'))
        if rule is not None:
            try:
                by = json.loads(row.evidence.body.split('\n\n', 1)[1])['put_in_use_by']
            except (IndexError, KeyError, TypeError, ValueError):
                by = person_name(row.evidence.created_by)
            rows.append({'at': row.evidence.created_at, 'by': by, 'text': f'Version {rule.version} put in use for PSL'})
    return sorted(rows, key=lambda row: row['at'], reverse=True)[:50]


def approved_by_finance(rule, check):
    return check is not None and review_status(rule)[0] == review_status(rule, check)[0] == 'confirmed'


def confirmations(actor, case, rule, check):
    """Finance's approval of the rule and its sample check (7 Dec 2026), with who may give it and why not."""
    finance_only = native.finance_only(rule.payload)
    done = approved_by_finance(rule, check)
    review = review_status(rule, check)[1] if done else None
    # `yours`: the reader holds Finance for this version, so the page offers them its button (the server still decides)
    yours = finance_only and finance_may(actor, case, rule)
    can = yours and not done
    reason = (None if can or done else 'Only Finance approves the costing rule.' if finance_only
              else 'This version was saved under an earlier rule. Change any value to make a new draft.')
    name = review.actor if review else None
    return [{'key': 'finance', 'role': FINANCE_ROLE, 'status': 'confirmed' if done else 'waiting',
             'by': person_name(name) if name else None, 'at': review.created_at if review else None,
             'people': holders(case, FINANCE_ROLE) if finance_only else holders_of(rule, 'finance'), 'yours': yours,
             'can': can, 'reason': reason}], done


def holders_of(rule, key):
    """The person a rule saved before 7 Dec 2026 names for this confirmation."""
    user_id = rule.payload['owner_id' if key == 'pmo_lead' else 'oracle_owner_id']
    user = get_user_model().objects.filter(pk=user_id).first() if user_id else None
    return [person_name(user)] if user else []


EDIT_REFUSED = 'Only the PMO Lead or Finance changes the costing rule.'


def editor(actor, case):
    """The action under which this person changes the organisation's rule, or None: as the PMO Lead or Finance (their review
    action and Who does what naming them), or as Administration (`costing.capture`). 7 Dec 2026, design engineer."""
    if not allowed(require, actor, case, 'evidence.add'):
        return None
    for action, role in (('costing.rule.review', OWNER_ROLE), ('costing.oracle.review', FINANCE_ROLE)):
        if allowed(require, actor, case, action) and allowed(decision_authority, actor, case, role):
            return action
    return 'costing.capture' if allowed(require, actor, case, 'costing.capture') else None


def administers(actor, case):
    return all(allowed(require, actor, case, a) for a in ('policy.configure', 'policy.activate', 'evidence.add'))


def confirmer(actor, rule, check):
    """Whether this person gave one of the two current confirmations (a proposal to confirm with PSL: either confirmer
    may put the rule in use)."""
    reviews = [review_status(rule)[1], review_status(rule, check)[1] if check else None]
    return any(row is not None and row.actor_id == actor.pk for row in reviews)


def finance_may(actor, case, rule):
    return (allowed(native.oracle_owner_authority, actor, case, rule.payload, rule.actor_id, native.rule_confirmer(rule))
            and all(allowed(require, actor, case, a) for a in ('costing.oracle.capture', 'evidence.add')))


READ = obj({
    'revision': REVISION, 'organisation': TEXT, 'is_home': BOOLEAN, 'home_case_id': nullable(UUID),
    'card': nullable(CARD),
    'rule': nullable(obj({'id': ID, 'version': {'type': 'integer', 'minimum': 1}, 'state': choice('draft', 'in_use'),
                          'saved_by': TEXT, 'saved_at': DATETIME, 'saved_by_you': BOOLEAN})),
    'in_use': nullable(obj({'id': ID, 'version': {'type': 'integer', 'minimum': 1}})),
    'confirmations': array(CONFIRMATION, limit=1), 'sample': nullable(SAMPLE_CHECK),
    'can': obj({'edit': BOOLEAN, 'use': BOOLEAN}), 'edit_reason': nullable(TEXT), 'use_reason': nullable(TEXT),
    'default_contingency': CONTINGENCY, 'history': array(EVENT, limit=50),
    'can_upload_workbook': BOOLEAN,
    'workbook': nullable(obj({'filename': TEXT, 'download_url': TEXT, 'period': TEXT,
        'working_days': ID, 'monthly_rates': array(obj({'key': TEXT, 'monthly_rate': AMOUNT}), limit=20),
        'uploaded_at': DATETIME, 'uploaded_by': TEXT,
        # What that upload changed against the rule it replaced; null when the replaced rates are not recorded.
        'changes': nullable(obj({'rates': array(obj({'key': TEXT, 'previous_rate': nullable(AMOUNT)}), limit=20),
                                 'assumptions_same': BOOLEAN}))})),
}, optional=('can_upload_workbook', 'workbook'))


def margin_values(card):
    """The margins and contingency of a daily card as text, in the order the page lists them."""
    values = {key: card['margins'][key] for key, _ in MARGINS}
    values['contingency'] = card['contingency']['rate'] if 'contingency' in card else None
    return values


def same_number(before, after):
    return before is not None and after is not None and Decimal(before) == Decimal(after)


def changes_of(case, audit, rule):
    """What an upload changed against the rule it replaced (recorded with the upload), or None when that is not recorded."""
    previous = CostingRule.objects.filter(pk=audit.data.get('replaced'), case=case).first()
    before, after = (card_for(previous) if previous else None), card_for(rule)
    if before is None or after is None:
        return None
    before, after = as_daily(before), as_daily(after)
    was = {row['key']: row['daily_rate'] for row in before['roles']}
    rates = [{'key': row['key'], 'previous_rate': was.get(row['key'])} for row in after['roles']
             if not same_number(was.get(row['key']), row['daily_rate'])]
    same = all(same_number(value, margin_values(after)[key]) for key, value in margin_values(before).items())
    return {'rates': rates, 'assumptions_same': same}


@endpoint(response=READ, summary='Read the organisation’s costing rule: daily rates, margins, sample check and confirmations')
@read_observation
def costing_rule(request, case_id):
    actor = request.user
    case = workspace(actor, case_id)
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    is_home = rule_set is not None and rule_set.home_id == case.pk
    workbook = official.current(case) if is_home else None
    on_workbook = workbook is not None
    rule = shown(case, workbook[0] if workbook else None)
    on_workbook = on_workbook and rule.pk == workbook[0].pk
    check = newest_check(rule)
    card = card_for(rule) if rule else None
    used_id, _ = in_use(case)
    used = CostingRule.objects.filter(pk=used_id).first() if used_id else None
    people, both = confirmations(actor, case, rule, check) if rule and not on_workbook else ([], False)
    edit = editor(actor, case) is not None
    workbook_data = None
    if workbook:
        _, upload, audit = workbook
        workbook_data = {
            'filename': upload.name, 'download_url': f'/api/v1/setup/{case.pk}/costing-workbook',
            'period': audit.data['period'], 'working_days': audit.data['working_days'],
            'monthly_rates': [{'key': key, 'monthly_rate': rate}
                              for key, rate in audit.data['monthly_rates'].items()],
            'uploaded_at': audit.created_at, 'uploaded_by': person_name(workbook[0].actor),
            'changes': changes_of(case, audit, workbook[0]),
        }
    current = rule is not None and used_id == rule.pk
    use_reason = None
    if rule is None:
        use_reason = 'Enter the daily rates first.'
    elif current:
        use_reason = 'This version is in use for PSL.'
    elif not is_home:
        use_reason = 'The organisation’s rules are set on its home workspace.'
    elif not both:
        # Finance's one press approves the draft and puts it in use
        use_reason = None if people[0]['can'] else 'Waiting for Finance to approve.'
    elif not (administers(actor, case) or confirmer(actor, rule, check)):
        use_reason = 'The Finance approver or Administration puts the rule in use for PSL.'
    return {
        'revision': case.revision, 'organisation': case.tenant, 'is_home': is_home,
        'home_case_id': rule_set.home_id if rule_set else None, 'card': as_daily(card) if card else None,
        'rule': {'id': rule.pk, 'version': rule.version, 'state': 'in_use' if current else 'draft',
                 'saved_by': person_name(rule.actor), 'saved_at': rule.created_at,
                 'saved_by_you': rule.actor_id == actor.pk} if rule else None,
        'in_use': {'id': used.pk, 'version': used.version} if used else None,
        'confirmations': people, 'sample': sample(card, rule) if card else None,
        'can': {'edit': edit, 'use': use_reason is None}, 'use_reason': use_reason,
        'edit_reason': None if edit else EDIT_REFUSED,
        'default_contingency': DEFAULT_CONTINGENCY, 'history': history(case),
        'can_upload_workbook': is_home and official.can_upload(actor, case), 'workbook': workbook_data,
    }


BINARY = {'type': 'string', 'format': 'binary'}


@endpoint(method='POST', multipart=True, request=obj({'revision': REVISION, 'file': BINARY}),
          response=obj({'id': ID, 'revision': REVISION, 'projects_waiting': {'type': 'integer', 'minimum': 0}}),
          status=201, summary='Publish the uploaded Excel workbook as the official costing rule')
def upload_workbook(request, case_id):
    case = workspace(request.user, case_id)
    from .http import Problem

    revision = request.POST['revision']
    if not revision.isascii() or not revision.isdecimal() or len(revision) > 18:
        raise ValidationError('Refresh the costing rule and upload again.')
    try:
        rule, refused = official.activate_and_apply(request.user, case, request.FILES.get('file'), int(revision))
    except OSError as exc:
        raise Problem(503, 'storage_unavailable', 'The costing workbook could not be verified. Try the same file again.') from exc
    case.refresh_from_db(fields=['revision'])
    return {'id': rule.pk, 'revision': case.revision, 'projects_waiting': refused}


CHECK_ROLE = obj({'key': TEXT, 'name': TEXT, 'monthly_rate': nullable(AMOUNT), 'now_rate': nullable(AMOUNT),
                  'daily_rate': nullable(AMOUNT), 'changed': BOOLEAN})
CHECK_MARGIN = obj({'key': choice('standard', 'baseline', 'floor', 'contingency'), 'now': nullable(AMOUNT), 'workbook': AMOUNT})
CHECK = obj({'filename': TEXT, 'period': TEXT, 'working_days': ID, 'now_working_days': nullable(ID),
             'roles': array(CHECK_ROLE, limit=60), 'rates_changed': {'type': 'integer', 'minimum': 0},
             'margins': array(CHECK_MARGIN, limit=4), 'assumptions_same': BOOLEAN})


@endpoint(method='POST', multipart=True, request=obj({'file': BINARY}), response=CHECK, status=200,
          summary='Check an Excel workbook against the costing rule in use, without storing or using it')
def check_workbook(request, case_id):
    case = workspace(request.user, case_id)
    file = request.FILES.get('file')
    card, layout = official.preview(request.user, case, file)
    used_id, _ = in_use(case)
    used = CostingRule.objects.filter(pk=used_id).first() if used_id else None
    before = card_for(used) if used else None
    before = as_daily(before) if before else None
    now = {row['key']: row['daily_rate'] for row in before['roles']} if before else {}
    monthly = layout['monthly_rates']
    roles = [{'key': row['key'], 'name': row['name'], 'monthly_rate': monthly.get(row['key']),
              'now_rate': now.get(row['key']), 'daily_rate': row['daily_rate'],
              'changed': not same_number(now.get(row['key']), row['daily_rate'])} for row in card['roles']]
    kept = {row['key'] for row in card['roles']}
    roles += [{'key': row['key'], 'name': row['name'], 'monthly_rate': None, 'now_rate': row['daily_rate'],
               'daily_rate': None, 'changed': True} for row in (before['roles'] if before else []) if row['key'] not in kept]
    official_now = official.current(case)
    days = official_now[2].data['working_days'] if official_now else None
    after = margin_values(card)
    was = margin_values(before) if before else {}
    margins = [{'key': key, 'now': was.get(key), 'workbook': value} for key, value in after.items() if value is not None]
    return {'filename': file.name, 'period': layout['period'], 'working_days': layout['working_days'], 'now_working_days': days,
            'roles': roles, 'rates_changed': sum(row['changed'] for row in roles), 'margins': margins,
            'assumptions_same': all(same_number(row['now'], row['workbook']) for row in margins)
                                and days in (None, layout['working_days'])}


@endpoint(response=BINARY, media_type='application/octet-stream',
          summary='Download the full official costing workbook')
def download_workbook(request, case_id):
    case = workspace(request.user, case_id)
    native.readable(request.user, case, True)
    current = official.current(case)
    if current is None or current[1].case_id != case.pk:
        raise Http404
    _, upload, _ = current
    try:
        content = case_uploads.read(upload)
    except (OSError, ValidationError) as exc:
        from .http import Problem
        raise Problem(503, 'storage_unavailable', 'The costing workbook is temporarily unavailable.') from exc
    return FileResponse(BytesIO(content), as_attachment=True, filename=upload.name,
                        content_type='application/octet-stream')


SAVE = {'action': {'const': 'save'}, 'revision': REVISION, 'card': CARD, 'predecessor_id': nullable(ID)}
CONFIRM = {'action': {'const': 'confirm'}, 'revision': REVISION, 'rule_id': ID, 'as': WHO}
USE = {'action': {'const': 'use'}, 'revision': REVISION, 'rule_id': ID}


@endpoint(method='POST', request={'oneOf': [obj(SAVE), obj(CONFIRM), obj(USE)]},
          response=obj({'id': ID, 'revision': REVISION, 'rollout_error': nullable(TEXT),
                        'projects': array(obj({'case_id': UUID, 'status': choice('applied', 'skipped', 'needs_values', 'refused'),
                                               'refusal': nullable(TEXT)}))}), status=201,
          summary='Change the costing rule (a new draft), confirm it as PMO Lead or Finance, or use it for PSL')
def command(request, case_id, *, body):
    actor = request.user
    case = workspace(actor, case_id)
    projects, error = [], None
    if body['action'] == 'use':
        row, projects, error = use(actor, case, body)
    else:
        row = {'save': save, 'confirm': confirm}[body['action']](actor, case, body)
    case.refresh_from_db(fields=['revision'])
    return {'id': row.pk, 'revision': case.revision, 'projects': projects, 'rollout_error': error}


@transaction.atomic
def save(actor, case, body):
    """A changed rule: a new draft version (the version in use stays in use), with no confirmation yet."""
    card = checked({'contingency': DEFAULT_CONTINGENCY, **body['card']}, require_contingency=True)
    action = editor(actor, case)
    if action is None:
        raise PermissionDenied(EDIT_REFUSED)
    native.locked(actor, case.pk, action, body['revision'])
    previous = newest(case)
    on_page = current_version(case)
    if (on_page.pk if on_page else None) != body['predecessor_id']:
        raise ValidationError('Stale revision; the costing rule changed since you opened it.')
    before = card_for(on_page) if on_page else None
    if before is not None and as_daily(before) == card:
        raise ValidationError('Nothing changed, so the rule stays as it is.')
    stored = add_evidence(actor, case.pk, 'p14_rate_card', json.dumps(card, sort_keys=True), 'rate-card/v2')
    keys = ([f'rate:{row["key"]}' for row in card['roles']] + [f'margin:{key}' for key, _ in MARGINS] + ['contingency:rate'])
    # The parameters cite the card as entered; the PMO Lead's and Finance's confirmations are their decision (7 Dec 2026).
    parameters = add_evidence(actor, case.pk, 'p14_parameter', json.dumps(
        {'parameters': keys, 'rate_card_evidence_id': stored.pk, 'decided_by': 'the PMO Lead and Finance confirming in Setup'},
        sort_keys=True), 'rate-card/v2')
    version = (previous.version if previous else 0) + 1
    rule = rule_from_rate_card(card, parameter_evidence=dict.fromkeys(keys, parameters.pk), calculator_version=f'v{version}',
                               source_locator=f'Rate card entered in Setup (evidence {stored.pk})', owner_id=None,
                               oracle_owner_id=None, by_role=True)
    evidence = add_evidence(actor, case.pk, 'p14_rule', json.dumps(rule, sort_keys=True), 'rate-card/v2')
    return native.capture_rule(actor, case.pk, RULE_REFERENCE, evidence.pk, None, previous.pk if previous else None, action=action)


def current_draft(case, rule_id):
    rule = native.rule_for(case, rule_id)
    if current_version(case).pk != rule.pk:
        raise ValidationError('The costing rule changed since you opened it; refresh and look at the newest version.')
    if not native.finance_only(rule.payload):
        raise ValidationError('This version was saved under an earlier rule. Change any value to make a new draft to approve.')
    return rule


@transaction.atomic
def confirm(actor, case, body):
    """Finance approves the rule and its sample check (7 Dec 2026); the draft is not in use until it is used."""
    return approve(actor, case, current_draft(case, body['rule_id']), body['revision'])


def approve(actor, case, rule, revision):
    """Finance's one approval: the rule and then its sample check, both recorded as the approver with the time."""
    native.locked(actor, case.pk, 'costing.oracle.review', revision)
    check = newest_check(rule)
    if approved_by_finance(rule, check):
        raise ValidationError('Finance has already approved this version.')
    if not finance_may(actor, case, rule):
        raise PermissionDenied('Only Finance approves the costing rule.')
    if review_status(rule)[0] != 'confirmed':
        proof = add_evidence(actor, case.pk, 'p14_review', json.dumps(
            {'verdict': 'confirm', 'as': FINANCE_ROLE, 'rule_id': rule.pk, 'rule_sha256': rule.sha256}, sort_keys=True),
            'setup-confirmation/v3')
        native.review(actor, case.pk, rule.pk, None, 'confirm', f'setup-{uuid.uuid4().hex}', proof.pk, None)
    check = record_sample(actor, case, rule)
    proof = add_evidence(actor, case.pk, 'p14_review', json.dumps(
        {'verdict': 'confirm', 'as': FINANCE_ROLE, 'rule_id': rule.pk, 'oracle_id': check.pk, 'rule_sha256': rule.sha256},
        sort_keys=True), 'setup-confirmation/v3')
    return native.review(actor, case.pk, rule.pk, check.pk, 'confirm', f'setup-{uuid.uuid4().hex}', proof.pk, None)


def record_sample(actor, case, rule):
    """The sample check Finance confirms, as the rule's examples: the sample, and the same with the first role's days unknown
    (held, never priced). The expected figures are the calculator's on this exact rule, which Finance reads before confirming."""
    card = card_for(rule)
    if card is None:
        raise ValidationError('The rate card for this rule is not available.')
    chosen, inputs = sample_inputs(card, rule)
    unknown = f'days:{chosen[0][0]}'
    held = [dict(row, value=None) if row['key'] == unknown else row for row in inputs]
    currency = rule.payload['currency']

    def expected(rows):
        result = calculate(rule.payload, rows)
        return {'status': result['status'], 'findings': result['findings'],
                'values': [{'key': v['key'], 'unit': currency, 'value': v['value']} for v in result['values']]}

    proof = {'rule_sha256': rule.sha256, 'calculator_ref': rule.payload['calculator_ref'],
             'calculator_version': rule.payload['calculator_version'], 'source_class': 'independent_owner_examples',
             'source_locator': 'Sample check in Setup, worked out by the costing calculator and confirmed by Finance',
             'scenarios': [{'key': 'normal', 'scenario': 'normal', 'inputs': inputs, 'expected': expected(inputs)},
                           {'key': 'exception', 'scenario': 'exception', 'inputs': held, 'expected': expected(held)}]}
    evidence = add_evidence(actor, case.pk, 'p14_oracle', json.dumps(proof, sort_keys=True), 'price-check/v2')
    previous = newest_check(rule)
    return native.capture_oracle(actor, case.pk, rule.pk, CHECK_REFERENCE, evidence.pk, None,
                                 previous.pk if previous else None)


def use(actor, case, body):
    # Commit the home and its source mutexes before taking any target locks.
    source = _publish(actor, case, body)
    try:
        results = organisation_rules.apply_to_existing_projects(
            case.tenant, case.synthetic, [COMPONENT], requested_by=actor, refresh=[COMPONENT],
            expected_source=source.pk, include_skipped=True)
    except (ValidationError, PermissionDenied) as exc:
        return source, [], '; '.join(getattr(exc, 'messages', [str(exc)])) or 'Rollout refused.'
    projects = []
    for project, applied, needing, refusal in results:
        status = 'refused' if refusal is not None else 'needs_values' if needing else 'applied' if applied else 'skipped'
        projects.append({'case_id': project.pk, 'status': status, 'refusal': refusal})
    return source, projects, None


@transaction.atomic(durable=True)
def _publish(actor, case, body):
    """Use for PSL: switch the confirmed rule on for the organisation; the confirmations are its recorded decision."""
    rule = current_draft(case, body['rule_id'])
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    if rule_set is None or rule_set.home_id != case.pk:
        raise ValidationError('The organisation’s rules are set on its home workspace.')
    check = newest_check(rule)
    revision = body['revision']
    if not approved_by_finance(rule, check):
        # Finance's one press: approve the draft, then put it in use (an Administrator who is not Finance cannot approve)
        approve(actor, case, rule, revision)
        case.refresh_from_db(fields=['revision'])
        revision, check = case.revision, newest_check(rule)
    # Administration switches it on as itself. A confirmer (proposal to confirm with PSL) asks, and the organisation's set-up
    # account runs the policy steps, as it does when it moves projects onto the organisation's rule; the decision names them.
    runner = actor if administers(actor, case) else None
    if runner is None:
        if not confirmer(actor, rule, check):
            raise PermissionDenied('The Finance approver, or Administration, puts it in use for PSL.')
        runner = organisation_rules.setup_account(case)
    native.locked(runner, case.pk, 'policy.configure', revision)
    if in_use(case)[0] == rule.pk:
        raise ValidationError('This version is already in use for PSL.')
    if check is None or review_status(rule)[0] != 'confirmed' or review_status(rule, check)[0] != 'confirmed':
        raise ValidationError('Use for PSL turns on when Finance has approved.')
    reviews = (native.confirmed(rule), native.confirmed(rule, check))
    decision = {'rule_id': rule.pk, 'version': rule.version, 'put_in_use_by': person_name(actor),
                'edited_by': person_name(rule.actor), 'edited_at': rule.created_at.isoformat(),
                'approved': {'as': FINANCE_ROLE, 'by': person_name(reviews[1].actor), 'at': reviews[1].created_at.isoformat(),
                             'review_id': reviews[1].pk}}
    proof = add_evidence(runner, case.pk, 'policy_decision',
                         f'Costing rule version {rule.version} put in use for PSL on the confirmations of the PMO Lead and '
                         f'Finance.\n\n{json.dumps(decision, sort_keys=True)}', 'setup-costing-rule/v2')
    value = {'rule_id': rule.pk, 'rule_sha256': rule.sha256, 'rule_review_id': reviews[0].pk, 'oracle_id': check.pk,
             'oracle_sha256': check.sha256, 'oracle_review_id': reviews[1].pk}
    draft = draft_costing_policy(runner, case.pk, value, proof.pk, timezone.now() - timedelta(seconds=1))
    transition(runner, draft.pk, 'validated')
    source = scopes.create(runner, draft.pk, 'organization', case.tenant, [])
    scopes.transition(runner, source.pk, 'validated')
    scopes.transition(runner, source.pk, 'active')
    event(actor, case, 'costing.rule_put_in_use', rule=rule.pk, source=source.pk, run_by=runner.pk)
    return source

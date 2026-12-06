"""Setup: PSL's costing rule from its rate card, its price check, their confirmations and use for the organisation.

Using a rule for the organisation also moves every project that has not priced work yet onto it (6 Dec 2026).

The rate card (roles with monthly rates, working days, three margins and an optional contingency) becomes the declared calculation of
`apps/pmo/rate_card.py`; each parameter cites the signed decision the person attaches. The price check is a normal and an
unknown-value example entered by the price-check owner. The rule's owner and the price-check owner confirm through the
existing costing review. Publishing runs the existing policy and scope steps, each under its own permission check. Nothing
here supplies a rate, margin, owner or approver: every value is entered by a person and every refusal comes from the service.
"""
import json
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from adapters.costing import calculate, compare, number
from apps.core.evidence_access import public_evidence
from apps.core.services import add_evidence
from apps.documents.contracts import digest
from apps.identity.factory_access import readable_cases
from apps.identity.services import require
from apps.identity.team_models import StaffMembership
from apps.pmo import costing as native
from apps.pmo.costing_models import CostingOracle, CostingReview, CostingRule
from apps.pmo.rate_card import (CONTINGENCY_BASES, DEFAULT_CONTINGENCY_BASE, DEFAULT_CONTINGENCY_RATE, MARGINS,
                                 RUNNING_COSTS, checked, has_contingency, inputs_for, running_lines, rule_from_rate_card)
from apps.policy import organisation_rules, scopes
from apps.policy.costing_drafts import draft_costing_policy
from apps.policy.costing_validators import COMPONENT
from apps.policy.document_validators import ROLES
from apps.policy.services import active_component, reference_values, transition

from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, array, choice, endpoint, nullable, obj

# The rule stores the owner's role as a single token, so only the one-word decision roles can be named (not "PMO Lead").
OWNER_ROLES = list(ROLES)   # every decision role name, e.g. "PMO Lead", "Head of PMO", "Finance"
RULE_REFERENCE = 'psl-rate-card'
CHECK_REFERENCE = 'psl-price-check'
# 5 Dec 2026: the cost breakdown (resource, operational and third-party, contingency, total) before the three prices.
OUTPUTS = (('resource_cost', 'Resource cost'), ('operational_cost', 'Operational and third-party costs'),
           ('contingency', 'Contingency'), ('project_cost', 'Total cost'), ('price:standard', 'Standard price'),
           ('price:baseline', 'Baseline price'), ('price:floor', 'Floor price'))
AMOUNT = {**TEXT, 'maxLength': 40}
KEYED = obj({'key': TEXT, 'value': AMOUNT})
ROLE_ROW = obj({'key': {**TEXT, 'maxLength': 60}, 'name': {**TEXT, 'maxLength': 80}, 'monthly_rate': AMOUNT})
CONTINGENCY = obj({'rate': AMOUNT, 'base': choice(*(key for key, _ in CONTINGENCY_BASES))})
CARD_FIELDS = {'roles': array(ROLE_ROW, limit=20), 'working_days': {'type': 'integer', 'minimum': 1, 'maximum': 31},
               'margins': obj({'standard': AMOUNT, 'baseline': AMOUNT, 'floor': AMOUNT}),
               'currency': {'type': 'string', 'minLength': 3, 'maxLength': 3}, 'contingency': CONTINGENCY}
CARD = obj(CARD_FIELDS, optional=('contingency',))
DEFAULT_CONTINGENCY = {'rate': DEFAULT_CONTINGENCY_RATE, 'base': DEFAULT_CONTINGENCY_BASE}
STATUS = choice('waiting', 'confirmed', 'disputed', 'withdrawn')
PERSON = obj({'id': ID, 'name': TEXT, 'role': TEXT, 'appointed': BOOLEAN})
LINE = obj({'key': TEXT, 'label': TEXT, 'value': nullable(TEXT)})
EXAMPLE = obj({'key': choice('normal', 'exception'), 'inputs': array(LINE, limit=60), 'expected': array(LINE, limit=10),
               'actual': array(LINE, limit=10), 'expected_status': choice('known', 'held'),
               'actual_status': choice('known', 'held'), 'findings': array(TEXT, limit=60), 'matches': BOOLEAN})
ACTIONS = ('rate_card', 'examples', 'rule_review', 'oracle_review', 'publish')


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


def newest(case, reference):
    return CostingRule.objects.filter(case=case, reference=reference).order_by('-version').first()


def card_of(case, rule):
    """The plain rate card the rule was built from: the stored card whose hash the rule pins."""
    for proof in case.evidence.filter(kind='p14_rate_card').order_by('-pk')[:20]:
        card = json.loads(proof.body)
        if digest(card) == rule.payload['calculator_sha256']:
            return card
    return None


def people(case):
    """People with a staff account in the organisation or who can already read this workspace."""
    seen = {}
    rows = StaffMembership.objects.filter(active=True, user__is_active=True, case__tenant=case.tenant,
                                          case__synthetic=case.synthetic, case__kind='project').select_related('user')
    for row in rows.order_by('user__first_name', 'user__username', 'pk')[:500]:
        seen.setdefault(row.user_id, row.user)
    readers = get_user_model().objects.filter(is_active=True, grant__case=case, grant__action='case.read',
                                              grant__active=True).order_by('first_name', 'username')[:500]
    for user in readers:
        seen.setdefault(user.pk, user)
    return seen


def person_name(user):
    return user.get_full_name() or user.get_username()


def appointed(case, user_id, role):
    """Whether the workspace's current role assignments (D05) name this person for this role."""
    try:
        values = reference_values(active_component('D05.role_principal_assignments', case))
    except Exception:
        return False
    return any(v['user_id'] == user_id and v['role'] == role for v in values)


def named(case, user_id, role, directory):
    user = directory.get(user_id) or get_user_model().objects.filter(pk=user_id).first()
    return {'id': user_id, 'name': person_name(user) if user else 'Unknown person', 'role': role,
            'appointed': appointed(case, user_id, role)}


def labelled(card, rule):
    labels = {f'days:{row["key"]}': f'{row["name"]} (days)' for row in card['roles']}
    labels.update({f'running:{key}': label for key, label in running_lines(card, rule=rule)})
    return labels


def outputs_of(rule):
    """[(key, label)] of the rule's outputs in order; today's full breakdown when there is no rule yet."""
    names = dict(OUTPUTS)
    return [(key, names.get(key, key)) for key in rule.payload['outputs']] if rule else list(OUTPUTS)


def example_rows(card, rule, scenario, oracle):
    labels = labelled(card, rule.payload)
    actual = calculate(rule.payload, scenario['inputs'])
    expected = scenario['expected']
    names = dict(OUTPUTS)
    return {'key': scenario['scenario'],
            'inputs': [{'key': row['key'], 'label': labels.get(row['key'], row['key']), 'value': row['value']}
                       for row in scenario['inputs']],
            'expected': [{'key': row['key'], 'label': names.get(row['key'], row['key']), 'value': row['value']}
                         for row in expected['values']],
            'actual': [{'key': row['key'], 'label': names.get(row['key'], row['key']), 'value': row['value']}
                       for row in actual['values']],
            'expected_status': expected['status'], 'actual_status': actual['status'],
            'findings': [f'{labels.get(item[len("unknown:input:"):], item)} is unknown' for item in actual['findings']
                         if item.startswith('unknown:input:')],
            'matches': compare(actual, expected)}


def review_status(rule, oracle=None):
    latest = CostingReview.objects.filter(rule=rule, oracle=oracle).order_by('-pk').first()
    try:
        native.confirmed(rule, oracle)
        return 'confirmed'
    except (PermissionDenied, ValidationError):
        pass
    if latest is not None and latest.verdict == 'dispute':
        return 'disputed'
    if latest is not None and latest.verdict == 'withdraw':
        return 'withdrawn'
    return 'waiting'


def published(case, rule, oracle):
    """not_published, current (the organisation uses exactly this rule and price check) or older (an earlier one)."""
    for source in organisation_rules.active_sources(case.tenant, case.synthetic):
        if source.configuration.component == COMPONENT and source.configuration.case_id == case.pk:
            value = reference_values(source.configuration)[0]
            if rule is not None and oracle is not None and (value['rule_id'], value['oracle_id']) == (rule.pk, oracle.pk):
                return {'state': 'current', 'source_id': source.pk}
            return {'state': 'older', 'source_id': source.pk}
    return {'state': 'not_published', 'source_id': None}


def proofs(case):
    rows = public_evidence(case.evidence.filter(kind='policy_decision')).order_by('-pk').only('id', 'version')[:25]
    return [{'id': row.pk, 'version': row.version} for row in rows]


READ = obj({
    'revision': REVISION, 'organisation': TEXT, 'is_home': BOOLEAN, 'home_case_id': nullable(UUID),
    'card': nullable(CARD), 'rule': nullable(obj({'id': ID, 'version': {'type': 'integer', 'minimum': 1},
        'owner': PERSON, 'price_check_owner': PERSON, 'status': STATUS, 'has_contingency': BOOLEAN})),
    'examples': nullable(obj({'id': ID, 'version': {'type': 'integer', 'minimum': 1}, 'status': STATUS,
        'items': array(EXAMPLE, limit=2)})),
    'publication': obj({'state': choice('not_published', 'current', 'older'), 'source_id': nullable(ID)}),
    'can': obj({action: BOOLEAN for action in ACTIONS}),
    'people': array(obj({'id': ID, 'name': TEXT}), limit=500), 'roles': array(TEXT, limit=40),
    'proofs': array(obj({'id': ID, 'version': ID}), limit=25),
    'outputs': array(obj({'key': TEXT, 'label': TEXT}), limit=10),
    'running': array(obj({'key': TEXT, 'label': TEXT}), limit=10),
    'contingency_bases': array(obj({'key': TEXT, 'label': TEXT}), limit=5), 'default_contingency': CONTINGENCY,
})


@endpoint(response=READ, summary='Read the costing rate card, its price check, confirmations and use for the organisation')
def costing_rule(request, case_id):
    actor = request.user
    case = workspace(actor, case_id)
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    rule = newest(case, RULE_REFERENCE)
    oracle = CostingOracle.objects.filter(rule=rule, reference=CHECK_REFERENCE).order_by('-version').first() if rule else None
    card = card_of(case, rule) if rule else None
    directory = people(case)
    owner = rule.payload if rule else {}
    rule_status = review_status(rule) if rule else None
    oracle_status = review_status(rule, oracle) if oracle else None
    # 5 Dec 2026: a rate card without contingency is never confirmed; a version confirmed before stays confirmed.
    contingent = rule is not None and has_contingency(rule.payload)
    can_review = contingent and allowed(native.authority, actor, rule) and rule_status != 'confirmed'
    # 4 Dec 2026: the examples are confirmed against a confirmed rule, so the rule owner goes first.
    can_check = (contingent and oracle is not None and rule_status == 'confirmed'
                 and allowed(native.authority, actor, rule, oracle) and oracle_status != 'confirmed')
    publication = published(case, rule, oracle)
    can = {
        'rate_card': all(allowed(require, actor, case, a) for a in ('costing.capture', 'evidence.add')),
        'examples': rule is not None and actor.pk == owner.get('oracle_owner_id')
                    and all(allowed(require, actor, case, a) for a in ('costing.oracle.capture', 'evidence.add')),
        'rule_review': can_review, 'oracle_review': can_check,
        'publish': rule is not None and oracle is not None and rule_status == oracle_status == 'confirmed'
                   and publication['state'] != 'current'
                   and all(allowed(require, actor, case, a) for a in ('policy.configure', 'policy.activate', 'evidence.add')),
    }
    return {
        'revision': case.revision, 'organisation': case.tenant, 'is_home': rule_set is not None and rule_set.home_id == case.pk,
        'home_case_id': rule_set.home_id if rule_set else None, 'card': card,
        'rule': {'id': rule.pk, 'version': rule.version, 'owner': named(case, owner['owner_id'], owner['owner_role'], directory),
                 'price_check_owner': named(case, owner['oracle_owner_id'], owner['oracle_role'], directory),
                 'status': rule_status, 'has_contingency': contingent} if rule else None,
        'examples': {'id': oracle.pk, 'version': oracle.version, 'status': oracle_status,
                     'items': [example_rows(card, rule, row, oracle) for row in oracle.payload['scenarios']]}
                    if oracle and card else None,
        'publication': publication, 'can': can, 'people': [{'id': pk, 'name': person_name(u)} for pk, u in directory.items()],
        'roles': OWNER_ROLES, 'proofs': proofs(case), 'outputs': [{'key': k, 'label': v} for k, v in outputs_of(rule)],
        'running': [{'key': k, 'label': v} for k, v in (running_lines(card, rule=rule.payload) if card else RUNNING_COSTS)],
        'contingency_bases': [{'key': k, 'label': v} for k, v in CONTINGENCY_BASES],
        'default_contingency': DEFAULT_CONTINGENCY,
    }


RATE_CARD = {'action': {'const': 'rate_card'}, 'revision': REVISION, 'card': CARD, 'predecessor_id': nullable(ID),
             'evidence_id': ID, 'owner_id': ID, 'owner_role': choice(*OWNER_ROLES), 'price_check_owner_id': ID,
             'price_check_role': choice(*OWNER_ROLES)}
SCENARIO = {'days': array(KEYED, limit=20), 'running': array(KEYED, limit=10)}
EXAMPLES = {'action': {'const': 'examples'}, 'revision': REVISION, 'rule_id': ID, 'predecessor_id': nullable(ID),
            'normal': obj({**SCENARIO, 'expected': array(KEYED, limit=10)}),
            'exception': obj({**SCENARIO, 'unknown': {**TEXT, 'maxLength': 100}})}
REVIEW = {'revision': REVISION, 'rule_id': ID, 'verdict': choice('confirm', 'dispute', 'withdraw')}
PUBLISH = {'action': {'const': 'publish'}, 'revision': REVISION, 'rule_id': ID, 'oracle_id': ID, 'evidence_id': ID}


@endpoint(method='POST', request={'oneOf': [
    obj(RATE_CARD), obj(EXAMPLES), obj({'action': {'const': 'rule_review'}, **REVIEW}),
    obj({'action': {'const': 'oracle_review'}, **REVIEW, 'oracle_id': ID}), obj(PUBLISH)]},
    response=obj({'id': ID, 'revision': REVISION}), status=201,
    summary='Enter the rate card or price check, confirm them, or use the rule for the organisation')
def command(request, case_id, *, body):
    actor = request.user
    case = workspace(actor, case_id)
    action = body['action']
    row = {'rate_card': enter_rate_card, 'examples': enter_examples, 'rule_review': confirm, 'oracle_review': confirm,
           'publish': publish}[action](actor, case, body)
    case.refresh_from_db(fields=['revision'])
    return {'id': row.pk, 'revision': case.revision}


def proof_for(case, evidence_id):
    proof = public_evidence(case.evidence.filter(pk=evidence_id, kind='policy_decision')).first()
    if proof is None:
        raise ValidationError('Choose a recorded signed decision in this workspace.')
    return proof


def parameter_proofs(actor, case, card, proof):
    out = {}
    names = {f'rate:{row["key"]}': row['name'] for row in card['roles']}
    names.update({f'margin:{key}': label for key, label in MARGINS})
    if 'contingency' in card:
        names['contingency:rate'] = 'Contingency'
    for key, name in names.items():
        body = json.dumps({'parameter': key, 'label': name, 'decision_evidence_id': proof.pk}, sort_keys=True)
        out[key] = add_evidence(actor, case.pk, 'p14_parameter', body, 'rate-card/v1').pk
    return out


@transaction.atomic
def enter_rate_card(actor, case, body):
    card = checked({'contingency': DEFAULT_CONTINGENCY, **body['card']}, require_contingency=True)
    native.locked(actor, case.pk, 'costing.capture', body['revision'])
    directory = people(case)
    owner_id, check_id = body['owner_id'], body['price_check_owner_id']
    if owner_id == check_id:
        raise ValidationError('The price check must be owned by someone other than the rule owner.')
    if owner_id not in directory or check_id not in directory:
        raise ValidationError('Choose people who have staff accounts in this organisation.')
    proof = proof_for(case, body['evidence_id'])
    previous = newest(case, RULE_REFERENCE)
    if (previous.pk if previous else None) != body['predecessor_id']:
        raise ValidationError('Stale revision; the rate card changed since you opened it.')
    stored = add_evidence(actor, case.pk, 'p14_rate_card', json.dumps(card, sort_keys=True), 'rate-card/v1')
    rule = rule_from_rate_card(
        card, parameter_evidence=parameter_proofs(actor, case, card, proof),
        calculator_version=f'v{(previous.version if previous else 0) + 1}', source_locator=f'Rate card entered in Setup (evidence {stored.pk})',
        owner_id=owner_id, oracle_owner_id=check_id, owner_role=body['owner_role'], oracle_role=body['price_check_role'])
    evidence = add_evidence(actor, case.pk, 'p14_rule', json.dumps(rule, sort_keys=True), 'rate-card/v1')
    return native.capture_rule(actor, case.pk, RULE_REFERENCE, evidence.pk, None, body['predecessor_id'])


def scenario_inputs(card, rule, part, unknown=None):
    rows = inputs_for(card, {r['key']: r['value'] for r in part['days']},
                      {r['key']: r['value'] for r in part['running']}, rule=rule)
    if unknown is not None:
        if unknown not in {row['key'] for row in rows}:
            raise ValidationError('Choose which value is unknown from the card’s roles and running costs.')
        rows = [dict(row, value=None) if row['key'] == unknown else row for row in rows]
    return rows


@transaction.atomic
def enter_examples(actor, case, body):
    rule = native.rule_for(case, body['rule_id'])
    if newest(case, RULE_REFERENCE).pk != rule.pk:
        raise ValidationError('These examples must be for the current rate card.')
    if actor.pk != rule.payload['oracle_owner_id']:
        raise PermissionDenied('Only the price-check owner enters the examples.')
    native.locked(actor, case.pk, 'costing.oracle.capture', body['revision'])
    card = card_of(case, rule)
    if card is None:
        raise ValidationError('The rate card for this rule is not available.')
    normal, exception = body['normal'], body['exception']
    expected = {row['key']: row['value'] for row in normal['expected']}
    outputs = [key for key, _ in outputs_of(rule)]
    if set(expected) != set(outputs):
        raise ValidationError('Enter every expected amount for the normal example: '
                              + ', '.join(label.lower() for _, label in outputs_of(rule)) + '.')
    normal_inputs = scenario_inputs(card, rule.payload, normal)
    exception_inputs = scenario_inputs(card, rule.payload, exception, exception['unknown'])
    currency = rule.payload['currency']
    try:
        values = [{'key': key, 'unit': currency, 'value': format(number(expected[key]).normalize(), 'f')}
                  for key in outputs]
    except Exception:
        raise ValidationError('Expected amounts must be numbers.') from None
    held = calculate(rule.payload, exception_inputs)
    if held['status'] != 'held' or any(row['value'] is not None for row in held['values']
                                       if row['key'] == 'project_cost' or row['key'].startswith('price:')):
        raise ValidationError('The value you marked unknown must leave the project unpriced.')
    proof = {
        'rule_sha256': rule.sha256, 'calculator_ref': rule.payload['calculator_ref'],
        'calculator_version': rule.payload['calculator_version'], 'source_class': 'independent_owner_examples',
        'source_locator': 'Price-check examples entered in Setup by the price-check owner',
        'scenarios': [
            {'key': 'normal', 'scenario': 'normal', 'inputs': normal_inputs,
             'expected': {'status': 'known', 'values': values, 'findings': []}},
            {'key': 'exception', 'scenario': 'exception', 'inputs': exception_inputs,
             'expected': {'status': 'held', 'findings': held['findings'],
                          # 5 Dec 2026: a breakdown line the unknown value does not touch (say the operational
                          # costs when a role's days are unknown) stays known; the total cost and prices are held.
                          'values': [{'key': row['key'], 'unit': currency, 'value': row['value']}
                                     for row in held['values']]}}]}
    evidence = add_evidence(actor, case.pk, 'p14_oracle', json.dumps(proof, sort_keys=True), 'price-check/v1')
    return native.capture_oracle(actor, case.pk, rule.pk, CHECK_REFERENCE, evidence.pk, None, body['predecessor_id'])


@transaction.atomic
def confirm(actor, case, body):
    rule = native.rule_for(case, body['rule_id'])
    oracle = native.oracle_for(rule, body['oracle_id']) if body['action'] == 'oracle_review' else None
    native.locked(actor, case.pk, 'costing.oracle.review' if oracle else 'costing.rule.review', body['revision'])
    note = json.dumps({'verdict': body['verdict'], 'rule_id': rule.pk, 'oracle_id': oracle.pk if oracle else None,
                       'rule_sha256': rule.sha256}, sort_keys=True)
    proof = add_evidence(actor, case.pk, 'p14_review', note, 'setup-confirmation/v1')
    return native.review(actor, case.pk, rule.pk, oracle.pk if oracle else None, body['verdict'],
                         f'setup-{uuid.uuid4().hex}', proof.pk, None)


@transaction.atomic
def publish(actor, case, body):
    """Draft, validate and switch on the costing rule on this workspace, then share it with the organisation."""
    rule = native.rule_for(case, body['rule_id'])
    oracle = native.oracle_for(rule, body['oracle_id'])
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    if rule_set is None or rule_set.home_id != case.pk:
        raise ValidationError('The organisation’s rules are set on its home workspace.')
    native.locked(actor, case.pk, 'policy.configure', body['revision'])
    for action, step in (('policy.configure', 'prepare and validate the rule'), ('policy.activate', 'switch the rule on')):
        if not allowed(require, actor, case, action):
            raise ValidationError(f'Using this rule for the organisation needs someone who can {step} for this workspace.')
    if newest(case, RULE_REFERENCE).pk != rule.pk or published(case, rule, oracle)['state'] == 'current':
        raise ValidationError('This is not the current rate card, or the organisation already uses it.')
    reviews = (native.confirmed(rule), native.confirmed(rule, oracle))
    proof = proof_for(case, body['evidence_id'])
    value = {'rule_id': rule.pk, 'rule_sha256': rule.sha256, 'rule_review_id': reviews[0].pk, 'oracle_id': oracle.pk,
             'oracle_sha256': oracle.sha256, 'oracle_review_id': reviews[1].pk}
    draft = draft_costing_policy(actor, case.pk, value, proof.pk, timezone.now() - timedelta(seconds=1))
    transition(actor, draft.pk, 'validated')
    source = scopes.create(actor, draft.pk, 'organization', case.tenant, [])
    scopes.transition(actor, source.pk, 'validated')
    scopes.transition(actor, source.pk, 'active')
    # 6 Dec 2026: the organisation's rule prices every project. Projects that have priced nothing yet follow this version
    # now; a project with priced work keeps its rule and figures (apps/policy/organisation_rules.has_own).
    organisation_rules.apply_to_existing_projects(case.tenant, case.synthetic, [COMPONENT], requested_by=actor,
                                                  refresh=[COMPONENT])
    return source

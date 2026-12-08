"""PSL's costing rule from its rate card (3 Dec 2026, from the PMO's "PMO - Costing Template.xlsx").

PSL prices a project the way its costing spreadsheet does:

* each role has a monthly rate; its daily rate is the monthly rate divided by the working days per month (20);
* a role's cost on a project is the days allocated to it times its daily rate;
* the project cost is the sum of the role costs plus any running costs (infrastructure, QA operations, AI);
* the price is the project cost plus a margin: standard (20%), baseline (15%, if the client pushes back) and floor (10%,
  never go below).

5 Dec 2026 (PSL's PMO operations document: "resource cost, contingency cost and profit margins"): the cost is broken down
into the resource cost, the operational and third-party costs (cloud infrastructure and hosting, QA, AI, third-party API
integrations, security assessments and penetration testing, maintenance and post-deployment support), and a contingency;
the total cost is their sum and the margins apply to it. PSL confirmed a 10% default for new cards. The default base
is resource cost, and the exact percentage and base are saved on the reviewed rate card.

A rate card entered before 5 Dec has no contingency. Its rule is rebuilt exactly as it was (three running costs, no
breakdown), so a version already confirmed keeps working and priced projects keep their figures, but such a version can no
longer be confirmed: unknown is never zero, and a contingency of 0 counts only when it is recorded as 0.

7 Dec 2026 (design engineer, CON-SP-RULE): the card holds a daily rate per role; monthly rates and working days go. A
card saved before keeps its monthly form (its hash pins its rule), and is read as daily rates through `daily_rate`, rounded
to the kobo exactly as its rule's parameters already are, so its costings reproduce unchanged. A daily card's rule is
confirmed by role (`BY_ROLE`): whoever is the PMO Lead, then whoever is Finance, as Who does what names them.

`rule_from_rate_card` turns that rate card into the platform's declared costing calculation (adapters/costing.py): the
daily rates and margin factors are fixed parameters, the days and running costs are the project's inputs, and the
outputs are the project cost and the three prices. The rates and margins are PSL's own values, entered by PSL in Setup;
nothing here supplies a value. Each parameter still needs its own decision proof, as every costing parameter does.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError

# The running costs of a card entered before 5 Dec 2026 (PSL's workbook lines), kept so its rule rebuilds unchanged.
LEGACY_RUNNING_COSTS = (('infrastructure', 'Infrastructure running cost'), ('qa_operations', 'QA running cost'),
                        ('ai', 'AI cost'))
RUNNING_COSTS = (('infrastructure', 'Cloud infrastructure and hosting'), ('qa_operations', 'QA running cost'),
                 ('ai', 'AI cost'), ('third_party_apis', 'Third-party API integrations'),
                 ('security_testing', 'Security assessments and penetration testing'),
                 ('maintenance', 'Maintenance and post-deployment support'))
MARGINS = (('standard', 'Standard margin'), ('baseline', 'Baseline margin'), ('floor', 'Minimum margin (floor)'))
CONTINGENCY_BASES = (('resource_cost', 'Resource cost'), ('resource_and_operational_cost', 'Resource and operational costs'))
DEFAULT_CONTINGENCY_BASE = 'resource_cost'
DEFAULT_CONTINGENCY_RATE = '0.1'
BREAKDOWN = ('resource_cost', 'operational_cost')
# 7 Dec 2026: a daily-rate card's rule names no person; the PMO Lead and Finance confirm it as their roles (apps/pmo/costing.py).
BY_ROLE = 'psl-rate-card:by-role'
OWNER_ROLE, FINANCE_ROLE = 'PMO Lead', 'Finance'
CENT = Decimal('0.01')


def _money(value, label):
    try:
        number = Decimal(str(value))
    except Exception:
        raise ValidationError(f'{label}: enter a number.') from None
    if not number.is_finite() or number < 0:
        raise ValidationError(f'{label}: enter zero or more.')
    return number


def _text(number):
    return format(number.normalize(), 'f') if number == number.to_integral() else format(number, 'f')


def running_lines(card, *, rule=None):
    """Use the operational cost inputs declared on the exact saved rule."""
    if rule is not None:
        keys = {item['key'] for item in rule['inputs']}
        choices = RUNNING_COSTS if 'operational_cost' in rule['outputs'] else LEGACY_RUNNING_COSTS
        return [(key, label) for key, label in choices if f'running:{key}' in keys]
    return RUNNING_COSTS if 'contingency' in card else LEGACY_RUNNING_COSTS


def has_contingency(rule):
    """Whether a rate-card rule (its payload) carries a contingency line."""
    return 'contingency' in rule.get('outputs', [])


def require_contingency(rule):
    """A rate-card rule without a contingency cannot be confirmed; other declared calculators are not affected."""
    if rule.get('calculator_ref') == 'psl-rate-card' and not has_contingency(rule):
        raise ValidationError('This rate card has no contingency, so it cannot be confirmed. Change the rate card and '
                              'enter PSL’s contingency percentage (0 only if PSL decided on none).')


def _contingency(value):
    if not isinstance(value, dict) or value.get('rate') in (None, ''):
        raise ValidationError('Contingency: enter PSL’s contingency percentage (0 only if PSL decided on none).')
    rate = _money(value['rate'], 'Contingency')
    if rate >= 1:
        raise ValidationError('Contingency: enter it as a fraction, e.g. 0.1 for 10%.')
    base = value.get('base') or DEFAULT_CONTINGENCY_BASE
    if base not in dict(CONTINGENCY_BASES):
        raise ValidationError('Contingency: choose whether it applies to the resource cost or to resource and '
                              'operational costs.')
    return {'rate': format(rate.normalize(), 'f'), 'base': base}   # '0.10' and '0.1' are the same rate


def checked(card, *, require_contingency=False):
    """The rate card in canonical form, or a ValidationError naming what to fix.

    A card entered from 5 Dec 2026 must carry its contingency (`require_contingency`); a stored card from before keeps
    its own form (no contingency key), so its hash and rule stay the same.
    """
    if not isinstance(card, dict):
        raise ValidationError('Enter the rate card.')
    roles = card.get('roles') or []
    if not 1 <= len(roles) <= 20:
        raise ValidationError('Enter between 1 and 20 roles.')
    keys = set()
    out_roles = []
    monthly = 'working_days' in card   # a card saved before 7 Dec 2026
    for row in roles:
        key, name = str(row.get('key', '')).strip(), str(row.get('name', '')).strip()
        if not key or not key.replace('_', '').isalnum() or key in keys or not name:
            raise ValidationError('Each role needs a name and its own short key (letters, numbers and _).')
        keys.add(key)
        if monthly:
            rate = _money(row.get('monthly_rate'), f'{name} monthly rate')
            if rate == 0:
                raise ValidationError(f'{name}: the monthly rate must be more than zero.')
            out_roles.append({'key': key, 'name': name, 'monthly_rate': _text(rate)})
            continue
        value = row.get('daily_rate')
        if value is None or str(value).strip() == '':
            raise ValidationError(f'{name}: enter the daily rate. An unknown rate is never counted as zero.')
        rate = _money(str(value).replace(',', '').strip(), f'{name} daily rate')
        if rate == 0:
            raise ValidationError(f'{name}: the daily rate must be more than zero. An unknown rate is never counted as zero.')
        if rate != rate.quantize(CENT):
            raise ValidationError(f'{name}: enter the daily rate in naira, to the kobo at most.')
        out_roles.append({'key': key, 'name': name, 'daily_rate': _text(rate)})
    days = card.get('working_days')
    if monthly and (type(days) is not int or not 1 <= days <= 31):
        raise ValidationError('Working days per month: enter a whole number from 1 to 31.')
    margins = card.get('margins') or {}
    out_margins = {}
    for key, label in MARGINS:
        value = _money(margins.get(key), label)
        if value >= 1:
            raise ValidationError(f'{label}: enter it as a fraction, e.g. 0.2 for 20%.')
        out_margins[key] = _text(value)
    if not Decimal(out_margins['standard']) >= Decimal(out_margins['baseline']) >= Decimal(out_margins['floor']):
        raise ValidationError('The standard margin must be at least the baseline, and the baseline at least the floor.')
    currency = card.get('currency', 'NGN')
    if not (isinstance(currency, str) and len(currency) == 3 and currency.isalpha() and currency.isupper()):
        raise ValidationError('Currency: a three-letter code such as NGN.')
    out = {'roles': out_roles, 'margins': out_margins, 'currency': currency}
    if monthly:
        out['working_days'] = days
    if require_contingency or 'contingency' in card:
        out['contingency'] = _contingency(card.get('contingency'))
    return out


def rule_from_rate_card(card, *, parameter_evidence, calculator_version, source_locator, owner_id, oracle_owner_id,
                        owner_role='pmo-lead', oracle_role='finance-lead', by_role=False):
    """The declared costing calculation for this rate card.

    `parameter_evidence` maps each parameter key (`rate:<role>`, `margin:<name>`, `contingency:rate`) to the evidence id of its decision proof.
    `by_role` (7 Dec 2026): the rule names no person; Finance approves it, as its role (a rule saved earlier names the PMO Lead too).
    """
    card = checked(card)
    currency = card['currency']
    if by_role:
        owner_id, oracle_owner_id, owner_role, oracle_role = None, None, FINANCE_ROLE, FINANCE_ROLE
    inputs, parameters, nodes = [], [], []

    def node(key, op, left, right, places=2):
        nodes.append({'key': key, 'unit': currency, 'operation': op, 'operands': [left, right],
                      'decimal_places': places, 'rounding': 'half_up'})
        return 'node:' + key

    def parameter(key, value, unit):
        if key not in parameter_evidence:
            raise ValidationError(f'A decision proof is needed for {key}.')
        parameters.append({'key': key, 'unit': unit, 'value': value, 'evidence_id': parameter_evidence[key]})
        return 'parameter:' + key

    total = None
    for key, _, daily in role_rates(card):
        inputs.append({'key': f'days:{key}', 'unit': 'days'})
        rate = parameter(f'rate:{key}', _text(daily), currency)
        cost = node(f'cost:{key}', 'multiply', f'input:days:{key}', rate)
        total = cost if total is None else node(f'subtotal:{key}', 'add', total, cost)
    resources = total
    if 'contingency' in card:
        outputs = breakdown(card, inputs, nodes, node, parameter)
    else:   # a card from before 5 Dec 2026: its rule exactly as it was built then
        for key, _ in LEGACY_RUNNING_COSTS:
            inputs.append({'key': f'running:{key}', 'unit': currency})
            total = node(f'with:{key}', 'add', total, f'input:running:{key}')
        nodes[-1]['key'] = 'project_cost'
        outputs = ['project_cost']
    project_cost = 'node:project_cost'
    for key, _ in MARGINS:
        factor = parameter(f'margin:{key}', _text(Decimal(1) + Decimal(card['margins'][key])), 'factor')
        node(f'price:{key}', 'multiply', project_cost, factor)
        outputs.append(f'price:{key}')
    if resources == project_cost:   # pragma: no cover - there is always at least one running cost
        raise ValidationError('The rule needs its running costs.')
    from apps.documents.contracts import digest

    rule = {
        'implementation': 'declared_decimal_graph_v1', 'implementation_version': '1',
        'calculator_ref': 'psl-rate-card', 'calculator_version': calculator_version,
        'calculator_sha256': digest(card), 'contract_basis': BY_ROLE if by_role else 'psl-rate-card', 'currency': currency,
        'source_class': 'supplied_contract', 'source_locator': source_locator,
        'owner_id': owner_id, 'owner_role': owner_role, 'oracle_owner_id': oracle_owner_id, 'oracle_role': oracle_role,
        'override_mode': 'new_rule_version', 'inputs': inputs, 'parameters': parameters, 'nodes': nodes,
        'outputs': outputs,
    }
    from adapters.costing import graph

    graph(rule)
    return rule


def breakdown(card, inputs, nodes, node, parameter):
    """The cost breakdown after the role costs: resource cost, operational costs, contingency, total cost.

    The last role node becomes `resource_cost`; the running costs add up to `operational_cost`; the contingency is the
    card's percentage of its base; the total cost (`project_cost`) is the three together. Returns the cost outputs.
    """
    currency = card['currency']
    nodes[-1]['key'] = 'resource_cost'   # nothing refers to the last role node yet
    operational = None
    for key, _ in RUNNING_COSTS:
        inputs.append({'key': f'running:{key}', 'unit': currency})
        ref = f'input:running:{key}'
        operational = ref if operational is None else node(f'operational:{key}', 'add', operational, ref)
    nodes[-1]['key'] = 'operational_cost'
    base = 'node:resource_cost'
    if card['contingency']['base'] == 'resource_and_operational_cost':
        base = node('contingency_base', 'add', 'node:resource_cost', 'node:operational_cost')
    rate = parameter('contingency:rate', card['contingency']['rate'], 'fraction')
    node('contingency', 'multiply', base, rate)
    node('direct_cost', 'add', 'node:resource_cost', 'node:operational_cost')
    node('project_cost', 'add', 'node:direct_cost', 'node:contingency')
    return ['resource_cost', 'operational_cost', 'contingency', 'project_cost']


def inputs_for(card, days_by_role, running_costs, *, rule=None):
    """The project inputs for a costing: days per role (0 when unused) and the running costs (0 when none)."""
    card = checked(card)
    rows = [{'key': f'days:{r["key"]}', 'unit': 'days', 'value': _text(_money(days_by_role.get(r['key'], 0), r['name']))}
            for r in card['roles']]
    rows += [{'key': f'running:{key}', 'unit': card['currency'], 'value': _text(_money(running_costs.get(key, 0), label))}
             for key, label in running_lines(card, rule=rule)]
    return rows


def card_for(rule):
    """The plain rate card the rule was built from (the stored card whose hash the rule pins), or None."""
    import json

    from apps.documents.contracts import digest

    if rule.payload.get('calculator_ref') != 'psl-rate-card':
        return None
    proofs = rule.case.evidence.filter(kind='p14_rate_card')
    if rule.payload.get('contract_basis') == 'psl-rate-card:official-workbook':
        proofs = proofs.filter(source=rule.payload['source_locator'])
    for proof in proofs.order_by('-pk')[:20]:
        try:
            card = json.loads(proof.body)
        except ValueError:
            continue
        if digest(card) == rule.payload['calculator_sha256']:
            return card
    return None


def daily_rate(monthly, working_days):
    """The daily rate the card uses for a monthly rate: monthly / working days, to the kobo."""
    return (Decimal(monthly) / Decimal(working_days)).quantize(CENT, rounding=ROUND_HALF_UP)


def role_rates(card):
    """[(key, name, daily rate)] of a checked card: its own daily rates, or a monthly card's read through `daily_rate`."""
    if 'working_days' in card:
        return [(r['key'], r['name'], daily_rate(r['monthly_rate'], card['working_days'])) for r in card['roles']]
    return [(r['key'], r['name'], Decimal(r['daily_rate'])) for r in card['roles']]


def as_daily(card):
    """The card as Setup shows it (7 Dec 2026): a daily rate per role, a monthly card's rates mapped to the kobo as its rule has
    them. The stored card is never rewritten: its hash pins the rule it was confirmed for."""
    card = checked(card)
    out = {key: value for key, value in card.items() if key != 'working_days'}
    out['roles'] = [{'key': key, 'name': name, 'daily_rate': _text(rate)} for key, name, rate in role_rates(card)]
    return out

"""PSL's costing rule from its rate card (3 Dec 2026, from the PMO's "PMO - Costing Template.xlsx").

PSL prices a project the way its costing spreadsheet does:

* each role has a monthly rate; its daily rate is the monthly rate divided by the working days per month (20);
* a role's cost on a project is the days allocated to it times its daily rate;
* the project cost is the sum of the role costs plus any running costs (infrastructure, QA operations, AI);
* the price is the project cost plus a margin: standard (20%), baseline (15%, if the client pushes back) and floor (10%,
  never go below).

`rule_from_rate_card` turns that rate card into the platform's declared costing calculation (adapters/costing.py): the
daily rates and margin factors are fixed parameters, the days and running costs are the project's inputs, and the
outputs are the project cost and the three prices. The rates and margins are PSL's own values, entered by PSL in Setup;
nothing here supplies a value. Each parameter still needs its own decision proof, as every costing parameter does.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError

RUNNING_COSTS = (('infrastructure', 'Infrastructure running cost'), ('qa_operations', 'QA running cost'),
                 ('ai', 'AI cost'))
MARGINS = (('standard', 'Standard margin'), ('baseline', 'Baseline margin'), ('floor', 'Minimum margin (floor)'))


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


def checked(card):
    """The rate card in canonical form, or a ValidationError naming what to fix."""
    if not isinstance(card, dict):
        raise ValidationError('Enter the rate card.')
    roles = card.get('roles') or []
    if not 1 <= len(roles) <= 20:
        raise ValidationError('Enter between 1 and 20 roles.')
    keys = set()
    out_roles = []
    for row in roles:
        key, name = str(row.get('key', '')).strip(), str(row.get('name', '')).strip()
        if not key or not key.replace('_', '').isalnum() or key in keys or not name:
            raise ValidationError('Each role needs a name and its own short key (letters, numbers and _).')
        keys.add(key)
        rate = _money(row.get('monthly_rate'), f'{name} monthly rate')
        if rate == 0:
            raise ValidationError(f'{name}: the monthly rate must be more than zero.')
        out_roles.append({'key': key, 'name': name, 'monthly_rate': _text(rate)})
    days = card.get('working_days')
    if type(days) is not int or not 1 <= days <= 31:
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
    return {'roles': out_roles, 'working_days': days, 'margins': out_margins, 'currency': currency}


def rule_from_rate_card(card, *, parameter_evidence, calculator_version, source_locator, owner_id, oracle_owner_id,
                        owner_role='pmo-lead', oracle_role='finance-lead'):
    """The declared costing calculation for this rate card.

    `parameter_evidence` maps each parameter key (`rate:<role>`, `margin:<name>`) to the evidence id of its decision proof.
    """
    card = checked(card)
    currency, days = card['currency'], Decimal(card['working_days'])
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
    for role in card['roles']:
        inputs.append({'key': f'days:{role["key"]}', 'unit': 'days'})
        daily = (Decimal(role['monthly_rate']) / days).quantize(Decimal('0.01'))
        rate = parameter(f'rate:{role["key"]}', _text(daily), currency)
        cost = node(f'cost:{role["key"]}', 'multiply', f'input:days:{role["key"]}', rate)
        total = cost if total is None else node(f'subtotal:{role["key"]}', 'add', total, cost)
    resources = total
    for key, _ in RUNNING_COSTS:
        inputs.append({'key': f'running:{key}', 'unit': currency})
        total = node(f'with:{key}', 'add', total, f'input:running:{key}')
    nodes[-1]['key'] = 'project_cost'
    project_cost = 'node:project_cost'
    outputs = ['project_cost']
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
        'calculator_sha256': digest(card), 'contract_basis': 'psl-rate-card', 'currency': currency,
        'source_class': 'supplied_contract', 'source_locator': source_locator,
        'owner_id': owner_id, 'owner_role': owner_role, 'oracle_owner_id': oracle_owner_id, 'oracle_role': oracle_role,
        'override_mode': 'new_rule_version', 'inputs': inputs, 'parameters': parameters, 'nodes': nodes,
        'outputs': outputs,
    }
    from adapters.costing import graph

    graph(rule)
    return rule


def inputs_for(card, days_by_role, running_costs):
    """The project inputs for a costing: days per role (0 when unused) and the running costs (0 when none)."""
    card = checked(card)
    rows = [{'key': f'days:{r["key"]}', 'unit': 'days', 'value': _text(_money(days_by_role.get(r['key'], 0), r['name']))}
            for r in card['roles']]
    rows += [{'key': f'running:{key}', 'unit': card['currency'], 'value': _text(_money(running_costs.get(key, 0), label))}
             for key, label in RUNNING_COSTS]
    return rows


def card_for(rule):
    """The plain rate card the rule was built from (the stored card whose hash the rule pins), or None."""
    import json

    from apps.documents.contracts import digest

    if rule.payload.get('calculator_ref') != 'psl-rate-card':
        return None
    for proof in rule.case.evidence.filter(kind='p14_rate_card').order_by('-pk')[:20]:
        try:
            card = json.loads(proof.body)
        except ValueError:
            continue
        if digest(card) == rule.payload['calculator_sha256']:
            return card
    return None


def daily_rate(monthly, working_days):
    """The daily rate the card uses for a monthly rate: monthly / working days, to the kobo."""
    return (Decimal(monthly) / Decimal(working_days)).quantize(Decimal('0.01'))

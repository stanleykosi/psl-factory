"""PSL Group's business units, a fixed organisation setting (design engineer decision, 15 Dec 2026).

The units are set from Setup by an administrator, never uploaded by Finance. Each unit may be connected to one of the factory's own
revenue lines, named by the Overview's source key (apps/finance/overview_revenue.py), so both pages agree. Today one is connected:
SaaS, PSL's name for the PM line (projects, SOWs, invoices and payments). Everything that line issues or receives counts to its unit
automatically. A unit with no connected line shows "Not connected yet" and no figure: never zero. Other units are added by an
administrator as their lines connect. Every change is a new version and an audit event; the newest version is in force.

An organisation that has no saved version uses the default and says it is not yet confirmed. The default is the four units PSL's
management accounts and BU sheet report (design engineer, 18 Dec 2026): BaaS, IT Services, SaaS (on the PM line) and Core Banking, the name
people see for the unit PSL's report files call "Bank" (apps/finance/report_inputs.UNITS keeps that key). Migration 0104 gives the same four
units to an organisation that still has only the untouched SaaS seed of 0102.
"""
import re
import unicodedata

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Case
from apps.core.services import event
from apps.identity import primary_roles

from .business_unit_models import BusinessUnitSetting
from .rules import amount_text


class Stale(ValidationError):
    pass


PM_LINE = 'pm-projects'
DEFAULT_UNITS = [{'name': 'BaaS', 'line': None}, {'name': 'IT Services', 'line': None}, {'name': 'SaaS', 'line': PM_LINE},
                 {'name': 'Core Banking', 'line': None}]
MAX_UNITS = 12
MAX_NAME = 40
COMPONENT = 'finance.business_units'
AUDIT = 'finance.business_units_set'


def lines():
    """The revenue lines a unit may be connected to: every Overview source, and whether the factory reads it yet."""
    from .overview_revenue import SOURCES, SOURCE_ROWS
    return [{'key': row['key'], 'title': row['title'], 'connected': row['key'] in SOURCES} for row in SOURCE_ROWS]


def clean(units):
    """The units as stored: names trimmed and single-spaced, each line connected and used once, names unique ignoring case."""
    if not isinstance(units, list) or not 1 <= len(units) <= MAX_UNITS:
        raise ValidationError(f'Set between 1 and {MAX_UNITS} business units.')
    connected = {row['key'] for row in lines() if row['connected']}
    out, names, used = [], set(), set()
    for unit in units:
        if not isinstance(unit, dict) or set(unit) - {'name', 'line'} or not isinstance(unit.get('name'), str):
            raise ValidationError('Each business unit needs a name and, optionally, the line it is connected to.')
        # Refused as typed, before spaces are tidied: control, format (zero-width, direction marks) and unusual space characters.
        if any(unicodedata.category(ch)[0] == 'C' or (unicodedata.category(ch)[0] == 'Z' and ch != ' ') for ch in unit['name']):
            raise ValidationError('A unit name may use letters, digits, punctuation and ordinary spaces only.')
        name = re.sub(r' +', ' ', unit['name']).strip()
        if not name or len(name) > MAX_NAME:
            raise ValidationError(f'Each unit name must be 1 to {MAX_NAME} characters.')
        if name.casefold() in names:
            raise ValidationError(f'“{name}” is listed twice. Each unit name must be different.')
        line = unit.get('line')
        if line is not None and line not in connected:
            raise ValidationError(f'“{name}” cannot be connected to that line: it is not connected to the factory yet.')
        if line is not None and line in used:
            raise ValidationError('A line can be connected to only one business unit.')
        names.add(name.casefold())
        used.add(line)
        out.append({'name': name, 'line': line})
    return out


def current(case):
    """The business units in force for this case's organisation: units, version (None until an administrator saves or it is seeded), who and when."""
    row = BusinessUnitSetting.objects.filter(tenant=case.tenant, synthetic=case.synthetic).select_related('actor').order_by('-version').first()
    if row is None:
        return {'version': None, 'units': [dict(u) for u in DEFAULT_UNITS], 'set_by': None, 'set_at': None}
    by = row.actor.get_full_name() or row.actor.get_username() if row.actor_id else None
    return {'version': row.version, 'units': row.units, 'set_by': by, 'set_at': row.created_at}


def names(case):
    return [unit['name'] for unit in current(case)['units']]


def require_admin(actor, case):
    """Only an administrator of this organisation changes the units. The one check for the API and any other path."""
    if not (actor.is_authenticated and actor.is_active and primary_roles.is_admin(actor, case)):
        raise PermissionDenied('Only an administrator can change the business units.')


@transaction.atomic
def save(actor, case_id, units, expected_version):
    """Save the units as the next version. `expected_version` is the version the person was looking at (None for none yet)."""
    case = Case.objects.select_for_update().get(pk=case_id)
    require_admin(actor, case)
    units = clean(units)
    now = current(case)
    if now['version'] != expected_version:
        raise Stale('The business units changed while you were editing. Reload and try again.')
    row = BusinessUnitSetting.objects.create(tenant=case.tenant, synthetic=case.synthetic, version=(now['version'] or 0) + 1,
                                             units=units, actor=actor)
    event(actor, case, AUDIT, version=row.version, units=units, previous=now['units'] if now['version'] else None)
    return row


def revenue(actor, unit, first, last):
    """What the factory's own records say a connected unit's line issued and received from `first` to `last`, or None for a unit
    with no connected line. The figures are the Overview's, listed invoice by invoice and payment by payment."""
    if unit['line'] != PM_LINE:
        return None
    from apps.core import workbench
    from .overview_revenue import pm_documents
    cases = list(workbench.granted(actor, ['finance.read']).filter(kind='project'))
    if not cases:
        return None
    found = pm_documents(actor, cases, first, last)
    return {'line': unit['line'], 'projects': len(cases), 'first': first.isoformat(), 'last': last.isoformat(),
            'invoiced': amount_text(found['invoiced']), 'received': amount_text(found['received']),
            **{k: found[k] for k in ('invoices', 'payments', 'left_out', 'other_currency', 'limited')}}

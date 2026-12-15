"""Setup: PSL Group's business units (design engineer decision, 15 Dec 2026).

The units are fixed and set here by an administrator, not uploaded by Finance each month. Each unit may be connected to one of the
factory's own revenue lines (today only SaaS, the PM line). The setting is versioned and audited (apps/finance/business_units.py);
the one admin check there serves this route and any other path. Anyone who may open the workspace can read the units; only an
administrator sees `can_edit` and may save.
"""
from django.http import Http404

from apps.finance import business_units as units
from apps.finance.business_unit_models import BusinessUnitSetting
from apps.finance.overview_revenue import SOURCE_ROWS
from apps.identity import primary_roles
from apps.identity.factory_access import readable_cases

from .http import BOOLEAN, DATETIME, TEXT, Problem, array, choice, endpoint, nullable, obj

COUNT = {'type': 'integer', 'minimum': 1}
LINE_KEYS = tuple(row['key'] for row in SOURCE_ROWS)
UNIT = obj({'name': {**TEXT, 'maxLength': units.MAX_NAME}, 'line': nullable(choice(*LINE_KEYS))})
LINE = obj({'key': choice(*LINE_KEYS), 'title': TEXT, 'connected': BOOLEAN})
SHOWN = obj({**UNIT['properties'], 'line_title': nullable(TEXT), 'connected': BOOLEAN})
VERSION = obj({'version': COUNT, 'set_by': nullable(TEXT), 'set_at': DATETIME, 'units': array(TEXT, limit=units.MAX_UNITS)})
READ = obj({'organisation': TEXT, 'version': nullable(COUNT), 'confirmed': BOOLEAN, 'units': array(SHOWN, limit=units.MAX_UNITS),
            'lines': array(LINE, limit=len(LINE_KEYS)), 'set_by': nullable(TEXT), 'set_at': nullable(DATETIME), 'can_edit': BOOLEAN,
            'max_units': COUNT, 'history': array(VERSION, limit=10)})
SAVE = obj({'version': nullable(COUNT), 'units': {**array(UNIT, limit=units.MAX_UNITS), 'minItems': 1}})
HISTORY = 10


def workspace(actor, case_id):
    """The project workspace the person may open. Reading the units needs nothing more: they are names, set for the whole organisation."""
    case = readable_cases(actor).filter(pk=case_id, kind='project').first()
    if case is None:
        raise Http404
    return case


def _name(user):
    return None if user is None else user.get_full_name() or user.get_username()


def shown(actor, case):
    titles = {row['key']: row for row in units.lines()}
    now = units.current(case)
    out = [{'name': u['name'], 'line': u['line'], 'line_title': titles[u['line']]['title'] if u['line'] else None,
            'connected': bool(u['line'] and titles[u['line']]['connected'])} for u in now['units']]
    rows = BusinessUnitSetting.objects.filter(tenant=case.tenant, synthetic=case.synthetic).select_related('actor').order_by('-version')[:HISTORY]
    return {'organisation': case.tenant, 'version': now['version'], 'confirmed': now['version'] is not None, 'units': out,
            'lines': units.lines(), 'set_by': now['set_by'], 'set_at': now['set_at'], 'can_edit': primary_roles.is_admin(actor, case),
            'max_units': units.MAX_UNITS,
            'history': [{'version': r.version, 'set_by': _name(r.actor), 'set_at': r.created_at, 'units': [u['name'] for u in r.units]} for r in rows]}


@endpoint(response=READ, summary='Read PSL Group’s business units and the revenue lines they connect to')
def business_units(request, case_id):
    actor = request.user
    return shown(actor, workspace(actor, case_id))


@endpoint(method='POST', request=SAVE, response=READ, status=201, summary='Save PSL Group’s business units as the next version (administrators only)')
def save_business_units(request, case_id, *, body):
    actor = request.user
    case = workspace(actor, case_id)
    try:
        units.save(actor, case.pk, body['units'], body['version'])
    except units.Stale as exc:
        raise Problem(409, 'stale_version', exc.messages[0]) from None
    return shown(actor, case)

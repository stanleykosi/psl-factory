"""A fixed asset register added on the monthly hub as an Excel, CSV or PDF file (design engineer, 18 Dec 2026).

Chidi reads the file into rows (apps/agents/register_reader); this turns them into a draft register in the shape the asset line's own
service checks (apps.finance.ppe.REGISTER) and captures it there (ppe.capture). The draft names what the file shows and nothing more: an
item bought before the month is an opening cost, one bought in the month an addition, one sold or scrapped in the month a disposal.
Accumulated depreciation at the opening, useful lives, residual values and charge fractions are left unknown ("PSL to confirm"), never 0.
Rows Chidi could not read, and rows outside the month, are kept with the reason ("Couldn't read") and shown on the hub. Finance confirms
the draft at the line's Register station and a second person reviews it there, as for any register.
"""
import hashlib
import json
import re
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.policy.services import reference_values, resolve

from .report_calculations import period_start

READING = 'ppe_register_reading'
FILES = ('.xlsx', '.csv', '.pdf')
SOURCE_RULES = 'F07.source_rules'


def slug(text, limit=60):
    return re.sub(r'[^a-z0-9]+', '-', text.casefold()).strip('-')[:limit].strip('-')


def _month(period):
    first = period_start(period)
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return first, min(last, timezone.localdate())


def draft(rows, unread, period, entity, provider, file_ids):
    """(the register body, the rows left out with their reason)."""
    start, end = _month(period)
    label = start.strftime('%B %Y')
    left = list(unread)
    assets, events, seen = [], [], set()
    for row in rows:
        bought = date.fromisoformat(row['bought'])
        disposed = date.fromisoformat(row['disposed']) if row['disposed'] else None
        category = slug(row['category'])
        if not category:
            left.append({'row': row['row'], 'text': row['quote'], 'reason': 'The category is not clear.'})
            continue
        if bought > end:
            left.append({'row': row['row'], 'text': row['quote'], 'reason': f'Bought after {label}, so not in this month’s register.'})
            continue
        if disposed and disposed < bought:
            left.append({'row': row['row'], 'text': row['quote'], 'reason': 'The dates are not clear: it was sold or scrapped before it was bought.'})
            continue
        if disposed and disposed < start:
            left.append({'row': row['row'], 'text': row['quote'], 'reason': f'Sold or scrapped before {label}, so not in this month’s register.'})
            continue
        if disposed and disposed > end:
            disposed = None   # still owned in the month
        base = slug(row['item']) or f'row-{row["row"]}'
        asset_id, n = base, 2
        while asset_id in seen:
            asset_id, n = f'{base}-{n}', n + 1
        seen.add(asset_id)
        added = bought >= start
        assets.append({'asset_id': asset_id, 'category': category, 'capitalisation': 'capitalise', 'classification_evidence_id': file_ids['ppe_classification'],
                       # Bought in the month: nothing was held at the opening. Bought before: the opening cost is the file's cost and
                       # the depreciation already charged is not in the file, so it stays unknown.
                       'opening_cost': '0' if added else row['cost'], 'opening_accumulated': '0' if added else None,
                       'residual': None, 'life': None, 'fraction': None})
        if added:
            events.append({'event_id': f'{asset_id}-bought', 'asset_id': asset_id, 'date': bought.isoformat(), 'kind': 'addition',
                           'cost_delta': row['cost'], 'accumulated_delta': '0', 'evidence_id': file_ids['ppe_event']})
        if disposed:
            events.append({'event_id': f'{asset_id}-disposed', 'asset_id': asset_id, 'date': disposed.isoformat(), 'kind': 'disposal',
                           'cost_delta': '-' + row['cost'] if row['cost'] not in ('0', '0.00') else '0', 'accumulated_delta': None,
                           'evidence_id': file_ids['ppe_event']})
    body = {'entity': entity, 'provider': provider, 'currency': 'NGN', 'unit': 'major_currency', 'period_start': start.isoformat(),
            'period_end': end.isoformat(), 'label_as_of': end.isoformat(), 'extracted_at': timezone.now().isoformat(),
            'completeness': 'partial' if left else 'unknown', 'opening_evidence_id': file_ids['ppe_opening'], 'assets': assets,
            'events': events, 'closing_controls': {'cost': None, 'accumulated': None, 'book_value': None}}
    return body, left


def capture(actor, case, period, file, limit):
    """Read the file and capture the month's draft register through the asset line's service. Returns the register."""
    from apps.agents import register_reader
    from . import ppe
    ppe.readable(actor, case)
    name = file.name.replace('\\', '/').rsplit('/', 1)[-1]
    data = file.read(limit + 1)
    if not data or len(data) > limit:
        raise ValidationError('Choose a file under 1 MB.')
    resolved = resolve(SOURCE_RULES, case)
    if resolved.status != 'ACTIVE':
        raise ValidationError('Set the fixed asset register rules first, in Setup › Finance rules › Asset schedule.')
    rules = reference_values(resolved.configuration)[0]
    rows, unread, text = register_reader.read(name, data)
    sha = hashlib.sha256(data).hexdigest()
    source = f'hub-register:{period}:{sha[:24]}'
    if not rows:
        raise ValidationError('Chidi could not read any asset in this file. ' + ' '.join(f'Row {u["row"]}: {u["reason"]}' for u in unread[:5]))
    with transaction.atomic():
        note = f'Fixed asset register file {name[:120]} (sha256 {sha}), as Chidi read it:\n'
        file_ids = {kind: add_evidence(actor, case.pk, kind, note + text[:90000], source).pk for kind in ('ppe_opening', 'ppe_classification', 'ppe_event')}
        body, left = draft(rows, unread, period, rules['entity'], rules['provider'], file_ids)
        if not body['assets']:
            raise ValidationError('None of the assets in this file is held in ' + period_start(period).strftime('%B %Y') + '.')
        row = add_evidence(actor, case.pk, 'ppe_register', json.dumps(body, sort_keys=True), source)
        add_evidence(actor, case.pk, READING, json.dumps({'file': name[:160], 'sha256': sha, 'period': period, 'read': len(rows),
                                                          'register_evidence_id': row.pk, 'unread': left}, sort_keys=True), source)
        case.refresh_from_db(fields=['revision'])
        return ppe.capture(actor, case.pk, f'asset-register-{period}', row.pk, case.revision)


def reading_for(register):
    """What Chidi could not read in the file behind a register, or None for a register that was not read from a file here."""
    for row in Evidence.objects.filter(case=register.case, kind=READING, source__startswith='hub-register:').order_by('-pk')[:20]:
        try:
            body = json.loads(row.body)
        except ValueError:
            continue
        if body.get('register_evidence_id') == register.evidence_id:
            return {'file': body['file'], 'read': body['read'], 'unread': body['unread']}
    return None

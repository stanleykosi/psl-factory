"""Year-to-date posted sales. Only a fully reconciled set can start a review."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import hashlib
import json
import re

from . import quickbooks_reports as qb

MAX_LINES = 2500


def require(ok):
    if not ok:
        raise qb.Unavailable('sales_difference')


def identity(entry, line):
    """Stable across later close dates. A provider edit invalidates a previous choice."""
    record = [entry['Id'], entry.get('SyncToken'), entry['TxnDate'], entry.get('DocNumber'), line['Id']]
    return hashlib.sha256(json.dumps(record, separators=(',', ':')).encode()).hexdigest()[:32]


class Sales:
    def __init__(self, *, descriptions=False):
        self.lines = {}
        self.notes = {} if descriptions else None

    def collect(self, entry, line, key, signed):
        if not signed:
            return
        if len(self.lines) >= MAX_LINES:
            raise qb.Unavailable('capacity')
        number = str(entry.get('DocNumber') or '')
        position = str(line.get('Id') or '')
        require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9./_-]{0,30}', number))
        require(re.fullmatch(r'[0-9]{1,12}', position))
        ref = identity(entry, line)
        require(ref not in self.lines)
        self.lines[ref] = dict(ref=ref, date=entry['TxnDate'], account=key, journal=number,
                               line=position, amount=format(signed,'.2f'))
        if self.notes is not None:
            # Only produced in memory for an explicit, private download by the
            # current Finance Lead. Exclude private notes and mask contact details.
            text = ' '.join(str(line.get('Description') or '').split())
            text = re.sub(r'[\w.+-]+@[\w.-]+|(?:\+?\d[\s().-]*){9,}', '[redacted] ', text)
            self.notes[ref] = qb.clean(text, 200)

    def reconcile(self, chart, monthly, through):
        """A matching annual total alone cannot justify an incomplete monthly schedule."""
        posted = defaultdict(Decimal)
        touched = set()
        for item in self.lines.values():
            period = date.fromisoformat(item['date'])
            require(period.year == through.year and period <= through)
            pair = (item['account'],period.month)
            touched.add(pair)
            posted[pair] += Decimal(item['amount'])
        for key, values in monthly.items():
            if chart[key]['type'] != 'Income':
                continue
            require(len(values) == through.month)
            for month, value in enumerate(values, 1):
                pair = key, month
                if value is None:
                    require(pair not in touched)
                else:
                    # The trial balance uses debit-positive signs. Sales use credit-positive.
                    require(posted[pair] == -Decimal(value))
                    touched.discard(pair)
        require(not touched)
        return sorted(self.lines.values(),key=lambda r:(r['date'], r['journal'], r['line'], r['ref']))

"""Read complete printed amounts without treating dates and reference numbers as money."""
from decimal import Decimal
import re

NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
CURRENCY = r'(?:[₦$£€]|(?:NGN|USD|GBP|EUR)\s+)'
MONEY = re.compile(
    r'(?<![\w.(+−₦$£€-])(?<!\d,)(?:'
    + r'\(\s*(?:' + CURRENCY + r')?' + NUMBER + r'\s*\)'
    + r'|[+−-]\s*' + CURRENCY + r'\s*' + NUMBER
    + r'|[+−-]?' + NUMBER
    + r')(?!\w|[.,]\d|[%)/-])'
)
LABEL = re.compile(r'\b(?:total|net|balance|amount)\b(?:\s+(?:was|is|of|due))?\s*[:=|]?\s*'
                   r'(?:(?:NGN|USD|GBP|EUR|naira|[₦$£€])\s*)?$', re.I)


def decimal_amount(text):
    raw = text.strip().replace(',', '').replace('−', '-')
    negative = raw.startswith('(') and raw.endswith(')')
    if negative:
        raw = raw[1:-1].strip()
    sign = ''
    if raw.startswith(('+', '-')):
        sign, raw = raw[0], raw[1:].strip()
    raw = re.sub(r'^(?:NGN|USD|GBP|EUR|[₦$£€])\s*', '', raw, flags=re.I)
    if negative:
        return Decimal('-' + raw)
    return Decimal(sign + raw)


def total_spans(line):
    """A free-text total needs an amount attached to a printed total label or currency."""
    for match in MONEY.finditer(line):
        prefix = line[:match.start()]
        if LABEL.search(prefix):
            yield match


def total_position(line, value):
    return next((match.start() for match in total_spans(line) if match.group() == value), None)

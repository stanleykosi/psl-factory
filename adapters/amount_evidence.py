"""Read complete printed amounts without treating dates and reference numbers as money."""
from decimal import Decimal
import re

NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
MONEY = re.compile(r'(?<![\w.(+−-])(?<!\d,)(?:\(' + NUMBER + r'\)|[+−-]?' + NUMBER + r')(?!\w|[.,]\d|[%)/-])')
LABEL = re.compile(r'\b(?:total|net|balance|amount)\b(?:\s+(?:was|is|of|due))?\s*[:=|]?\s*'
                   r'(?:(?:NGN|USD|GBP|EUR|naira|[₦$£€])\s*)?$', re.I)


def decimal_amount(text):
    raw = text.strip().replace(',', '').replace('−', '-')
    return Decimal('-' + raw[1:-1] if raw.startswith('(') and raw.endswith(')') else raw)


def total_spans(line):
    """A free-text total needs an amount attached to a printed total label or currency."""
    for match in MONEY.finditer(line):
        prefix = line[:match.start()]
        if LABEL.search(prefix):
            yield match


def total_position(line, value):
    return next((match.start() for match in total_spans(line) if match.group() == value), None)

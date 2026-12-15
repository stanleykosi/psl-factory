"""Calendar boundaries for the read-only QuickBooks tools. Never silently reuse an unrelated period."""
import calendar
from datetime import date, timedelta
import re

from apps.finance.report_calculations import period_after
from .chat_report_intents import MONTH, RELATIVE_MONTH, dates, has, month_words

COMPARE = r'compar\w*|versus|vs|change\w*|difference|trend|previous period|how did .+ do against'
QUARTER = r'q\s*[1-4]|quarters?|quarterly|qtd'
RANGE = r'from|through|until|between|to|since'
WHEN = (r'(?:last|this|prior|current|previous) (?:month|year)|today|yesterday|20\d\d(?:[-/]\d{1,2})?|'
        r'to date|ytd|mtd|same time last year|weeks?|days? ago|fiscal|financial year|' + RELATIVE_MONTH + '|' + QUARTER + '|' + MONTH)
UNSUPPORTED = (r'weeks?|weekly|fiscal|financial year|fy\s*\d*|tomorrow|next (?:year|quarter)|'
               r'(?:past|last|next|previous)\s+\w+\s+(?:days|months|years|quarters)|'
               r'\w+\s+(?:days|years|quarters) ago|rolling|fortnight|half.year|h[12]')


def _last(day):
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _shift(day, months, *, preserve_end=False):
    first = date.fromisoformat(period_after(day, months) + '-01')
    last = _last(first)
    return last if preserve_end and day == _last(day) else first.replace(day=min(day.day, last.day))


def _prior(span, months):
    return _shift(span[0], -months), _shift(span[1], -months, preserve_end=True)


def _previous(previous):
    if previous.get('start') and previous.get('end'):
        return date.fromisoformat(previous['start']), date.fromisoformat(previous['end'])


def _quarters(q, today, prior):
    """Read calendar quarters only. A fiscal boundary must be supplied as explicit dates."""
    matches = list(re.finditer(
        r'\b(?:(?:q\s*([1-4])|(first|second|third|fourth)(?: calendar)? quarter)(?: (?:of )?(20\d\d))?'
        r'|(?:(this|current|last|previous|prior)(?: calendar)? quarter)|quarter to date|qtd)\b', q))
    if not 1 <= len(matches) <= 2:
        raise ValueError
    rest = q
    for match in reversed(matches):
        rest = rest[:match.start()] + ' ' + rest[match.end():]
    if has(MONTH + r'|quarter|20\d\d|today|last month|this month|last year|this year', rest):
        raise ValueError
    current = today.replace(month=1 + 3 * ((today.month - 1) // 3), day=1)
    spans = []
    for match in matches:
        digit, word, year, relative = match.groups()
        if digit or word:
            number = int(digit) if digit else 1 + ('first', 'second', 'third', 'fourth').index(word)
            begin = date(int(year or today.year), number * 3 - 2, 1)
            if not year and begin > today:
                begin = begin.replace(year=begin.year - 1)
        elif relative in ('previous', 'prior') and prior and len(matches) == 1:
            begin = _shift(prior[0].replace(month=1 + 3 * ((prior[0].month - 1) // 3), day=1), -3)
        else:
            begin = _shift(current, -3) if relative in ('last', 'previous', 'prior') else current
        spans.append((begin, min(today, _shift(begin, 3) - timedelta(days=1))))
    if (len(spans) == 2 and has(COMPARE, q) and spans[0][0] == current
            and spans[1][0] == _shift(current, -3) and not has('whole|full|entire', q)):
        spans[1] = _prior(spans[0], 3)
    if has(COMPARE, q) and len(spans) == 1:
        if (prior and matches[0][4] in ('previous', 'prior') and prior[0] == _shift(spans[0][0], 3)
                and (prior[1] - prior[0]).days <= 91):
            spans = [prior, _prior(prior, 3)]
        else:
            spans.append(_prior(spans[0], 3))
    return spans


def _years(q, today, years):
    if len(years) > 2:
        raise ValueError
    if not years:
        year = today.year - int(has('last year|previous year', q) and not has('year.to.date|ytd|this year', q))
        years = [year]
    spans = [(date(year, 1, 1), min(date(year, 12, 31), today)) for year in years]
    if len(spans) == 1 and has(COMPARE, q):
        spans.append(_prior(spans[0], 12))
    return spans


def _months(q, today, prior, bound):
    anchor, cutoff = '', ''
    if prior and prior[0].day == 1 and prior[0].month == prior[1].month:
        anchor, cutoff = prior[0].isoformat()[:7], prior[1].isoformat()
    resolved = month_words(q, today, anchor, cutoff)
    pairs = dates(resolved, today, 'accounts')
    if len(pairs) > 2:
        raise ValueError
    years = [int(y) for y in re.findall(r'\b(20\d\d)\b', q)]
    if ((has('year.to.date|ytd|this year|last year|previous year|calendar year', q) and not has(MONTH, q))
            or not pairs and years):
        return _years(q, today, years)
    spans = [tuple(map(date.fromisoformat, bound(*p))) for p in pairs]
    compare = has(COMPARE, q)
    if len(spans) == 2 and not compare and has(RANGE, q):
        first = date.fromisoformat(pairs[0][1]) if pairs[0][1] else spans[0][0]
        return [(first, spans[1][1])]
    if len(spans) == 1 and has('since', q):
        return [(date.fromisoformat(pairs[0][1]) if pairs[0][1] else spans[0][0], today)]
    if len(spans) == 2 and compare and has('this month|month to date|mtd', q) and has(
            'last month|previous month|prior month', q) and not has('whole|full|entire', q):
        spans = [(a, b.replace(day=min(today.day, b.day))) for a, b in spans]
    if not spans:
        if has(r'since|20\d\d|(?:last|past|previous|next) \w+ months|[0-9]+[/.][0-9]+', q):
            raise ValueError
        spans = [prior] if prior and not has(r'current|latest|now', q) else [(today.replace(day=1), today)]
    if compare and len(spans) == 1:
        if pairs and prior and spans[0] != prior and not has('this month|today|mtd', q):
            spans.insert(0, prior)
        else:
            begin, end = spans[0]
            if begin.day != 1:
                raise ValueError
            if begin.month == end.month:
                months = 1
            elif begin.month in (1, 4, 7, 10) and end.month == begin.month + 2:
                months = 3
            elif begin.month == 1:
                months = 12
            else:
                raise ValueError
            spans.append(_prior(spans[0], months))
    return spans


def bounds(q, previous, today, bound):
    prior = _previous(previous)
    if has(UNSUPPORTED, q) or has(r'q\s*(?:[05-9]|\d\d+)', q):
        raise ValueError
    if has(QUARTER, q):
        spans = _quarters(q, today, prior)
    elif has('same (?:month|period|time) (?:last year|a year ago)', q):
        base = re.sub(r'\bsame (?:month|period|time) (?:last year|a year ago)\b', '', q)
        selections = dates(base, today, 'accounts')
        if len(selections) > 1:
            raise ValueError
        selected = tuple(map(date.fromisoformat, bound(*selections[0]))) if selections else prior or (
            today.replace(day=1), today)
        spans = ([selected] if has(COMPARE, q) else []) + [_prior(selected, 12)]
    else:
        spans = _months(q, today, prior, bound)
    if any(first.year < 2000 or first > last or last > today for first, last in spans):
        raise ValueError
    return list(dict.fromkeys((a.isoformat(), b.isoformat()) for a, b in spans))

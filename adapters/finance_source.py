"""Bind proposed figures to numbered lines from the original Finance file."""
import re
import calendar
from decimal import InvalidOperation, localcontext

from django.core.exceptions import ValidationError

from .amount_evidence import MONEY, NUMBER, decimal_amount, total_spans

FACTORS = {'units': 1, 'thousands': 1000, 'millions': 1000000}
CELL = re.compile(r'\b([A-Z]{1,3}[1-9]\d*)\b')
CONTROL = re.compile(r'\b(?:signed\s+net|net\s+(?:control\s+)?total|(?:control|grand|check)\s+total)\b', re.I)
HEADING_UNIT = re.compile(r'\b(?:figures|table|values|amounts|expressed|presented|stated|shown|printed)'
                          r'\s+(?:are\s+)?in\s+(thousands|millions|units)\b|'
                          r'\b(?:NGN|USD|GBP|EUR)\s+(thousands|millions|units)\b', re.I)


def signed_control(lines):
    """Compare an explicitly complete list of labelled values with a separate printed net."""
    text = ' '.join(lines.values()).lower()
    if not re.search(r'\b(?:only (?:signed )?entries|no other rows|two entries)\b', text):
        return None
    if len(set(re.findall(r'\b(?:ngn|usd|gbp|eur)\b', text))) != 1:
        return None
    scales = set(re.findall(r'\b(?:thousands|millions|units)\b', text)) - {'units'}
    if len(scales) > 1:
        return None
    totals = [(n, m) for n, text in lines.items() if CONTROL.search(text) for m in total_spans(text)]
    if len(totals) != 1:
        return None
    for number, line in lines.items():
        if number == totals[0][0] or not re.search(r'\b(?:and|row)\b', line, re.I):
            continue
        entries = list(MONEY.finditer(line))
        if len(entries) != 2 or any(word in line.lower() for word in ('unavailable','unknown','rate','subtotal','%')):
            continue
        if not all(re.search(r'\b[a-z]+\s*$', line[:m.start()], re.I) for m in entries):
            continue
        values = [decimal_amount(m.group()) for m in entries]
        control_line, printed = totals[0]
        return dict(line=number, control_line=control_line, calculated=sum(values), printed=decimal_amount(printed.group()),
                    explanation=f'Line {number} gives {values[0]} + ({values[1]}) = {sum(values)} in the printed units. '
                                f'Line {control_line} gives {printed.group()} as the net.')
    return None


def reconciliation_note(lines):
    checked = signed_control(lines)
    return 'Factory arithmetic: ' + checked['explanation'] if checked else ''


_SIGNED = rf'(?:\({NUMBER}\)|[+−-]?{NUMBER})'
_CURRENCY_AMOUNT = re.compile(rf'(NGN|USD|GBP|EUR)\s+({_SIGNED})', re.I)
_ALLOCATION_CLAIM = re.compile(
    rf'(?:draft claim:\s*)?(?:the )?(?:whole|full) (NGN|USD|GBP|EUR)\s+({_SIGNED}) '
    r'(?:was|has been) allocated once\.?', re.I)
_ALLOCATION_RECORD = re.compile(
    r'(?:source record:\s*)?(?:the )?approved (?:allocation )?entries (?:are|were) (.+?) only,? '
    r'(?:all )?in the same (?:month|period)\.?', re.I)


def allocation_total(lines):
    """Check a claim about one whole amount against an exhaustive same-period list."""
    if len(lines) != 2:
        return None
    for key, statement in lines.items():
        claim = _ALLOCATION_CLAIM.fullmatch(statement.strip())
        if not claim:
            continue
        record = next(text for n, text in lines.items() if n != key)
        entries = _ALLOCATION_RECORD.fullmatch(record.strip())
        if not entries:
            return None
        # Commas inside an amount are thousands separators. Every list element
        # must be a signed amount in the claim's currency, with no qualifications.
        parts = re.split(r',\s+(?:and\s+)?|\s+and\s+', entries[1], flags=re.I)
        amounts = [_CURRENCY_AMOUNT.fullmatch(part.strip()) for part in parts]
        currency = claim[1].upper()
        if not all(amount and amount[1].upper() == currency for amount in amounts):
            return None
        with localcontext() as arithmetic:
            arithmetic.prec = max(arithmetic.prec, sum(len(amount[2]) for amount in amounts))
            calculated = sum(decimal_amount(amount[2]) for amount in amounts)
        stated = decimal_amount(claim[2])
        return dict(assessment='supported' if calculated == stated else 'conflicting',
                    summary=f'The complete approved allocations for the period total {currency} {calculated:f}. '
                            f'The draft states {currency} {stated:f}.', quotes=list(lines), gaps=[])


def bank_reconciliation(lines):
    """Settle an exact bank-to-ledger claim using matching references and signed postings."""
    if len(lines) != 3:
        return None
    claim = r'(?:the reconciliation (?:summary )?(?:claims|states|says) |draft claim:\s*)(?:the )?ledger matches the bank\.?'
    bank = rf'(?:the )?bank confirms (?:one|1) payment with reference ([\w/-]+) for ([A-Z]{{3}}) ({_SIGNED})\.?'
    ledger = (rf'(?:the )?ledger posting sequence for ([\w/-]+):\s*(one|1|two|2|three|3) posted '
              rf'(?:entry|entries) (?:for|of) ([A-Z]{{3}}) ({_SIGNED})( each)?(, no reversal)?\.?')
    def only(pattern):
        matches = [m for text in lines.values() if (m := re.fullmatch(pattern,text.strip(),re.I))]
        return matches[0] if len(matches)==1 else None
    if not only(claim):
        return None
    payment, postings = only(bank), only(ledger)
    if not payment or not postings or payment[1] != postings[1] or payment[2].upper() != postings[3].upper():
        return None
    single = postings[2].lower() in ('one','1')
    if not single and not (postings[5] and postings[6]):
        return None
    matches = single and decimal_amount(payment[3]) == decimal_amount(postings[4])
    count = 'one posting' if single else f'{postings[2]} postings'
    return dict(assessment='supported' if matches else 'conflicting', quotes=list(lines), gaps=[],
                summary=f'The bank confirms one {payment[2].upper()} {payment[3]} payment for {payment[1]}. '
                        f'For that reference the ledger records {count} of {postings[3].upper()} {postings[4]}.')
_NET_ONLY = re.compile(
    r'(?:(?:draft claim\s*:\s*|(?:the )?(?:reconciliation|summary|report|proposed import) (?:states|says|claims) (?:that )?))?'
    r'(?:the )?(?:printed )?(?:signed )?net(?: (?:control )?total)?(?: (?:is|equals|of))?\s*[:=]?\s*'
    + _SIGNED + r'(?:,? in the same (?:printed )?units)?\.?', re.I)
_SCOPE = re.compile(
    r'(?:(?:single|one|same|current|verified|complete) )+(?:export|period|month|population|period and currency|month and population)'
    r'|(?:all (?:rows|amounts|values)(?: and the printed control total)? (?:are )?in )?'
    r'(?:NGN|USD|GBP|EUR) (?:units|thousands|millions)'
    r'|current (?!.*\b(?:except|excluding|missing|pending|partial|unverified|incomplete|not)\b)'
    r'(?:[A-Za-z]+ ){1,4}(?:unit|division|department) trial balance'
    r'|(?:exactly )?two entries|no other rows|parentheses (?:mean|denote|indicate) (?:a deduction|negative(?: amounts)?)', re.I)
_ACCOUNT = r'[\w][\w -]{0,60}?\s+'
_SEPARATOR = r'(?: and |\.\s+)'
_ENTRIES = r'(?:the only (?:signed )?entries are )?'
_DETAIL_PAIR = re.compile(_ENTRIES + _ACCOUNT + _SIGNED + _SEPARATOR + _ACCOUNT + _SIGNED, re.I)
_MISSING = r'\[(?:missing|unavailable|unknown|blank|not provided)\]'
_INCOMPLETE_PAIR = re.compile(_ENTRIES + _ACCOUNT + r'(?:' + _SIGNED + _SEPARATOR + _ACCOUNT + _MISSING +
                              r'|' + _MISSING + _SEPARATOR + _ACCOUNT + _SIGNED + r')', re.I)


def arithmetic_only(lines, checked):
    """A matching sum can settle only an isolated net claim over a complete, common basis."""
    if len(lines) > 12 or not _NET_ONLY.fullmatch(lines[checked['control_line']].strip()):
        return False
    detail = lines[checked['line']].strip()
    return _common_basis(lines, checked['line'], checked['control_line'], _DETAIL_PAIR.match(detail))


def _common_basis(lines, row, claim, pair, *, incomplete=False):
    detail = lines[row].strip()
    if not pair or detail[pair.end():].strip()[:1] not in ('', '.', ';'):
        return False
    # Extra rows, qualifications, mixed scales or a further claim require interpretation.
    context = [v for k,v in lines.items() if k not in (row, claim)]
    context.append(detail[pair.end():])
    clauses = [part.strip() for line in context for part in re.split(r'[.,;]', line) if part.strip()]
    if incomplete:
        clauses = [part for part in clauses if not re.fullmatch(r'(?:the )?missing (?:value|amount) (?:has not been reconciled|is unknown)', part, re.I)]
    return (bool(clauses) and all(_SCOPE.fullmatch(part) for part in clauses)
            and len(set(re.findall(r'\b(?:units|thousands|millions)\b', ' '.join(clauses).lower()))) == 1
            and not re.search(r'\b(?:units|thousands|millions|ngn|usd|gbp|eur|kobo|cents)\b', pair[0], re.I))


def incomplete_net(lines):
    if len(lines) > 12:
        return None
    claims = [n for n, text in lines.items() if _NET_ONLY.fullmatch(text.strip())]
    if len(claims) == 1:
        claim = claims[0]
        for row, text in lines.items():
            if row != claim and _common_basis(lines, row, claim, _INCOMPLETE_PAIR.match(text.strip()), incomplete=True):
                return dict(assessment='insufficient', summary=f'Line {row} leaves a detail amount unknown. '
                            f'The net on line {claim} cannot be checked until that amount is available.',
                            quotes=list(lines), gaps=[f'Obtain the missing amount on line {row}.'])


def guard_control(answer, lines):
    checked = signed_control(lines)
    if not isinstance(answer, dict):
        return answer
    if not checked:
        finding = allocation_total(lines) or bank_reconciliation(lines) or incomplete_net(lines)
        if finding:
            if 'facts' in answer:
                finding['facts'] = []
            return dict(answer, **finding)
        return answer
    if checked['calculated'] != checked['printed']:
        assessment, summary = 'conflicting', checked['explanation'] + ' Finance needs to reconcile the difference.'
        quotes = [checked['line'], checked['control_line']]
    elif arithmetic_only(lines, checked):
        assessment, summary, quotes = 'supported', checked['explanation'], list(lines)
    else:
        return answer
    result = dict(answer, assessment=assessment, summary=summary, quotes=quotes, gaps=[])
    if 'facts' in result:
        result['facts'] = []
    return result


def independent_difference(lines):
    """A broken model citation cannot hide a discrepancy the original lines independently prove."""
    checked = signed_control(lines)
    if checked and checked['printed'] != checked['calculated'] and arithmetic_only(lines, checked):
        return dict(assessment='conflicting', quotes=list(lines), gaps=[],
                    summary='Factory calculation. ' + checked['explanation'] + ' Finance needs to reconcile the difference.')


def bind_row(row, lines, spreadsheet):
    cite = row['citation']
    explicit = re.findall(r'\bline\s*#?\s*(\d+)\b', cite, re.I)
    candidates = list(lines.items())
    if explicit or cite.strip().isdigit():
        numbers = explicit or [cite.strip()]
        if any(number not in lines for number in numbers):
            raise ValidationError('A proposed figure cites a line outside the source.')
        candidates = [(n, lines[n]) for n in numbers]
    cells = CELL.findall(cite) if spreadsheet else []
    if cells:
        candidates = [(n, text) for n, text in candidates if any(re.search(r'\b'+c+r':', text) for c in cells)]
        if '!' in cite:
            sheet = cite.partition('!')[0].strip(" '")
            candidates = [(n, text) for n, text in candidates if text.partition(' | ')[0].casefold()==sheet.casefold()]
    if not candidates:
        raise ValidationError('The proposed citation is outside the original file.')
    account = row['account'].strip().casefold()
    if not account:
        raise ValidationError('The proposed figure needs a printed account label.')
    label = re.compile(r'(?<!\w)'+re.escape(account)+r'(?!\w)',re.I)
    if not row['amount'].strip():
        if not any(label.search(text) for _, text in candidates):
            raise ValidationError('The account with a missing amount needs a source line.')
        return
    try:
        expected = decimal_amount(row['amount'])
    except InvalidOperation as exc:
        raise ValidationError('A proposed amount is not a signed decimal figure.') from exc
    if not spreadsheet and len(candidates) == 1:
        number, text = candidates[0]
        # A labelled row-scale annotation makes the preceding signed figure identifiable.
        # Keep numbered account names intact unless the whole cited line establishes this split.
        labelled = re.fullmatch(rf'(.+?)\s+(\({NUMBER}\)|[−+-]{NUMBER})\s*[-–—]\s*'
                                r'(?:row|amount|figures?) (?:is |are )?in (?:units|thousands|millions)\.?',
                                text.strip(), re.I)
        if (labelled and account == (labelled[1]+' '+labelled[2]).casefold()
                and decimal_amount(labelled[2]) == expected):
            row['account'] = labelled[1].strip()
            row['citation'] = f'Line {number}: {text}'[:500]
            return
    for number, text in candidates:
        if not label.search(text):
            continue
        if cells:
            # Only the named cells can establish a value. Other amounts on the same row cannot.
            fragments = [segment.split(':', 1)[1] for segment in text.split(' | ')
                         if ':' in segment and segment.split(':', 1)[0] in cells]
        else:
            fragments = [label.sub('',text,count=1)]
        cell_values = []
        for value in fragments:
            if spreadsheet and value.lstrip().startswith('='):
                value = value.partition('(stored value: ')[2].removesuffix(')')
            cell_values.append(value)
        if any(decimal_amount(m.group()) == expected for value in cell_values for m in MONEY.finditer(value)):
            if len(candidates) == 1 or not any(label.search(other)
                                               for key, other in candidates if key != number):
                row['citation'] = f'Line {number}: {text}'[:500]
                return
    raise ValidationError(f"The source does not confirm the account, signed amount and citation for {row['account'][:80]}.")


def comparative_columns(lines, period, spreadsheet):
    """Map data lines to the column for the requested month when the header is unambiguous."""
    names = {name.casefold(): n for n in range(1, 13) for name in (calendar.month_name[n], calendar.month_abbr[n])}

    def months(value):
        found = {names[word] for word in re.findall(r'[a-z]+', value.lower()) if word in names}
        found.update(int(m) for m in re.findall(r'\b\d{4}-(0[1-9]|1[0-2])\b', value))
        return found

    def years(value):
        return set(re.findall(r'\b(?:19|20)\d{2}\b', value))

    requested = months(period)
    requested_years = years(period)
    result, selected = {}, {}
    for number, text in lines.items():
        parts = [cell.strip() for cell in text.split('|')]
        if len(parts) < 3:
            continue
        if spreadsheet:
            sheet = parts[0]
            cells = {m[1]:m[2] for part in parts[1:] if (m := re.fullmatch(r'([A-Z]+)\d+:\s*(.*)', part))}
        else:
            sheet = ''
            cells = dict(enumerate(parts))
        headers = {key:months(value) for key,value in cells.items() if months(value)}
        if len(headers) >= 2:
            matching = [key for key, values in headers.items() if values == requested and len(requested) == 1
                        and (not years(cells[key]) or years(cells[key]) == requested_years)]
            selected[sheet] = matching[0] if len(matching) == 1 else None
        elif sheet in selected:
            result[number] = cells.get(selected[sheet], '')
    return result


def review_question(observation):
    """Give Finance a check to perform without presenting a model's suspicion as a source fact."""
    topics = (
        (r'\b(?:tax|VAT)\b', 'Check the tax treatment against the original.'),
        (r'duplicat', 'Check whether any entries refer to the same transaction.'),
        (r'classif|account code', 'Check the account classification.'),
        (r'currenc|exchange rate', 'Confirm the currency and any conversion basis.'),
        (r'period|comparative|month', 'Confirm the period and the selected column.'),
        (r'missing|omitt|unavailable|incomplete', 'Check the original for omitted figures or supporting information.'),
        (r'\bsign\b|\bsigns\b|negative|parenthes|debit|credit', 'Confirm the accounting treatment of the printed signs.'),
        (r'scale|unit|thousands|millions', 'Confirm the units printed beside the figures.'),
        (r'total|reconcil|balance', 'Check the control total against its source.'),
        (r'approval|authori|signature', 'Check the recorded approval against the original.'),
    )
    return next((question for pattern, question in topics if re.search(pattern, observation, re.I)),
                'Check the proposed figures and source wording before approval.')


def verify(draft, lines, *, spreadsheet=False, rows_bound=False, paginated=False):
    observations = list(draft['issues'])
    draft['reader_observations'] = observations
    draft['issues'] = []
    if not rows_bound:
        for row in draft['rows']:
            bind_row(row, lines, spreadsheet)
    headings = {next(v.lower() for v in m.groups() if v) for text in lines.values()
                for m in HEADING_UNIT.finditer(text) if not CONTROL.search(text)}
    if len(headings) == 1:
        file_unit = next(iter(headings))
        if draft['unit'] != file_unit:
            draft['issues'].append('Confirm the file unit against the printed heading.')
        draft['unit'] = file_unit
    seen = set()
    details = []
    columns = comparative_columns(lines, draft.get('period', ''), spreadsheet)
    for row in draft['rows']:
        ref = re.match(r'Line (\d+):',row['citation'])
        text = lines.get(ref[1], '') if ref else ''
        if CONTROL.fullmatch(row['account'].strip()) or CONTROL.match(text.lstrip()):
            continue
        if ref and (ref[1],row['account']) in seen:
            raise ValidationError('The same source figure was extracted twice. Check the detail rows.')
        if ref:
            seen.add((ref[1],row['account']))
        if ref and ref[1] in columns and row['amount']:
            figures = list(MONEY.finditer(columns[ref[1]]))
            if len(figures) == 1 and decimal_amount(figures[0].group()) != decimal_amount(row['amount']):
                raise ValidationError('A proposed figure differs from the column for the selected reporting period.')
            if len(figures) != 1:
                issue = 'Confirm the source column for the reporting period before approving comparative figures.'
                if issue not in draft['issues']:
                    draft['issues'].append(issue)
        lower = text.lower()
        explicit = set(re.findall(r'\b(?:millions|thousands)\b', lower))
        if re.search(r'(?:\b(?:in|expressed in|amounts in|figures in|stated in|scale[:\s]+)\s+units\b|\(\s*units\s*\)|(?:[₦$£€]|\b(?:ngn|usd|gbp|eur)\b)\s*units\b)', lower):
            explicit.add('units')
        if len(explicit)==1:
            row['unit'] = explicit.pop()
        elif not explicit and len(headings)==1 and row['unit']=='unknown':
            row['unit'] = 'file'
        details.append(row)
    draft['rows'] = details
    cited_lines = {number for number, account in seen}
    labels = re.compile(r'\b(?:service[s]?|income|revenue|expense[s]?|refund|fee[s]?|reserve|provision|travel|cost[s]?)\b', re.I)
    for number, text in lines.items():
        if number in cited_lines or CONTROL.search(text) or re.search(r'\b(?:total|subtotal)\b', text, re.I):
            continue
        values = re.sub(r'\b[A-Z]{1,3}\d+:', '', text.partition(' | ')[2]) if spreadsheet else text
        if labels.search(values) and (MONEY.search(values) or re.search(r'amount (?:missing|unavailable)',values,re.I)):
            draft['issues'].append(f'Line {number} may contain a detail row missing from the reading. Check the original.')
    if not details:
        raise ValidationError('Only a control total was found. The individual detail rows are required.')
    controls = []
    comparable_totals = []
    period_controls = {}
    for number, text in lines.items():
        marker = CONTROL.search(text)
        if not marker:
            continue
        tail = text[marker.end():]
        # Drop spreadsheet addresses before reading amounts from the values.
        amounts = list(MONEY.finditer(re.sub(r'\b[A-Z]{1,3}\d+:', '', tail)))
        if len(amounts) > 1:
            comparable_totals.extend(decimal_amount(m.group()) for m in amounts)
            cell = columns.get(number, '').strip()
            selected = MONEY.fullmatch(cell)
            period_controls[number] = selected.group() if selected else None
        if len(amounts) == 1:
            tail_lower = tail.lower()
            unit = next((s for s in ('millions', 'thousands') if re.search(r'\b' + s + r'\b', tail_lower)), None)
            if unit is None and re.search(r'(?:\bin\s+units\b|\(\s*units\s*\)|(?:[₦$£€]|\b(?:ngn|usd|gbp|eur)\b)\s*units\b)', tail_lower):
                unit = 'units'
            unit = unit or draft['unit']
            controls.append((number, amounts[0].group(), unit))
    if len(controls) == 1 and not comparable_totals:
        line, printed, unit = controls[0]
        draft['control_total'] = printed
        draft['control_unit'] = unit if unit in FACTORS else 'file'
        draft['control_citation'] = f'Line {line}: {lines[line]}'[:500]
    elif comparable_totals or len(controls) > 1:
        if len(period_controls) == 1 and not controls and (selected := next(iter(period_controls.values()))):
            number = next(iter(period_controls))
            draft['control_total'] = selected
            draft['control_citation'] = f'Line {number}: {lines[number]}'[:500]
        else:
            choices = comparable_totals + [decimal_amount(value) for _, value, _ in controls]
            try:
                supplied = decimal_amount(draft['control_total'])
            except InvalidOperation:
                supplied = None
            if supplied not in choices:
                raise ValidationError('The proposed control total is missing or differs from the printed alternatives.')
        draft['issues'].append('Confirm which printed control total belongs to the selected period and currency.')
    draft['source_line_count'] = len(lines)
    draft['detail_row_count'] = len(details)
    draft['reconciliation'] = 'unconfirmed'
    measured = False
    try:
        calculated = sum(decimal_amount(row['amount']) * FACTORS[draft['unit'] if row['unit'] == 'file' else row['unit']]
                         for row in draft['rows'])
        draft['calculated_total'] = format(calculated, 'f')
        unit = draft.get('control_unit', draft['unit'])
        if draft['control_total'] and unit in FACTORS:
            printed_full = decimal_amount(draft['control_total']) * FACTORS[unit]
            measured = bool(draft.get('control_citation')) and not comparable_totals
            if measured:
                draft['reconciliation'] = 'matches' if printed_full == calculated else 'difference'
            if printed_full != calculated:
                draft['issues'].append(f'The printed total ({printed_full:f}) differs from the sum of the signed rows '
                                       f'({calculated:f}). Reconcile it before approval.')
    except (InvalidOperation, KeyError):
        draft['calculated_total'] = ''
    # The original model observations stay in the reading history. A source-backed calculation
    # owns arithmetic in the staff review, including on files where the model double-counted the net.
    review_notes = []
    for note in observations:
        other_concern = re.search(r'\b(?:period|currenc\w*|exchange rate|tax|VAT|duplicate|classification|'
                                  r'unapproved|unauthori[sz]ed|missing (?:row|entr\w*))\b',note,re.I)
        if (measured and not other_concern and not note.startswith('Different ')
                and re.search(r'\b(?:net|total|sum|reconcil\w*|arithmetic|aggregation|conversion|signed amounts)\b',note,re.I)):
            continue
        if (not paginated and re.search(r'\bpages?\b',note,re.I)
                and not any(re.search(r'\bpages?\b',line,re.I) for line in lines.values())):
            continue
        review_notes.append(review_question(note))
    draft['issues'] = list(dict.fromkeys(review_notes + draft['issues']))
    return draft

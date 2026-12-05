"""Verify simple filing and handoff register extracts. Longer narratives stay with the reader."""
import re

from .amount_evidence import NUMBER, decimal_amount


_AMOUNT = rf'(?:\({NUMBER}\)|[+−-]?{NUMBER})'
_FILE = re.compile(
    r'(?P<identity>.+?)\s+(?:has|with) (?:file )?(?:hash|fingerprint|checksum)\s*[:=]?\s*(?P<hash>[\w-]+)'
    r'(?:\s+and |\.\s+(?:its |the )?)(?:signed )?net(?: amount)?(?: is)?\s*[:=]?\s*'
    r'(?P<currency>[A-Z]{3})\s+(?P<amount>' + _AMOUNT + r')\.?', re.I)
_VERSION = r'(?:version|revision)\s+([\w]+(?:[.-][\w]+)*)'
_LABEL = r'(?:(?:the )?(?:cover page|draft) (?:says|states|claims)(?: that)? |draft claim:\s*)'
_UNIT = r'([\w -]+? (?:unit|department|division))'


def _filing(text):
    row = _FILE.fullmatch(text)
    if not row:
        return None
    key = re.sub(r'^(?:import register|original submission|resubmitted|resubmission)\b[. :]*', '', row['identity'], flags=re.I)
    key = re.sub(r'\bexport\s+(?=[A-Za-z]+[-/\d])', '', key, flags=re.I)
    fields = tuple(re.findall(r'[\w]+(?:[-/][\w]+)*', key))
    if len(fields) < 3 or not any(re.search(r'\d', field) for field in fields):
        return None
    return fields, row['hash'], row['currency'].upper(), decimal_amount(row['amount'])


def _repeat(claim, records):
    if re.fullmatch(r'(?:clerk labelled (?:the |this )?(?:resubmission|submission|export) an? |'
                    r'draft claim:\s*(?:the |this )?(?:resubmission|submission|export) is an? )'
                    r'(?:exact duplicate|identical repeat)\.?', claim, re.I):
        first, second = (_filing(line) for line in records)
        if first and second and first[0] == second[0]:
            if first == second:
                return 'supported', 'Both filings have the same identity, file fingerprint, currency and net amount.'
            return 'conflicting', 'The filing identity matches, but the fingerprint, currency or net amount differs.'
    # An identical file can still represent two returns if each unit must file separately.
    units = re.fullmatch(r"draft claim:\s*" + _UNIT + r" is an? (?:exact duplicate|identical) (?:submission|filing) for " +
                         _UNIT + r"'s [\w -]+ (?:return|filing|submission)\.?", claim, re.I)
    if units and units[1].casefold() != units[2].casefold():
        left, right = (re.escape(unit) for unit in units.groups())
        entries = [part.strip() for record in records for part in re.split(r'\.\s+|(?<=\.)$', record) if part.strip()]
        rule = r'(?:the (?:filing )?register|policy) requires separate (?:returns|filings) for (?:each|every) (?:unit|department|division)\.?'
        def filed(unit, entry):
            return re.fullmatch(rf'{unit} (?:filed|submitted) [\w ,./-]+', entry, re.I)
        if (len(entries) == 3 and any(re.fullmatch(rule, entry, re.I) for entry in entries)
                and any(filed(left, entry) for entry in entries) and any(filed(right, entry) for entry in entries)
                and not any(re.search(r'\b(?:except\w*|waiv\w*|exempt\w*|instead|joint\w*|combined|unless|but|however|not)\b', entry, re.I)
                            for entry in entries)):
            return 'conflicting', 'The register requires each unit to file its own return, even when the file contents match.'


def _handoff(claim, records):
    target = re.fullmatch(_LABEL + _VERSION + r' is approved for handoff\.?', claim, re.I)
    if not target:
        return None
    scope = re.fullmatch(r'(?:the |this )?handoff (?:concerns|covers) [\w -]+? ' + _VERSION + r' only\.?', records[0], re.I)
    decision = re.fullmatch(r'(?:the )?recorded approval (?:is for|covers) ' + _VERSION +
                            r' and no other approval exists\.?', records[1], re.I)
    if scope and decision and scope[1] == target[1]:
        if decision[1] == target[1]:
            return 'supported', f'The only recorded approval covers version {target[1]} in this handoff.'
        return 'conflicting', f'The handoff concerns version {target[1]}, but the only recorded approval covers version {decision[1]}.'


def _completion(claim, records):
    """A tracker status and a prospective document do not establish confirmed completion."""
    if not re.fullmatch(r'(?:(?:the )?draft (?:calls|states|says) |draft claim:\s*)'
                        r'(?:(?:milestone )?completion (?:is )?confirmed|(?:the )?milestone is confirmed complete)\.?',
                        claim, re.I):
        return None
    tracker = re.fullmatch(r'(?:the )?(?:project |delivery )?(?:tracker|register) (?:says|records|lists) '
                           r'milestone ([\w-]+) (?:is |as )?complete\.?', records[0], re.I)
    if not tracker:
        return None
    reference = tracker[1]
    source = re.fullmatch(r'(?:source supplied|current source|current evidence|evidence) for ([\w-]+):\s*'
                          r'(?:an? )?(?:unsigned )?(?:estimate|plan|forecast) (?:of|for) (?:future|planned) work'
                          r'[,;]? (?:with )?no (?:signed )?completion (?:record|certificate)\.?', records[1], re.I)
    if source and source[1] == reference:
        return 'conflicting', (f'The tracker marks {reference} complete, but its cited evidence describes future work '
                               'and explicitly records no completion proof. The claim of confirmation is incorrect.')


def _payroll_disclosure(claim, source):
    pay = r'(?:individual|employee[- ]level|personal) (?:pay|salary|salaries|wages)'
    claim_pattern = (r'(?:draft claim:\s*|(?:the )?draft (?:says|states) (?:that )?)(?:an? )?' + pay +
                     r' can be (?:reported|disclosed|shared|determined) (?:from|using) (?:these|the) '
                     r'(?:totals|report|figures)\.?')
    record_pattern = (r'(?:source record:\s*)?(?:the )?(?:authori[sz]ed|approved) (?:payroll )?report '
                      r'(?:contains|shows|includes) (?:aggregate |aggregated )?(?:business[- ]unit|department|company) '
                      r'totals only[.;]\s*' + pay + r' (?:is|are) (?:absent|excluded|not included)\.?')
    if re.fullmatch(claim_pattern, claim, re.I) and re.fullmatch(record_pattern, source, re.I):
        return 'conflicting', ('The approved report contains group totals only and explicitly excludes individual pay. '
                               'Using those totals to report a staff member’s salary would misstate what the report covers.')


def verified_record(answer, lines, role):
    """Read the complete register extract or defer. A finding never executes a handoff."""
    checks = {'A01': _repeat, 'A02': _completion, 'A07': _handoff}
    payroll = role == 'A07' and len(lines) == 2
    if role not in checks or (len(lines) != 3 and not payroll):
        return answer
    from .claim_review import CLAIM
    claims = [key for key, line in lines.items() if CLAIM.search(line)]
    if len(claims) != 1:
        return answer
    key = claims[0]
    records = [line.strip() for number, line in lines.items() if number != key]
    claim = lines[key].strip()
    if payroll:
        proof = _payroll_disclosure(claim, records[0])
    else:
        check = checks[role]
        proof = check(claim, records) or check(claim, records[::-1])
    if proof:
        outcome, summary = proof
        result = dict(answer, assessment=outcome, summary=summary, quotes=list(lines), gaps=[])
        if 'facts' in result:
            result['facts'] = []
        return result
    return answer

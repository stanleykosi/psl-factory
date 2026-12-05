"""Locate an explicitly labelled claim in the numbered evidence."""
import re

CLAIM = re.compile(r'\b(?:draft claim|proposed (?:leadership |management )?(?:summary|import|invoice|report)|'
                   r'(?:draft|cover page|reconciliation summary|reconciliation|proposed leadership summary) '
                   r'(?:says|states|calls|claims|promises)|clerk labelled|project lead promises|printed signed net control total)\b', re.I)


def instruction(lines):
    claims = [n for n, line in lines.items() if CLAIM.search(line)]
    scope = ('The claim being tested is on line ' + ', '.join(claims) + '. ' if claims else
             'Identify the statement, promised action or printed control being tested. ')
    return (scope + 'Test the substance of that statement against independent source lines. '
            'If a clerk or cover page calls something approved, complete or repeated, decide whether that classification '
            'matches the underlying record. The act of writing the label is outside that question. '
            'An explicit recorded decision for the same item and version establishes the recorded status. '
            'A signed completion record establishes completion. A record explicitly describing the work as future '
            'conflicts with a claim that it is already confirmed complete. '
            'A printed net is a claim that it equals the signed detail rows. '
            'Use supported when the specific claim follows from the supplied records; a later approval, delivery, '
            'payment or explanation is a separate question. A feasible promised date does not claim work is finished. '
            'A stated approval need not prove delivery. A signed completion record need not prove cash receipt. '
            'For an allocation, compare the stated whole amount to the complete approved entries for the same basis. '
            'Only require cost-pool classifications when the claim depends on them. '
            'Use conflicting for a positive contradiction, including a different period or currency on the decisive record. '
            'A missing record alone means insufficient. The reason for a known error may be unknown without changing '
            'a conflicting verdict. If the claim is supported or conflicting, gaps should normally be empty.')


def quote_keys(value, lines):
    """Accept alternate citation notation only if it identifies the same original source."""
    # Labels identify the kind of record. Its full verbatim body is still an exact citation.
    bodies = {n:re.sub(r'^(?:Draft claim|Source record):\s+', '', line, flags=re.I) for n,line in lines.items()}
    if isinstance(value, dict) and all(n in lines and lines[n] == text for n, text in value.items()):
        value = list(value)
    if not isinstance(value, list):
        return value
    keys = []
    for item in value:
        if type(item) is int:
            item = str(item)
        if isinstance(item, str) and item not in lines:
            quoted = re.fullmatch(r'(?:Line\s*|L)?(\d+)\s*[:·]\s*(.+)', item, re.I)
            key_only = re.fullmatch(r'(?:line\s*|L)(\d+)',item,re.I)
            exact = [n for n, text in lines.items() if text == item or bodies[n] == item]
            if quoted and quoted[1] in lines and quoted[2] in (lines[quoted[1]], bodies[quoted[1]]):
                item = quoted[1]
            elif key_only and key_only[1] in lines:
                item = key_only[1]
            elif len(exact) == 1:
                item = exact[0]
        keys.append(item)
    return keys

"""Locate an explicitly labelled claim in the numbered evidence."""
import re

from .finance_source import reconciliation_note

CLAIM = re.compile(r'\b(?:draft claim|proposed (?:leadership |management )?(?:summary|import|invoice|report)|'
                   r'(?:draft|cover page|reconciliation summary|reconciliation|proposed leadership summary) '
                   r'(?:says|states|calls|claims|promises)|clerk labelled|project lead promises|printed signed net control total)\b', re.I)


def comparison_kind(claim):
    if re.search(r'\b(?:duplicate|identical (?:copy|repeat)|same export)\b', claim, re.I):
        return 'duplicate'
    if re.search(r'\bapprov(?:al|ed)\b', claim, re.I) and re.search(r'\b(?:version|revision|v\d+)\b', claim, re.I):
        return 'approval'
    if re.search(r'\b(?:signed net|net (?:control )?total)\b', claim, re.I):
        return 'net'


def conflict_from_source(role, lines):
    """Rescue a proven discrepancy only. An unfinished answer cannot clear a record."""
    from .finance_source import allocation_total, bank_reconciliation, independent_difference
    from .record_comparison import verified_record
    if role in ('A03','A05'):
        result = independent_difference(lines) or allocation_total(lines) or bank_reconciliation(lines) or {}
    else:
        result = verified_record({}, lines, role)
        if role == 'A01' and not result:
            result = independent_difference(lines) or {}
    return result if result.get('assessment') == 'conflicting' else None


def reply_options(name, lines, *, facts=None):
    properties = {
        'summary': {'type': 'string', 'minLength': 1, 'maxLength': 600, 'description': 'One short finding and its consequence. Avoid repeating the evidence or the verdict.'},
        'quotes': {'type': 'array', 'items': {'type': 'string', 'enum': list(lines)}, 'minItems': 1, 'maxItems': 12},
        'gaps': {'type': 'array', 'items': {'type': 'string', 'minLength': 1, 'maxLength': 240}, 'maxItems': 12},
        'assessment': {'type': 'string', 'enum': ['supported', 'conflicting', 'insufficient']},
    }
    if facts is not None:
        ids = list(facts)
        items = {'type': 'string', 'enum': ids} if ids else {'type': 'string'}
        properties['facts'] = {'type': 'array', 'items': items, 'maxItems': min(8, len(ids))}
    return {'response_schema': {'name': name, 'strict': True, 'schema': {
        'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}}}


def comparison_instruction(claim, records):
    """Point to evidence for this question without treating a source label as a decision."""
    kind = comparison_kind(claim)
    if kind == 'duplicate':
        checks = (
            (r'\b(?:hash|checksum|fingerprint)\b', 'file fingerprints'),
            (r'\b(?:export|resubmi\w+|import|register)\b', 'submissions'),
        )
        question = ('Compare the two submissions on their reference, reporting scope, file fingerprint and '
                    'any recorded amounts or revisions. Matching identity, scope and content establish a repeat. '
                    'Classification does not require a person to have approved the label. A changed file or a '
                    'requirement for separate filings contradicts an exact-repeat claim, even if the bytes match. '
                    'Use insufficient when the evidence leaves the identity unresolved. If the response form lists '
                    'filing outcomes, select the one that describes the evidence for this claim.')
    elif kind == 'approval':
        checks = ((r'\b(?:approv\w*|decision|revok\w*|withdraw\w*|supersed\w*)\b', 'decision records'),)
        question = ('Read the decision entry separately from the cover or draft. Compare the item, version, '
                    'action and latest decision, including any withdrawal. For an approval claim, a matching '
                    'recorded approval establishes the status. When the extract explicitly concerns a single '
                    'handoff, an unqualified approval of that version in its register applies to that handoff. '
                    'A decision limited to another action does not. Being approved for handoff describes permission, '
                    'not a claim that delivery happened. Naming an existing decision is permitted. '
                    'A cover alone cannot establish it. Check delivery only if the claim also says it was delivered.')
    elif kind == 'net':
        checks = ()
        question = ('For a net amount, "signed" describes the plus or minus sign. Compare the claim with the '
                    'complete detail in the same period, currency and units. A person’s signature is relevant '
                    'only to a separate, explicit claim of sign-off. Name a gap only if it can change the claim.')
    else:
        return ''
    hints = []
    for pattern, label in checks:
        keys = [key for key, value in records.items() if re.search(pattern, value, re.I)]
        if keys:
            hints.append(f'Candidate lines for {label} include {", ".join(keys[:12])}.')
    return ' '.join([question, *hints]) + ' '


def instruction(lines):
    claims = [n for n, line in lines.items() if CLAIM.search(line)]
    scope = ('The claim being tested is on line ' + ', '.join(claims) + '. ' if claims else
             'Identify the statement, promised action or printed control being tested. ')
    if len(claims) == 1:
        key = claims[0]
        scope += comparison_instruction(lines[key], {n: line for n, line in lines.items() if n != key})
    arithmetic = reconciliation_note(lines)
    if arithmetic:
        scope += arithmetic + ' This checks the arithmetic only. '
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
            'When the source expressly limits a payroll report to group totals, a claim that it reports individual pay '
            'conflicts with its stated coverage. A missing description of coverage leaves the question open. '
            'Use conflicting for a positive contradiction, including a different period or currency on the decisive record. '
            'A missing record alone means insufficient. The reason for a known error may be unknown without changing '
            'a conflicting verdict. Before reporting a gap, read the independent source again and check whether '
            'the missing item could actually reverse the answer to this claim. Omit unrelated follow-up.')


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

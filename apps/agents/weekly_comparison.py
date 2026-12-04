"""A short, fully cited answer for the weekly coordinator's bounded model call."""
from django.core.exceptions import ValidationError


INSTRUCTION = (
    'Compare each specialist interpretation with its numbered evidence. '
    'Return only {"checks":[[],[],[]]} with exactly one list per specialist, in the supplied order. '
    'An empty list means the interpretation stays within its evidence. '
    'For an unsupported claim use U followed by the exact evidence number, e.g. "U2". '
    'For a conflict between interpretations use C and the evidence number, e.g. "C4". '
    'Use only numbers in that specialist\'s evidence. List at most five material findings total. '
    'A specialist explicitly naming missing information is not claiming that information is known. '
    'Do not write prose or repeat the input.'
)


def request(reports):
    specialists, references = [], []
    number = 0
    for report_id, item in reports.items():
        evidence, lookup = {}, {}
        for line, text in item['cited_evidence'].items():
            number += 1
            key = str(number)
            evidence[key] = text
            lookup[key] = (report_id, line, text)
        specialists.append({'role':item['role'], 'assessment':item['assessment'],
                            'interpretation':item['report'], 'open_questions':item['open_questions'],
                            'evidence':evidence})
        references.append(lookup)
    return {'specialists':specialists}, references


def findings(reply, references):
    if not isinstance(reply, dict) or set(reply) != {'checks'} or not isinstance(reply['checks'], list) or len(reply['checks']) != len(references):
        raise ValidationError('The final check did not return one answer for each specialist.')
    result = []
    for index, (codes, lookup) in enumerate(zip(reply['checks'], references), 1):
        if not isinstance(codes, list) or len(result) + len(codes) > 5:
            raise ValidationError('The final check returned an invalid findings list.')
        seen = set()
        for code in codes:
            if not isinstance(code, str) or code[:1] not in ('U', 'C') or code[1:] not in lookup or code in seen:
                raise ValidationError('The final check cited an unknown or repeated reference.')
            seen.add(code)
            report_id, line, excerpt = lookup[code[1:]]
            problem = 'an unsupported claim' if code[0] == 'U' else 'a conflicting interpretation'
            result.append({'report':report_id, 'line':line, 'kind':'unsupported' if code[0] == 'U' else 'conflict',
                           'issue':f'Specialist {index}: check {problem} against this evidence: {excerpt[:180]}'})
    return {'findings':result}

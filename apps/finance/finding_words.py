"""The accounting note's certification findings (apps.finance.analysis.certification_findings) in plain business words, each with where it is fixed.

The check itself is unchanged: this only says what it found, never a rule key or a run number (22 Dec 2026, refusals link to the fix).
"""
import re

SETUP = '/setup/rules/finance'
MAPS = SETUP + '#management-accounts'
HUB = '/finance/reports'
SETUP_WORDS = 'Setup › Finance rules'
HUB_WORDS = 'Monthly Finance reports'

# the rule review each component needs, in words (apps.finance.analysis.PURPOSE)
RULES = {
    'D06.account_bu_maps': 'account maps',
    'D10.report_category_effective_dates': 'report category dates',
    'D06.rule_oracle_refs': 'report formulas',
    'D07.allocation_pool_rules': 'business unit splits',
    'D07.rounding_residual_rule_id': 'rounding rule for the splits',
}
FIXED = {
    'Current Finance source acceptance is missing': (
        'Finance has not confirmed the account mapping yet.', HUB, HUB_WORDS + ' › Confirm the account mapping'),
    'Source inventory completeness is not explicitly complete': (
        'The books Chidi read are not marked complete, so some accounts may be missing.', HUB, HUB_WORDS + ' › read the books again'),
    'Configure explicit report source-total requirement and tolerance (source conventions v2)': (
        'PSL hasn’t set the source-total check yet (whether a source total is required and how big a difference is allowed).',
        MAPS, SETUP_WORDS + ' › Management accounts'),
    'Required source control total is unknown': (
        'The source total is required but the books don’t give one, so it is not counted as zero.', MAPS, SETUP_WORDS + ' › Management accounts'),
    'Source control-total difference exceeds configured tolerance': (
        'The total of the books differs from the source total by more than Finance allows.', HUB, HUB_WORDS),
    'Configure the BU/company comparison tolerance': (
        'PSL hasn’t set how big a difference is allowed between the business unit totals and the company total.', MAPS, SETUP_WORDS + ' › Management accounts'),
}
STAGES = {'mapping': 'account mapping', 'allocation': 'business unit split', 'formula': 'report'}


def explain(finding):
    """(a plain sentence, the link that fixes it, the words for that link) for one finding."""
    if finding in FIXED:
        return FIXED[finding]
    review = re.fullmatch(r'Current Finance rule review missing: (.+)', finding)
    if review:
        what = RULES.get(review.group(1), 'rules')
        return (f'The review of the {what} isn’t recorded for this month.', MAPS if review.group(1).startswith('D06') else SETUP, SETUP_WORDS)
    stage = re.fullmatch(r'(\w+) #\d+ contains unknowns, unallocated values or source exceptions', finding)
    if stage:
        return (f'The {STAGES.get(stage.group(1), "accounting note")} still has accounts that are not placed or amounts that are not known. '
                'They are not counted as zero.', HUB, HUB_WORDS)
    compare = re.fullmatch(r'BU/company comparison fails for .+', finding)
    if compare:
        return ('The business units don’t add up to the company total for a report line.', HUB, HUB_WORDS)
    return ('The accounting note this rests on has a Finance check that is not met.', HUB, HUB_WORDS)


def plain(findings):
    """Each finding once, as {'text', 'url', 'where'}."""
    seen, out = set(), []
    for finding in findings:
        text, url, where = explain(finding)
        if text not in seen:
            seen.add(text)
            out.append({'text': text, 'url': url, 'where': where})
    return out

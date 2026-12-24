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


# What one account of the drafted mapping is held for, in words, and where it is fixed (the account maps editor for placing an account,
# the monthly page for the books' own amounts). The mapping's own row findings are the keys; the check is unchanged.
ACCOUNT_FIXED = (
    ('Unmapped account', 'Not placed on a report line yet.', MAPS, SETUP_WORDS + ' › Management accounts'),
    ('Multiply mapped account', 'Placed on more than one report line.', MAPS, SETUP_WORDS + ' › Management accounts'),
    ('Unknown or invalid exact source amount', 'The amount is not known. It is not counted as zero.', HUB, HUB_WORDS),
    ('Currency/period does not match', 'The books give this in another currency or month than the account maps expect.', MAPS, SETUP_WORDS + ' › Management accounts'),
    ('Duplicate source account', 'The account appears more than once in the books.', HUB, HUB_WORDS),
    ('Mapped source account is absent', 'Placed on a report line, but not in this month’s books. It is not counted as zero.', HUB, HUB_WORDS),
)
ACCOUNT_LIMIT = 30


def accounts(rows, names=None, *, counting=()):
    """The accounts of a drafted mapping that are not placed or whose amount is not known: ({'account', 'why', 'url', 'where'} up to the limit, how many)."""
    names, held = names or {}, []
    for row in rows:
        findings = row.get('findings') or []
        if row.get('origin') == 'import' and row['account'] in counting and row.get('amount') is None:
            findings = [f for f in findings if f != 'Unknown or invalid exact source amount; not zero']
        if not findings:
            continue
        said = [(why, url, where) for code in findings for start, why, url, where in ACCOUNT_FIXED if code.startswith(start)]
        if not said:
            said = [('Held by a Finance check.', HUB, HUB_WORDS)]
        held.append({'account': names.get(row['account']) or row['account'], 'why': ' '.join(dict.fromkeys(w for w, _, _ in said)),
                     'url': said[0][1], 'where': said[0][2]})
    return held[:ACCOUNT_LIMIT], len(held)


# The two holds the "Confirm the account maps" button on the schedules page clears (it records the mapping's source review and the maps' review).
CONFIRMED_HERE = {explain('Current Finance rule review missing: D06.account_bu_maps')[0], FIXED['Current Finance source acceptance is missing'][0]}

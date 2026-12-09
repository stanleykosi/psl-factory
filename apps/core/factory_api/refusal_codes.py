"""Stable codes for refused Start work requests, matched on the native refusal sentence.

The native services keep their plain sentences. This table gives each known refusal a code the
frontend can map to a link. Anything not listed keeps the generic code from `validation_problem`.
"""

REFERENCE_HINT = 'Use letters, numbers, dot, dash, colon or underscore, no spaces. Start with a letter or number.'

# (needle in the lower-cased native sentence, HTTP status, stable code)
RULES = (
    ('log this case rfp intake first', 422, 'rfp_intake_missing'),
    ('capture initial engagement before', 422, 'engagement_missing'),
    ('plan isn’t agreed yet', 422, 'plan_not_agreed'),
    ('current planning packet required', 422, 'planning_packet_stale'),
    ('same-case engagement/assignment/registration', 422, 'engagement_source_missing'),
    ('meeting reference already exists', 422, 'meeting_exists'),
    ('select the exact current version of this meeting', 409, 'meeting_version_stale'),
    ('selected meeting version does not match', 422, 'meeting_reference_mismatch'),
    ('select an existing meeting version from this project', 422, 'meeting_version_unknown'),
    ('current commercial intake required', 422, 'commercial_intake_stale'),
    ('exact private commercial intake', 422, 'commercial_intake_invalid'),
    ('native commercial intake provenance', 422, 'commercial_intake_invalid'),
    ('use letters, numbers, dot, dash', 422, 'reference_invalid'),
    ('reference required', 422, 'reference_invalid'),
    ('staff work uses only exact payroll', 422, 'bu_inputs_invalid'),
    ('event work uses only exact supplied-event', 422, 'bu_inputs_invalid'),
    ('review changed sources in the existing', 422, 'existing_work_changed'),
    ('review changed selections in the existing', 422, 'existing_work_changed'),
    ('leadership reports automatically use all psl projects', 422, 'leadership_selection_not_allowed'),
    ('the supplied schedule evidence is not valid', 422, 'schedule_evidence_invalid'),
    ('private storage is unavailable', 422, 'storage_unavailable'),
)

# Codes the start wrapper adds once it can see the existing work.
WORK_CODES = ('existing_work', 'other_initiator')
# D-217: a line outside the person's base roles (403, before any project or source is read).
LINE_CODES = ('line_not_in_role',)
START_REFUSAL_CODES = tuple(dict.fromkeys([*WORK_CODES, *(code for _, _, code in RULES), 'stale_version', *LINE_CODES]))


def classify(message):
    """Return (status, code) for a known native refusal sentence, else None."""
    text = message.lower()
    for needle, status, code in RULES:
        if needle in text:
            return status, code
    return None

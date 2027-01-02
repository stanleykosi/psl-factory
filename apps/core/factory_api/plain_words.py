"""Finance's internal sentences in plain words, only where they leave the server for a screen.

The stored text is never changed: it is part of the saved hashes, and code reads some of it (work.state looks for "uncertain").
"""
import re

SOURCE_MISSING = 'The records this started from are missing or too old, so they have to be read again.'
UNKNOWN = 'Something here has to be checked before this can move on.'
UNKNOWN_STATUS = 'Needs checking'

# Whole sentences: the line's status words, next step and hold.
SAID = {
    # status words
    'Awaiting native forecast review': 'Waiting for the forecast review',
    'Recorded forecast evidence changed': 'The records behind this changed',
    'Awaiting native Finance review': 'Waiting for Finance review',
    'Awaiting independent Finance review': 'Waiting for Finance review',
    'Awaiting current supplied incumbent observation': 'Waiting for someone to check the books',
    'Chidi has stopped before reading this. Under More actions, choose Continue background work.':
        'Chidi has stopped before reading this. Under More actions, choose Continue background work.',
    'Supplied incumbent verification needs revalidation': 'The check needs doing again',
    'Reviewed income detail or schedule inventory needs revalidation': 'The schedules need reviewing again',
    'Reviewed asset schedule needs revalidation': 'The asset schedule needs reviewing again',
    # a line with no words of its own shows the stored status
    'owner_needed': 'Owner needed',
    'configuration_needed': 'Setup needed',
    'followup_needed': 'Follow-up needed',
    'preparer_needed': 'Preparer needed',
    'waiting_effect': 'Checking what was sent',
    # holds any Finance line can show
    'No eligible owner is configured for the dependent action.': 'Nobody is named to do the next step yet.',
    'A valid execution profile is needed before agent work can begin.': 'The settings Chidi works under are needed before it can start.',
    'This work has used its configured execution allowance.': 'Chidi has used all that is allowed for this work.',
    'Source information or authority changed. Recheck it before continuing.': 'The records or permissions changed. Check them again before continuing.',
    # cash forecast
    'Deliver or reconcile the original reviewed cash report': 'Send the approved cash report, or check what happened to it.',
    'Resolve the original controlled delivery before changing sources': 'Settle the earlier delivery before changing the records.',
    'Investigate selected assumptions, openings, coverage and calculation pins': 'Chidi checks the inputs and opening cash before working out the forecast.',
    'Calculate the exact scenario using native Finance rules': 'Chidi works out the forecast.',
    'Native calculation changed; explicitly correct the same source selection or select a revised scenario before recalculation':
        'The figures changed. Check the inputs, then work the forecast out again.',
    'Verify reviewed forecast and every aggregate recipient receipt': 'Check that every recipient has the forecast.',
    'Prepare the owner-permitted group rows': 'Chidi prepares the group version.',
    'Prepare the reviewed aggregate forecast': 'Chidi prepares the forecast to be sent.',
    'Reserve current reviewed aggregate report delivery': 'The approved forecast is ready to be sent.',
    'Forecast sources, actuals, matches, date or policy changed; calculate and review current evidence':
        'The figures or rules behind this forecast changed. Work it out again, then review it.',
    'Configured policy holds this incomplete forecast': 'PSL’s rules hold this forecast until what is missing is in.',
    # fixed assets
    'Investigate exact register, human reviews and missing rules': 'Chidi checks the asset register, its reviews and the rules.',
    'Current configured intake evidence required': SOURCE_MISSING,
    'Calculate with native configured PPE rules': 'Chidi works out the asset schedule.',
    'Verify reviewed schedule and read-only accounting note linkage': 'Check the approved asset schedule.',
    'Await exact human source review': 'Waiting for the asset register review.',
    'Await exact human basis review': 'Waiting for the reporting dates review.',
    'Await exact human output review': 'Waiting for the asset schedule review.',
    # schedules
    'Investigate selected evidence, native checks and human review needs': 'Chidi checks the records and what needs a review.',
    'Prepare exact supplied detail with native schedule rules': 'Chidi prepares the schedules.',
    'Verify exact reviewed native output and downstream links': 'Check the approved schedules.',
    'Await native Finance review': 'Waiting for Finance review.',
    'Investigating the selected income and schedule evidence.': 'Chidi is checking the income and schedule records.',
    'Finance must decide manual detail treatment and resolve duplicate evidence.':
        'Finance has to decide how the typed-in detail is treated and sort out the records that appear twice.',
    'Finance must review whether to restore the approval of this exact version.': 'Finance must decide whether to restore the approval of this version.',
    # ledger check
    'Investigate exact supplied identity, uncertainty and human review needs': 'Chidi checks what was supplied and what needs a review.',
    'Current configured supplied evidence required': 'Chidi needs a current, checked source for this month before the line can move on.',
    'Capture supplied incumbent reference without posting': 'Chidi records the supplied reference. Nothing is posted.',
    'Reconcile the original MCP observation; no new external read': 'Check what the earlier read of the books returned.',
    'Reserve the configured scoped MCP read; no posting or Finance verification': 'Chidi reads the books. Nothing is posted.',
    'Verify current supplied observation and independent Finance decision': 'Check what was seen in the books and Finance’s decision.',
    # management accounts
    'Continue eligible accounting work': 'Continue the accounts.',
    'Inspect current native sources and the permitted next action': 'Check the records and what can be done next.',
    'Review the exact source, rule or accounting output': 'Review the accounts, the records and the rules they use.',
    'Wait for a currently authorised Finance reviewer': 'Waiting for a Finance reviewer.',
    'Review execution authority before continuing': 'Check who is to do this work before continuing.',
    'Inspect the reviewed report and native recipient receipts': 'Open the approved report and see who has it.',
    'Review changed source or authority; earlier publication remains in the history':
        'Something behind this report changed. Review it. The earlier one stays in the history.',
    'Reconcile the original report operation before any new preparation': 'Check what happened to the earlier report before preparing another.',
    'The native report worker owns the current attempt': 'The report is being worked on now.',
    'Original report work needs controlled native recovery': 'The earlier report step stopped and needs someone to restart it.',
    'Continue the original native report operation': 'Finish the report already started.',
    'Investigate current accounting evidence and calculation lineage': 'Chidi checks the accounting records.',
    'Current source evidence is incomplete or stale': 'Some records are missing or too old.',
    'Observe native Finance decisions and retire superseded waits': 'Chidi records Finance’s decisions.',
    'Assemble the required exact Finance decision packets': 'Chidi prepares what Finance has to decide.',
    'Observe current source-owned Finance decisions': 'Chidi records Finance’s decisions.',
    'Prepare the native account alignment and control-total preview': 'Chidi places the accounts and checks the totals.',
    'Prepare the configured native BU allocation': 'Chidi splits the figures by business unit.',
    'Prepare the configured native formula output': 'Chidi works out the report figures.',
    'Bind the exact reviewed statement input inventory': 'Chidi gathers the approved figures for the statement.',
    'Resolve the native accounting findings and recheck the source-owned inputs': 'Fix what the accounting checks found, then check again.',
    'Prepare the source-owned aggregate Finance report': 'Chidi prepares the Finance report.',
    'Publish the reviewed report through native recipient controls': 'Publish the approved report to its recipients.',
    'Verify the exact current report and every intended recipient receipt': 'Check that every recipient has the report.',
    'Required Finance decisions are waiting on current eligible reviewers': 'Waiting for the Finance reviewers to decide.',
    'Link the exact statement contract before assembling or drafting the report.': 'Choose the statement this report uses first.',
    'Review current source and execution rules before further work': 'Check the records and the rules before doing more.',
    'Review the recorded exception and current settings before continuing.': 'Check what was recorded and the current settings.',
    # business unit and payroll reports
    'Verify exact aggregate and recipient receipts': 'Check that every recipient has the report.',
    'Verify aggregate and recipient-owned receipts': 'Check that every recipient has the report.',
    'Verify exact aggregate and recipient-owned receipts': 'Check that every recipient has the report.',
    'Investigate exact BU sources, rules and required human decisions': 'Chidi checks the records, rules and decisions needed.',
    'Investigate exact payroll metadata and required human decisions': 'Chidi checks the payroll details and decisions needed.',
    'Required current BU evidence missing or stale': 'Some records are missing or too old.',
    'Required current payroll evidence is missing or stale': 'Some payroll records are missing or too old.',
    'Prepare native calculation using exact selected approved rules': 'Chidi works out the figures with the approved rules.',
    'Prepare exact native BU result': 'The business unit figures still have to be worked out.',
    'Await actual Finance aggregate publication decision': 'Waiting for Finance to publish the report.',
    'Await actual Finance publication decision': 'Waiting for Finance to publish the report.',
    'Select the exact minimal HR snapshot and record your native HR receipt': 'Choose the staff list and confirm you received it.',
    'Confirm receipt of the exact HR snapshot before recalculating': 'Confirm you received the staff list before working it out again.',
    'The assigned matcher must confirm receipt of the exact staff snapshot.': 'The person matching staff must confirm they received the staff list.',
    'Source or authority changed. Select an exact source-owned replacement.': 'The records or permissions changed. Choose the replacement.',
    'Source changed or expired. Select an exact source-owned replacement.': 'The records changed or are too old. Choose the replacement.',
    # invoices
    'Review the blocker and current evidence': 'Check why this stopped.',
    'Review this exact invoice publication packet': 'Review this invoice before it goes out.',
    'Execution configuration or its bound version is unavailable. Independent source records remain accessible.':
        'The settings Chidi works under are not available. The records can still be opened.',
    'Reconcile the original operation before any resend.': 'Check what happened before sending again.',
    'Reconcile the original operation before considering another action': 'Check what happened before doing anything else.',
    'Review the issued invoice through its authorised Finance correction workflow': 'Correct the issued invoice through Finance’s correction steps.',
    'The earlier exact approval is current. The newer review no longer applies and will remain in the history.':
        'The earlier approval still stands. The newer review no longer applies and stays in the history.',
    'Observe the original invoice receipt before any new work': 'Check the earlier invoice receipt before any new work.',
    'Native invoice worker owns the current attempt': 'The invoice is being worked on now.',
    'Native invoice work needs controlled operator recovery': 'The invoice step stopped and needs someone to restart it.',
    'Prepare exact review packet': 'Chidi prepares the invoice for review.',
    'Reconcile changed completion evidence with PMO': 'The completion record changed. Check it with PMO.',
    'Prepare a genuinely revised draft from changed source rules': 'The rules changed. Chidi prepares a new draft.',
    'Issued invoice requires its native correction workflow; do not regenerate the obligation':
        'This invoice is already issued. Correct it through Finance’s correction steps; do not make another.',
}
# Sentences with internal detail after the start: only the plain start is said.
STARTS = (
    ('Required forecast evidence missing or stale: ', 'Some records the forecast needs are missing or too old, so they have to be read again.'),
    ('Await exact group owner disclosure or human artifact/recipient review', 'Waiting for the group version to be chosen and reviewed.'),
    ('Configure required native accounting rules: ', 'PSL has accounting rules still to set in Setup, under Finance rules.'),
    ('Prepare native ', 'Chidi prepares the next payroll figures.'),
    ('Stale evidence: ', 'Some records are too old.'),
    ('Invoice identity requires exact evidence/configuration: ', 'The invoice’s own details have to be checked before it can be issued.'),
)
FORECAST_REVIEW = 'Await native readiness and exact human forecast review:'
# Words that mark a sentence as written for developers: never shown, even when no plain sentence is listed for it.
INTERNAL = re.compile(
    r'(?i:\b(native|exact|configured|digest|evidence|binding|readiness|revalidation|incumbent|traceback)\b|matching query does not exist)'
    r'|\b[A-Z]{2,}_[A-Z_]+\b|\bD\d\d\.|\b[a-z]+_[a-z_]+\b|^[\[{]')
INTERNAL_CODE = re.compile(r'^[A-Z][A-Z_]{3,}:\s*')


def _said(text, unknown):
    words = INTERNAL_CODE.sub('', text)
    if words.startswith(FORECAST_REVIEW):
        rest = words[len(FORECAST_REVIEW):].strip()
        return 'Waiting for the forecast review.' + (' ' + _said(rest, unknown) if rest else '')
    if words in SAID:
        return SAID[words]
    for start, said in STARTS:
        if words.startswith(start):
            return said
    return unknown if INTERNAL.search(words) else words


def finance(definition):
    return definition.startswith('finance-') or definition == 'pmo-finance/v1'


def plain(definition, text, unknown=UNKNOWN):
    """One Finance line's sentence as people read it; any other line's text is returned as it is."""
    if not text or not finance(definition):
        return text
    return _said(text, unknown)

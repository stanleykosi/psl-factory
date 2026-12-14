"""The station facts the work row carries for the Payroll costs and Business-unit report lines (FL6, FL7; 14 Dec 2026).

The row's `payroll_stage` / `bu_stage` is where the work stands as the factory's own worker reads it, so a reader who may not open
payroll rows (and so cannot rebuild the native state) still sees the right stations and the right "waiting for" words. Only the stage
name leaves here: no finding, no count, no value. `finance_saved` says which station saves exist; `finance_acts` is the set of stations
on which this reader's own turn is. A reader's turn comes from the permissions the native services already check (payroll.review,
bu.review, the work's execute and publish rights); this file decides nothing a native service does not.
"""
from django.core.exceptions import PermissionDenied, ValidationError

from apps.identity.services import can

from . import finance_station_records as records

PAYROLL_SAVED = ('combine', 'match', 'bu_costs', 'other_costs')
BU_SAVED = ('ytd', 'chart', 'report_review', 'scope')
PAYROLL_STAGES = ('input_review', 'combine', 'combine_review', 'match', 'match_review', 'aggregate', 'aggregate_review', 'publish',
                  'receipt', 'complete')


def finance_lead(actor, case):
    return can(actor, case, 'finance.review')


def saved_flags(work, keys):
    """For each key, whether the station holds a current save. A hand-on counts only while it stands (a return clears it); a report
    review only when approved; a scope change is 'decided' once its decision is saved, 'asked' before."""
    flags = {}
    for key in keys:
        values = records.values_of(records.saved(work, key))
        if key == 'scope':
            flags[key] = None if not values else 'asked'
        elif key in ('combine', 'match'):
            flags[key] = values.get('handed_on') is True
        elif key == 'report_review':
            flags[key] = values.get('verdict') == 'approve'
        else:
            flags[key] = bool(values)
    return flags


def payroll_stage(work):
    """The native stage as the factory's own worker reads it (never the reader's private read)."""
    from . import factory_payroll
    try:
        return factory_payroll.report(work)['stage']
    except (PermissionDenied, ValidationError):
        return None


def payroll_acts(actor, work, row, stage, saved):
    panel = row.get('payroll') or {}
    if panel.get('restricted') or panel.get('recipient_only') or stage not in PAYROLL_STAGES:
        return set()
    at = PAYROLL_STAGES.index(stage)
    prepares, reviews, publishes = bool(panel.get('can_advance')), bool(panel.get('can_review')), bool(panel.get('can_publish'))
    if at <= 2:
        # Chidi reads and combines; the preparer hands the files on, then the reviewer decides the files and the combined sheet
        if not saved.get('combine'):
            return {'combine'} if prepares else set()
        return {'combine'} if reviews and stage in ('input_review', 'combine_review') else set()
    if at <= 4:
        if saved.get('match'):
            return {'match_review'} if reviews and stage == 'match_review' else set()
        return {'match'} if prepares else set()
    if at == 6:
        return {'totals_review'} if reviews else set()
    if at == 7:
        return {'publish'} if publishes else set()
    if at >= 8 and (finance_lead(actor, work.case) or reviews):
        for key in ('bu_costs', 'other_costs'):
            if not saved.get(key):
                return {key}
    return set()


def add_payroll(actor, work, row):
    panel = row.get('payroll') or {}
    if panel.get('restricted') or panel.get('recipient_only'):
        return
    stage = panel.get('stage')
    if stage in (None, 'source'):
        stage = payroll_stage(work)
    saved = saved_flags(work, PAYROLL_SAVED)
    row.update(payroll_stage=stage, finance_saved=saved, finance_acts=payroll_acts(actor, work, row, stage, saved))


def bu_acts(actor, work, row, stage, saved):
    panel = row.get('bu') or {}
    if panel.get('restricted') or panel.get('recipient_only') or stage not in ('source_review', 'calculate', 'result_review',
            'historical_review', 'disclosure_held', 'publish', 'receipt', 'complete'):
        return set()
    reviews, prepares, publishes = bool(panel.get('can_review')), bool(row.get('can_advance')), bool(panel.get('can_publish'))
    lead = finance_lead(actor, work.case)
    if stage == 'source_review':
        return {'revenue'} if reviews or lead else set()
    if stage == 'calculate':
        return {'costs'} if prepares else set()
    if stage in ('result_review', 'historical_review'):
        return {'totals'} if reviews else set()
    # the saved stations come before publication: year to date, chart and commentary, then the report's review
    for key, who in (('ytd', lead), ('chart', lead)):
        if not saved.get(key):
            return {key} if who else set()
    if not saved.get('report_review'):
        return {'review'} if reviews else set()
    if stage in ('disclosure_held', 'publish'):
        return {'publish'} if publishes else set()
    return set()


def add_bu(actor, work, row):
    panel = row.get('bu') or {}
    if panel.get('restricted') or panel.get('recipient_only'):
        return
    stage = panel.get('stage') or (row.get('bu_observation') or {}).get('stage')
    saved = saved_flags(work, BU_SAVED)
    row.update(bu_stage=stage, finance_saved=saved, finance_acts=bu_acts(actor, work, row, stage, saved))

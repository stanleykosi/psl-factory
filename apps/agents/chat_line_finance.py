"""Read and review the scoped, native Finance packets on active work."""
from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.core.factory_api import assets, business_units, forecasting, ledger, reviews, schedule_work
from apps.documents.contracts import digest
from apps.identity.services import require

from .chat_line_actions import ASSETS, FORECAST, LEDGER, PRIVATE, SCHEDULES, VERDICTS, recorded
from .chat_line_reviews import DECISIONS, decision, show, versions
from .chat_line_tools import Unavailable, display, invoke


READ = {ASSETS: assets.detail, SCHEDULES: schedule_work.detail, PRIVATE: business_units.detail,
        LEDGER: ledger.detail, FORECAST: forecasting.detail}
HOLDS = {
    'independent_reviewer_required': 'The person who supplied or observed this ledger entry cannot independently review it.',
    'review_rule_missing': 'The schedule needs a current review policy.',
    'reviewer_missing': 'There is no current reviewer for this schedule.',
}


def value(number):
    return 'Unknown' if number is None else str(number)


def proof(f, choices, *, kind=None):
    return f.choose('evidence_id', 'Evidence', [
        (p['id'], f"{p['kind'].replace('_', ' ').capitalize()} · v{p['version']} · #{p['id']}", p['kind'])
        for p in choices if not kind or p['kind'] == kind], auto=False,
        prompt='Which record supports this action? Give its name or choose a number.',
        empty='There’s no eligible evidence for that action. Add a supporting record to the project first.')


def ledger_step(f, action, panel):
    body = versions(panel)
    if action == 'observe':
        if not panel['can_observe'] or not panel['lineage_id']:
            raise Unavailable(panel['finding'] or 'This ledger entry is not open for observation.')
        body.update(action='observe', lineage_id=panel['lineage_id'],
                    evidence_id=proof(f, panel['verification_evidence']),
                    outcome=f.choose('outcome', 'Observation', [
                        ('found', 'Found'), ('not_found', 'Not found'), ('unknown', 'Unknown'),
                        ('multiple', 'Multiple matches')], prompt='What did the supplied verification show?'))
        phrase = 'Confirm observation'
        effect = 'I’ll link your observation to the supplied verification. This step never posts to QuickBooks.'
        success = 'I recorded your ledger observation. An independent reviewer needs to check it.'
    else:
        restart = action == 'restart_ledger'
        body.update(action='restart' if restart else 'recheck',
                    reason=f.field('reason', 'Reason', 'What has changed since the previous check?'))
        phrase = 'Confirm restart' if restart else 'Confirm recheck'
        effect = 'I’ll ask the ledger service to check this exact source again. This does not post any transaction.'
        success = 'I submitted the source for a fresh ledger check.'
    f.confirm(phrase, [digest(panel), body], effect)
    invoke(f.actor, ledger.command, f.state['work_id'], body=body)
    return recorded(f, success)


def describe(f, line, panel):
    """Show only figures returned by the actor's corresponding native work panel."""
    facts = f.facts
    facts.append(('Stage', panel['stage'].replace('_', ' ').capitalize()))
    if panel['finding']:
        facts.append(('Finding', display(panel['finding'])))
    if panel.get('review_hold_code') in HOLDS:
        facts.append(('Hold', HOLDS[panel['review_hold_code']]))
    if line == LEDGER:
        source, observation = panel['source'], panel['observation']
        facts.extend([('Source', f"{source['entity']} · {source['source_reference']}"),
                      ('Transaction date', source['transaction_date']),
                      ('QuickBooks reference', value(source['target_reference']))])
        if observation:
            facts.append(('Supplied observation', f"{observation['state'].replace('_', ' ')} · {observation['observed_at']}"))
        facts.append(('Scope', 'Supplied evidence only. This check does not post or independently authenticate QuickBooks data.'))
        return panel['review_options']
    if line == ASSETS:
        facts.append(('Register', f"#{panel['register_id']}"))
        if panel['register']:
            facts.append(('Selected assets', str(len(panel['register']['assets']))))
        if panel['schedule']:
            row = panel['schedule']
            scope = row['scope']
            facts.append(('Period', f"{scope['period_start']} to {scope['period_end']} · {scope['currency']} · {scope['unit']}"))
            for label, key in [('Cost', 'cost'), ('Accumulated depreciation', 'accumulated'),
                               ('Book value', 'book_value'), ('Depreciation charge', 'charge')]:
                facts.append((label, value(row['totals'][key])))
            facts.append(('Scope', 'Selected assets only. No ledger posting.'))
        return [v for option in panel['review_options'] for v in option['verdicts']]
    if line == SCHEDULES:
        result = panel['result']
        facts.append(('Schedule', panel['kind'].capitalize()))
        if result and panel['kind'] == 'income':
            facts.extend([('Unit', value(result['target_unit'])), ('Parent amount', value(result['parent_amount'])),
                          ('Adjusted total', value(result['adjusted_total']))])
        elif result:
            facts.append(('Coverage', value(result['coverage']).replace('_', ' ')))
            if result['missing_required']:
                facts.append(('Missing', ', '.join(result['missing_required'])))
        if panel['duplicates']:
            facts.append(('Duplicates to check', ', '.join(panel['duplicates'])))
        return panel['review_verdicts']
    if line == FORECAST:
        result = panel['result']
        facts.append(('Audience', panel['audience'].capitalize()))
        if result:
            facts.append(('As of', f"{result['as_of']} · {result['entity']} · {result['currency']}"))
            for period in result['periods'][:12]:
                facts.append((period['month'], f"Opening {value(period['opening'])}, in {value(period['inflow'])}, "
                              f"out {value(period['outflow'])}, closing {value(period['closing'])}"))
            if len(result['periods']) > 12:
                facts.append(('Coverage', f"Showing 12 of {len(result['periods'])} periods. Check the full forecast before deciding."))
            for finding in result['findings'][:6]:
                facts.append(('Finding', display(finding)))
        if not panel['run_id'] or panel['stage'] not in ('review', 'rework'):
            return []
        return [v for v in VERDICTS if panel['decisions'].get(v)]
    if line == PRIVATE:
        if panel['recipient_only']:
            raise PermissionDenied
        if panel['totals'] is not None:
            facts.append(('Selected population', f"{panel['period']} · {panel['currency']}"))
            totals = list(panel['totals'].items())
            facts.extend((name, value(total)) for name, total in totals[:25])
            if len(totals) > 25:
                facts.append(('Coverage', f'Showing 25 of {len(totals)} units. Check the full aggregate before deciding.'))
        for row in panel['review_subjects']:
            facts.append(('Subject', f"{row['kind'].replace('_', ' ')} · v{row['version']} · #{row['id']}"))
        return ('approve', 'return', 'revoke') if panel['review_subjects'] else []


def _exportable(panel):
    if not panel['can_export'] or not panel['income']:
        return {}
    exported = {row['kind'] for row in panel['exports']}
    choices = {}
    for kind in ('additive', 'reclassification'):
        rows = [row for row in panel['income']['rows'] if row['relationship'] == kind]
        if kind not in exported and rows and all(row['adjustment_lines'] for row in rows):
            choices[kind] = [entry for row in rows for entry in row['adjustment_lines']]
    return choices


def _income_export(f, panel):
    if not panel['can_export']:
        raise Unavailable('An approved income schedule and adjustment access are required. Check the current schedule.')
    choices = _exportable(panel)
    if not choices:
        if panel['exports']:
            return _export_receipt(f, panel['exports'], 'The export is already recorded.')
        raise Unavailable('No additive or reclassification rows have complete adjustment lines. '
                          'A breakdown of income alone does not create a new adjustment.')
    kind = f.choose('export_kind', 'Reporting adjustment', [
        (name, f'{name.capitalize()} · {len(lines)} account lines') for name, lines in choices.items()])
    lines = choices[kind]
    if len(lines) > 100:
        raise Unavailable('The selected adjustment exceeds 100 lines. Check the source schedule before exporting.')
    f.facts.append(('Reviewed schedule', f"#{panel['schedule_id']} · review #{panel['review_id']}"))
    f.facts.extend((entry['account'], entry['amount']) for entry in lines)
    body = dict(**versions(panel), action='export_adjustment', schedule_id=panel['schedule_id'], kind=kind,
                evidence_id=proof(f, panel['evidence'], kind='finance_adjustment'))
    f.confirm('Confirm income export', [digest(panel), body],
              'I’ll create a reporting adjustment from this reviewed schedule. It needs a separate Finance review '
              'before mapping. No ledger entry will be posted.')
    work_id = f.state['work_id']
    with transaction.atomic():
        saved = invoke(f.actor, schedule_work.command, work_id, body=body)
        latest = invoke(f.actor, schedule_work.detail, work_id)
        receipts = [row for row in latest['exports'] if row['id'] == saved['record_id'] and row['kind'] == kind]
        if len(receipts) != 1 or latest['schedule_id'] != panel['schedule_id']:
            raise Unavailable('I could not verify the export against this schedule. Reopen the current version.')
    return _export_receipt(f, receipts, 'The schedule export is recorded. No ledger entry was posted.')


def _export_receipt(f, rows, message):
    suggestions = []
    for row in rows:
        pk = row['adjustment_id']
        message += f"\n{row['kind'].capitalize()} · export #{row['id']} · reporting adjustment #{pk}"
        suggestions.append(f'Review reporting adjustment #{pk}')
    result = recorded(f, message + '\nCheck the separate Finance decision before mapping.', suggestions=suggestions)
    result.refresh = False
    return result


def finance_step(f, action, line):
    panel = f.read(READ[line], f.state['work_id'])
    options = describe(f, line, panel)
    if line == SCHEDULES and action == 'export_income':
        return _income_export(f, panel)
    if line == LEDGER and action in ('observe', 'restart_ledger', 'recheck_ledger'):
        return ledger_step(f, action, panel)
    if action == 'preview':
        suggestions = [verb.title() if verb != 'revoke' else 'Revoke approval'
                       for verb in DECISIONS if verb in options]
        station = {ASSETS: 'fixed asset', SCHEDULES: 'schedule', FORECAST: 'forecast'}.get(line)
        if station:
            suggestions.append(f"Show {station} stations for work #{f.state['work_id']}")
        if line == SCHEDULES:
            if _exportable(panel):
                suggestions.append(f"Export income adjustment for work #{f.state['work_id']}")
            for export in panel['exports']:
                suggestions.append(f"Show reporting adjustment #{export['adjustment_id']}")
        if line == FORECAST and panel['result'] and panel['result']['periods']:
            month = panel['result']['periods'][0]['month']
            suggestions.append(f"Show forecast actuals for work #{f.state['work_id']} in {month}")
            if panel.get('run_id'):
                suggestions.append(f"Draft forecast report for run #{panel['run_id']}")
        if line == LEDGER and panel['can_observe'] and panel['verification_evidence']:
            suggestions.append('Record ledger observation')
        return show(f, '\n'.join(f'{label} · {text}' for label, text in f.facts),
                    status='Finance review', suggestions=suggestions)
    if action not in DECISIONS or action not in options:
        raise Unavailable(HOLDS.get(panel.get('review_hold_code')) or panel['finding'] or
                          'Your role cannot make that decision at this stage. Check the current review packet.')
    body = dict(**versions(panel), verdict=action)
    operation = reviews.review
    if line == FORECAST:
        operation = forecasting.command
        require(f.actor, f.case, 'finance.forecast.review')
        # Same scoped choice as forecast_forms.commands(). Never pass proof text to a provider.
        records = f.case.evidence.filter(kind='forecast_review').order_by('-pk').values('id', 'kind', 'version')[:35]
        body.update(action='review', scenario_id=panel['scenario_id'], run_id=panel['run_id'],
                    role=f.choose('role', 'Review role', [(r, r) for r in panel['decisions'][action]]),
                    evidence_id=proof(f, records))
    elif line == LEDGER:
        operation = ledger.command
        body.update(action='review', check_id=panel['check_id'], evidence_id=proof(f, panel['review_evidence']))
    elif line == PRIVATE:
        rows = [(f"{s['id']}/{p}", f"{p.replace('_', ' ')} · v{s['version']} · #{s['id']}")
                for s in panel['review_subjects'] for p in s['purposes']]
        target, purpose = f.choose('subject', 'Review subject', rows).split('/', 1)
        body.update(kind='business_unit', work_id=int(target), purpose=purpose,
                    operation_key=f.state['request_key'], evidence_id=proof(f, panel['proofs']))
    elif line == ASSETS:
        targets = {entry['purpose']: entry['target_id'] for entry in panel['review_options'] if action in entry['verdicts']}
        purpose = f.choose('purpose', 'Review subject', [(p, f'{p.title()} · #{pk}') for p, pk in targets.items()])
        kind = 'ppe_basis_explanation' if purpose == 'basis' else 'finance_review'
        body.update(kind='asset', target_id=targets[purpose], purpose=purpose,
                    evidence_id=proof(f, panel['review_evidence'], kind=kind))
    else:
        body.update(kind='schedule', target_id=panel['schedule_id'],
                    evidence_id=proof(f, panel['evidence'], kind='finance_review'))
    if line != PRIVATE:
        body['reason' if line in (LEDGER, FORECAST) else 'note'] = f.field(
            'note', 'Review note', 'What did you check, and why are you making this decision?')
    decision(f, action, body, digest(panel))
    invoke(f.actor, operation, f.state['work_id'], body=body)
    return recorded(f, f'I recorded your {DECISIONS[action][1]} for the selected version. Check progress for the next step.')

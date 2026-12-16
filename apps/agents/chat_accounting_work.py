"""Work status and recovery follow the existing management accounts panel and review decisions."""
from django.db import transaction

from apps.core.factory_api import accounting, accounting_work
from apps.core.services import lock_case
from apps.finance import analysis
from apps.finance.rules import decimal
from apps.workflows import factory_accounting as native

from . import chat_accounting_intake as intake, chat_line_actions as actions
from .chat_line_inputs import source_rows
from .chat_line_tools import Unavailable, display, invoke
from .chat_types import Reply, metric


def _status(f, panel, message=''):
    text = [message] if message else []
    suggestions = []
    correction = panel['correction']
    if correction:
        text.append('The reviewer returned this extract. ' + display(correction['status_reason'])[:500])
        suggestions.append('Upload corrected extract')
    elif panel['successor_id']:
        text.append(f"Corrected work #{panel['successor_id']} is linked. The earlier decision remains here.")
        suggestions.append(f"Check accounting work #{panel['successor_id']}")
    elif panel['finding']:
        text.append(display(panel['finding'])[:500])
    if panel['setup_missing']:
        text.append('Missing settings · ' + ', '.join(panel['setup_missing'][:6]))
    for station in panel['review_stations']:
        statuses = sorted({item['status'] for item in station['subjects']})
        if statuses:
            text.append(f"• {station['label']} · {', '.join(statuses)}")
    published = panel['publication']
    if published:
        text.append(f"Report version #{published['version_id']} has {len(published['receipt_ids'])} recipient receipts. "
                    'No ledger entry was posted.')
    if any(task['can_claim'] or task['can_decide'] for task in panel['tasks']):
        suggestions.append(f"Show the review packet for work #{f.state['work_id']}")
    if panel['can_reconcile']:
        suggestions.append(f"Reconcile work #{f.state['work_id']}")
    if panel['can_recheck_reviewers']:
        suggestions.append('Recheck accounting reviewers')
    if panel['can_reassess'] and panel['source_id'] and not correction and not published:
        suggestions.append('Reassess accounting work')
    if panel['source_id'] and not published:
        suggestions.append('Check accounts progress')
    text.append(panel['next_action'])
    return Reply('\n'.join(text), title=f.title, status=panel['state'], state=f.state, links=f.links,
                 suggestions=suggestions + [f"Check work #{f.state['work_id']}"])


def manage(f):
    row = actions.select(f)
    panel = f.read(accounting_work.detail, row.pk)
    action = f.state['action']
    if action == 'progress':
        return _status(f, panel)
    if action == 'correct':
        if not panel['correction']:
            return _status(f, panel, 'There’s no current request for a corrected extract that you can supply.')
        pin = panel['correction']
        f.facts.append(('Returned for', display(pin['status_reason'])[:500]))
        options = f.read(accounting.intake_options, str(row.case_id))
        return intake.submit(f, options, pin)
    body = dict(expected_revision=panel['expected_revision'])
    if action == 'recheck':
        if not panel['can_recheck_reviewers']:
            return _status(f, panel, 'There’s no reviewer hold you can recheck on this work.')
        body.update(action='recheck_reviewers')
        f.confirm('Confirm reviewer check', body, 'I’ll ask the factory to check who is eligible to review this work.')
    else:
        if not panel['can_reassess'] or not panel['source_id'] or panel['correction'] or panel['publication']:
            return _status(f, panel, 'This work isn’t open for reassessment of the same source.')
        # Retain the exact adjustment set on the live head, even after an earlier reassessment.
        selected = native.inputs(row)
        if selected['source'] != panel['source_id']:
            raise Unavailable('The selected accounting source changed. Check the work again.')
        ids = selected['adjustment_ids']
        f.facts += [('Source', f"#{selected['source']}"), ('Adjustments', ', '.join(f'#{i}' for i in ids) or 'None')]
        reason = f.field('note', 'Reason', 'What changed, and why should Finance reassess this source?')
        body.update(action='reassess', case_revision=panel['case_revision'], source_id=selected['source'],
                    adjustment_ids=ids, reason=reason)
        f.confirm('Confirm reassessment', body, 'I’ll request a fresh assessment of this source and adjustment selection.')
    invoke(f.actor, accounting_work.command, row.pk, body=body)
    f.state.update(action='progress', reads=[])
    return _status(f, f.read(accounting_work.detail, row.pk), 'The request was recorded. Here is the current position.')


def _source_review(case, pk, period=None):
    source = analysis.source_for(case, pk)
    if period and {row.get('period') for row in source.batch.rows} != {period}:
        raise Unavailable(f'I can’t verify this trial balance for {period}. Select a source for that exact month.')
    review = analysis.current_review(case, 'source', source=source)
    if not review['valid']:
        raise Unavailable('This source still needs a current Finance approval. Check the source review before mapping it.')
    return review['id']


def mapping(f):
    sources = source_rows(f, 'source_id')
    pk = f.choose('source_id', 'Current source',
                  [(s['id'], f"Source #{s['id']} · {s['label']}", str(s['id'])) for s in sources],
                  empty='There’s no current source to map. Upload a trial balance and complete the source review first.')
    period = f.state.get('requested_period')
    review = _source_review(f.case, pk, period)
    if period:
        f.facts.append(('Period', period))
    f.facts.append(('Source approval', f'#{review}'))
    available = source_rows(f, 'adjustment_ids', pk)
    adjustments = f.several('adjustment_ids', 'Reporting adjustments',
                            [(r['id'], r['label']) for r in available], limit=100)
    body = dict(case_revision=f.case.revision, adjustment_ids=adjustments)
    f.confirm('Confirm mapping', [body, pk, review], 'I’ll prepare a mapping preview without posting to the ledger.')
    with transaction.atomic():
        case = lock_case(f.actor, f.case.pk, 'finance.calculate', f.case.revision)
        if _source_review(case, pk, period) != review:
            raise Unavailable('The source approval changed. Check it again before continuing.')
        made = invoke(f.actor, accounting.map_source, str(case.pk), pk, body=body)
        f.state = dict(flow='accounting', action='map', line=native.DEFINITION, case_id=str(case.pk),
                       source_id=pk, mapping_id=made['id'])
        note = f.read(accounting.mapping, str(case.pk), made['id'])
    summary = [f"{note['entity']} · {note['period']} · amounts in {note['currency']}. No ledger entry was posted."]
    if note['findings']:
        summary.extend('• ' + display(item)[:180] for item in note['findings'][:4])
    summary += ['Account | Amount | Report line', '--- | --- | ---']
    for row in note['rows'][:8]:
        values = (row['account'], row['amount'] if row['amount'] is not None else 'Unknown', row['report_line'] or 'Unmapped')
        summary.append(' | '.join(display(value)[:90].replace('|', '¦') for value in values))
    if len(note['rows']) > 8 or note['has_more_rows']:
        summary.append('\nShowing the first eight rows.')
    return Reply('\n'.join(summary), title=f"Accounting mapping #{note['id']}",
                 status='Needs attention' if note['findings'] else 'Preview ready',
                 metrics=[metric('Source', f'#{pk}'), metric('Findings', len(note['findings']))],
                 state=f.state, links=f.links, suggestions=['Which accounts aren’t mapped?', 'Start accounting preparation'])


def mapping_checks(f):
    """Read a current mapping, either just prepared here or attached to selected accounting work."""
    if f.state.get('work_id') or not f.state.get('mapping_id'):
        row = actions.select(f)
        panel = f.read(accounting_work.detail, row.pk)
        if not panel['mapping_id']:
            return _status(f, panel, 'I don’t have a mapping for this work yet.')
        f.state['mapping_id'] = panel['mapping_id']
    note = f.read(accounting.mapping, f.state['case_id'], f.state['mapping_id'])
    rows = note['rows']
    gaps = [r for r in rows if not r['report_line']]
    unknown = [r for r in rows if r['amount'] is None]
    zero = [r for r in rows if r['amount'] is not None and decimal(r['amount']) == 0]
    detail = [f"{note['entity']} · {note['period']} · {note['currency']} · source #{note['source_id']}"]
    if note['has_more_rows']:
        detail.append(f"Partial check. These counts cover the first {len(rows)} rows only.")
    if f.state['action'] == 'unmapped':
        detail.append(f'{len(gaps)} of {len(rows)} rows have no unique report line.')
        show = gaps
    else:
        detail.append(f'{len(zero)} rows carry an explicit zero. {len(unknown)} have an unknown amount. '
                      'I keep missing figures blank. I can’t infer a workbook formula from those blanks.')
        show = unknown + zero
    for r in show[:12]:
        amount = r['amount'] if r['amount'] is not None else 'Unknown'
        origin = 'Missing source row' if r['origin'] == 'missing_source' else f"Source line {r['source_line']}"
        detail.append(f"• {display(r['account'])[:90]} · {amount} · {origin} · {r['report_line'] or 'Unmapped'}")
    if len(show) > 12:
        detail.append(f'Showing 12 of {len(show)} matching rows.')
    return Reply('\n'.join(detail), title=f"Accounting mapping #{note['id']}", status='Mapping check',
                 state=f.state, links=f.links, suggestions=['Which accounts aren’t mapped?', 'Are any amounts missing?'])

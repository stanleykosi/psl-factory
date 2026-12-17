"""The same management accounts stations as the Finance Lead's work item."""
import re

from apps.core.factory_api import accounts_stations as api
from apps.workflows import factory_accounting

from .chat_line_tools import invoke, normal

LABEL = dict(lineup='Send accounts for review', adjustments='Check reporting adjustments',
             notes='Save accounts notes', balance='Prepare the balance sheet',
             budget='Record the approved budget', breakdown='Break down client income',
             publish='Publish the reviewed accounts')


def intent(question, previous):
    q = normal(question)
    if (previous.get('action') or '').startswith('accounts_') and previous.get('asking'):
        return 'answer'
    q = re.sub(r'^(?:(?:please|can you|could you|chidi) )+', '', q)
    q = re.sub(r' (?:for )?work \d+$', '', q)
    if q != 'check accounts progress' and not previous.get('work_id') and not re.search(r'\bwork \d+\b', normal(question)):
        return ''
    if q in ('check accounts progress', 'what is holding up the accounts', 'what s left on the accounts',
             'what is missing from the accounts', 'are the accounts ready to publish'):
        return 'accounts_status'
    for station, phrase in LABEL.items():
        if q == normal(phrase):
            return 'accounts_' + station
    return ''


def overview(f, data, note=''):
    items = data['records']
    lines = [note] if note else []
    saved = [LABEL[key] for key in LABEL if items[key]]
    if saved:
        lines.append('Recorded so far · ' + ', '.join(saved))
    lines.append(f"{len(data['unmatched'])} accounts still need a report line." if data['unmatched']
                 else 'All accounts have a report line.' if data['mapped_rows'] else 'Waiting for the mapped accounts.')
    if data['balance']:
        delta = data['balance']['difference']
        lines.append('Balance sheet difference · ' + (str(delta) if delta is not None else 'unknown'))
    if items['publish']:
        lines.append('Publication was requested. Check work progress for the delivery receipts.')
        suggestions = [f"Check accounting work #{f.state['work_id']}"]
    else:
        pending = [key for key in LABEL if not items[key] and key != 'publish']
        if pending:
            lines.append('Still to record · ' + ', '.join(LABEL[key] for key in pending))
        lines.append(data['publish_why_not'] or 'Ready for a separate publication decision.')
        next_steps = ['lineup'] if not data['worked'] else pending
        if data['worked'] and data['publish_ready']:
            next_steps.append('publish')
        suggestions = [LABEL[key] for key in next_steps if data['can'][key]]
        if data['worked'] and not data['publish_ready']:
            suggestions.append(f"Show the review packet for work #{f.state['work_id']}")
    f.reply('\n'.join(lines), 'Management accounts', suggestions=suggestions)


def amounts(raw):
    rows = []
    for line in raw.splitlines():
        label, sep, amount = line.rpartition('=')
        if not sep or not label.strip() or not amount.strip():
            raise ValueError
        rows.append(dict(label=label.strip(), amount=None if normal(amount) == 'unknown' else amount.strip()))
    return rows


def fields(f, row, data, station):
    if station == 'lineup':
        choices = []
        for item in data['unmatched']:
            name = item['account']
            line = f.choose('map_' + name, name, [(s, s) for s in data['report_lines']],
                            prompt=f'Where should {name} appear? Skip leaves it open for review.',
                            auto=False, optional=True)
            choices.append(dict(account=name, report_line=line))
        return dict(choices=choices)
    if station == 'adjustments':
        selected = factory_accounting.inputs(row)['adjustment_ids']
        names = [a['reference'] for a in data['adjustments'] if a['id'] in selected]
        f.facts.append(('Current adjustments', ', '.join(names) or 'None'))
        return dict(adjustment_ids=selected)
    if station == 'notes':
        remark = f.field('remark', 'Comment', 'What should the reviewer know about these figures? Say Skip for no comment.', skip=True)
        return dict(remark=remark or '')
    if station == 'balance':
        return {key: f.field(key, key.capitalize(), f'Enter {key}, one per line, as label = amount. '
                             'Use unknown for an unknown amount or Skip for no lines.', skip=True, parse=amounts) or []
                for key in ('assets', 'liabilities', 'equity')}
    if station == 'budget':
        ref = f.field('reference', 'Budget version', 'Which budget version was approved?', max_len=100)
        coverage = f.choose('coverage', 'Coverage', [(s,s) for s in ('complete','partial','unknown')])
        approval = f.field('approval', 'Approval', 'Where was this specific budget approved?')
        text = f.field('budget_csv', 'Budget', 'Paste the approved budget CSV including the header row.')
        return dict(reference=ref, completeness=coverage, approval=approval, file_text=text)
    if station == 'breakdown':
        rows = f.field('income', 'Income', 'Enter each client and amount on a separate line as client = amount. '
                       'Use unknown for a missing figure.', parse=amounts)
        return dict(rows=[dict(client=r['label'], amount=r['amount']) for r in rows])
    return {}


def handle(f, row):
    f.title = f'Management accounts · work #{row.pk}'
    data = f.read(api.detail, row.pk)
    station = f.state['action'].removeprefix('accounts_')
    if (station == 'status' or data['records']['publish'] or not data['can'][station]
            or station != 'lineup' and not data['worked']
            or station == 'publish' and not data['publish_ready']):
        overview(f, data)
    existing = data['records'][station]
    if existing and station in ('lineup', 'adjustments', 'breakdown'):
        overview(f, data, 'Already recorded. I kept the existing choices and movements.')
    action = {'lineup': 'send_for_review', 'publish': 'publish'}.get(station, 'save_' + station)
    body = dict(action=action, expected_revision=data['work_revision'],
                expected_version=existing['version'] if existing else 0, **fields(f, row, data, station))
    effect = LABEL[station] + f' for work #{row.pk}.'
    if existing:
        effect += f" This will replace version {existing['version']}."
    if station == 'publish':
        effect += ' The factory will send the reviewed PDF to the configured recipients and check delivery.'
    f.confirm('Confirm ' + LABEL[station].lower(), body, effect)
    invoke(f.actor, api.command, row.pk, body=body)
    f.state.update(action='accounts_status', reads=[], values={}, raw={})
    overview(f, f.read(api.detail, row.pk), 'Recorded · ' + LABEL[station])

"""Edit cited PMO narratives and refresh reports through the existing correction stations."""
from apps.core.factory_api import leadership_reports, weekly_reports

from .chat_line_actions import recorded
from .chat_line_inputs import WEEKLY
from .chat_line_reviews import show, versions
from .chat_line_tools import Unavailable, display, invoke
from .chat_types import metric

EDIT = r'(?:edit|change|correct|revise|update|amend|rewrite) (?:the |this |my |returned )?'
WEEK = r'weekly (?:client |project |status )?(?:report|update|draft)'
LEADERSHIP = r'(?:leadership (?:report|draft|update)|tuesday (?:leadership )?(?:report|update)|monthly executive report)'
DETAILS = r'(?:show|review|list|check|read) (?:me )?(?:the |my |this )?'
WEEKLY_STEPS = {
    'save_week': r'save (?:a |the |my |this )?(?:private )?weekly (?:correction|changes|draft)',
    'submit_week': r'(?:submit|use) (?:the |my |this )?(?:saved |private )?weekly (?:correction|changes|draft)',
    'edit_report': EDIT + WEEK,
    'report_sources': DETAILS + r'weekly (?:report )?(?:sources|coverage|receipts|evidence|changes)',
}
LEADERSHIP_STEPS = {
    'edit_report': EDIT + LEADERSHIP,
    'refresh_leadership': r'(?:refresh|rebuild|regenerate) (?:the |this |my )?' + LEADERSHIP,
    'report_sources': DETAILS + r'leadership (?:report )?(?:sources|coverage|receipts|evidence)',
}
STEPS = set(WEEKLY_STEPS) | set(LEADERSHIP_STEPS)


def title(key):
    return key.replace('_', ' ').capitalize()


def options(panel, weekly):
    steps = []
    if panel.get('can_correct'):
        if weekly:
            if panel.get('editable_parts'):
                steps.append('Edit weekly report')
                if panel['return_review_id']:
                    steps.append('Save private weekly correction')
            if panel.get('draft'):
                steps.append('Submit saved weekly correction')
            if panel.get('template_options'):
                steps.append('Prepare the weekly draft')
        elif panel.get('editable_sections'):
            steps.append('Edit leadership report')
        elif panel['selection'].get('scope'):
            steps.append('Refresh leadership report')
    return steps


def sources(f, panel, weekly):
    lines, metrics = [], []
    if weekly:
        if panel.get('sources_changed'):
            lines.append('The records have changed since this report was prepared.')
        for key, group in (panel.get('week') or {}).items():
            count = group['count']
            lines.append(f'{title(key)} · {count}')
            lines.extend('• ' + display(entry['label']) for entry in group['items'])
            if count > len(group['items']):
                lines.append(f'{count - len(group["items"])} more in the register.')
        for source in panel.get('activity_sources', []):
            lines.append(f'{source["label"]} · {source["state"]}')
        lines.extend(panel.get('citations', []))
        if note := panel.get('return_note'):
            lines.append('Returned for changes · ' + note)
        if changes := panel.get('changes'):
            lines.append(f'{changes["by"]} changed the weekly update · {changes["reason"]}')
            for item in changes['items']:
                lines.append(f'{title(item["section"])} · {item["was"]} → {item["now"]}')
    else:
        coverage = panel['coverage']
        metrics.append(metric('Projects', coverage['projects'], title(coverage['scope'])))
        lines.append('Coverage as of ' + coverage['captured_at'])
        for item in coverage['counts']:
            lines.append(f'{title(item["domain"])} · {item["count"]}')
        for project in coverage['project_register']:
            missing = project['unavailable_domains']
            if missing:
                lines.append(f'{project["name"]} · unavailable to you for ' + ', '.join(missing))
    for recipient in panel.get('recipients', []):
        receipt = recipient.get('receipt_id')
        state = f'receipt #{receipt}' if receipt else 'no receipt yet'
        lines.append(f'{recipient["name"]} · {recipient["status"]} · {state}')
    if not lines:
        lines.append(panel['next_action'])
    text = '\n'.join(lines)
    if len(text) > 18000:
        text = text[:18000] + '\n\nOpen the work item for the remaining details.'
    return show(f, text, suggestions=['Show the draft', *options(panel, weekly)], metrics=metrics)


def wording(section):
    citations = ', '.join(f'#{pk}' for pk in section['evidence_ids']) or 'No citations yet'
    coverage = section.get('coverage')
    return display(section['text']) + '\n' + (title(coverage) + ' · ' if coverage else '') + citations


def revise(f, parts, saved, *, submit=False):
    """Preserve native coverage and evidence. Only change explicitly named text."""
    selected = [] if submit else f.several(
        'sections', 'Which sections should I change?', [(key, title(key)) for key in parts], required=True)
    if 'report_text' in f.raw and len(selected) == 1:
        key = 'text_' + selected[0]
        value = f.raw.pop('report_text')
        f.clear(key)
        f.raw[key] = value
    changed = {}
    for key, part in parts.items():
        item = saved[key] if saved else part
        label = title(key)
        if key in selected:
            before = wording(item)
            f.facts.append(('Previous ' + label.lower(), before))
            text = f.field(
                'text_' + key, label,
                f'What should {label.lower()} say?\n\n{before}\n\nI’ll keep these citations. '
                f'You can revise this again with “Change {label.lower()} text to …”.',
                max_len=10000)
            item = {**item, 'text': text}
        elif item != part:
            f.facts.append(('Saved ' + label.lower(), wording(item)))
        changed[key] = item
    return changed


def correct(f, action, panel):
    weekly = f.state['line'] == WEEKLY
    if action == 'report_sources':
        return sources(f, panel, weekly)
    if not panel['can_correct']:
        raise Unavailable(panel['next_action'])
    selection = dict(panel['selection'])
    body = dict(**versions(panel), selection=selection)
    f.facts.append(('Reporting period', f'{selection["start_at"]} up to {selection["end_at"]}'))
    if panel['document_version_id']:
        f.facts.append(('Document version', f'#{panel["document_version_id"]}'))
    saved, submit = None, action == 'submit_week'
    saving = action == 'save_week'
    if weekly:
        operation = weekly_reports.correction
        if not panel['editable_parts']:
            raise Unavailable('There is no editable weekly narrative yet. Check progress or ask me to prepare the weekly draft.')
        if saving and not panel['return_review_id']:
            raise Unavailable('A private correction can be saved once this weekly report has been returned.')
        if note := panel.get('return_note'):
            f.facts.append(('Review note', note))
        draft = panel['draft']
        if draft:
            saved = draft['values']
            if dict(saved['selection'], content_id=None) != dict(selection, content_id=None):
                raise Unavailable('The saved copy uses different report inputs. Review those inputs in the work item first.')
            f.facts.append(('Saved copy', f'I’ll include your pending edits from draft #{draft["id"]}.'))
        elif submit:
            raise Unavailable('You don’t have a private correction saved for this returned report.')
        selection['content_id'] = None
        parts = revise(f, panel['editable_parts'], saved and saved['parts'], submit=submit)
        body.update(parts=parts, draft_id=draft['id'] if draft else None, action='save_draft' if saving else 'correct')
        if not saving and any(not part['text'].strip() or not part['evidence_ids'] for part in parts.values()):
            raise Unavailable('Each section needs wording and evidence before submission. Complete the cited copy in the work item.')
    else:
        operation = leadership_reports.correct
        scope = selection.get('scope')
        selection['content_id'] = None
        f.facts.append(('Audience', title(selection['audience'])))
        if scope and action == 'refresh_leadership':
            # The native service rebuilds the register and its provenance. Never
            # submit an actor, policy, calculated content or scope mode from chat.
            selection['scope'] = {'domains': scope['domains']}
            body['sections'] = None
            f.facts.append(('Project coverage', ', '.join(scope['domains'])))
        elif not scope and action == 'edit_report' and panel['editable_sections']:
            body['sections'] = revise(f, panel['editable_sections'], None)
        elif scope:
            return show(f, 'This report is calculated from project records. I can refresh its coverage.',
                        suggestions=['Refresh leadership report'])
        else:
            return show(f, panel['next_action'], suggestions=options(panel, weekly))
    if submit and saved['reason'] and 'reason' not in f.raw and 'reason' not in f.values:
        f.raw['reason'] = saved['reason']
    body['reason'] = f.field('reason', 'Reason', 'What prompted the correction? I’ll keep this reason with the change.')
    if saving:
        phrase = 'Confirm private draft'
        effect = 'I’ll save these weekly changes privately. The returned report stays as it is.'
    elif action == 'refresh_leadership':
        phrase = 'Confirm leadership refresh'
        effect = 'I’ll rebuild this report’s coverage from current permitted records, keeping its period and audience.'
    else:
        phrase = 'Confirm report correction'
        effect = 'I’ll submit the revised wording with the same evidence and keep the previous version on record.'
    if not saving:
        if weekly or selection['kind'] == 'monthly_executive':
            effect += ' A fresh review is needed before publication.'
        else:
            effect += ' The Tuesday report can continue to internal delivery without another approval.'
    f.confirm(phrase, body, effect)
    invoke(f.actor, operation, f.state['work_id'], body=body)
    if saving:
        return recorded(f, 'I saved your private changes. The report is still returned.',
                        suggestions=['Edit weekly report', 'Submit saved weekly correction'])
    return recorded(f, 'The report inputs have been updated. I’ll show the next review or delivery step as work progresses.',
                    status='Correction recorded', suggestions=['Show the draft'])

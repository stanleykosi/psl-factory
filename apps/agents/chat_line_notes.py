"""Source review and note renewal on existing minutes work."""
from django.core.exceptions import ValidationError
from pypdf.errors import PdfReadError

from . import document_parser
from apps.core.factory_api import commands, minutes

from .chat_line_actions import recorded
from .chat_line_reviews import show, versions
from .chat_line_tools import Unavailable, display, file_for, invoke

RENEW = 'Replace meeting notes'
READ = 'Show meeting notes'
CHECK = 'Check meeting details'


def summary(f, panel):
    notes = panel['notes']
    lines = [f"{panel['reference']} · {panel['audience'].capitalize()} minutes",
             f"{notes['filename'] or 'Typed notes'} · {notes['added_by']} · {notes['added_at'][:10]}"]
    if notes['too_old']:
        lines.append('The notes are past the project’s age limit for drafting. Add the current copy again.')
    reading = panel.get('tola') or {}
    for key in ('message', 'purpose', 'held_at', 'summary'):
        if reading.get(key):
            lines.append(display(reading[key]))
    for row in panel.get('suggestions', []):
        lines.append(f"Suggested {row['kind']} · {display(row['proposed_title'])}\n“{display(row['quote'])}”")
    if panel.get('returned'):
        lines.append('Returned for changes · ' + display(panel['returned']['note']))
    if panel.get('earlier'):
        lines.append('Earlier meeting summary · ' + display(panel['earlier']['summary']))
    if panel.get('actions'):
        lines.append('Existing commitments')
        lines.extend(f"• {display(row['description'])} · {row['owner'] or 'unassigned'} · {row['status']}"
                     for row in panel['actions'])
    choices = []
    if notes['can_replace']:
        choices.append(RENEW)
    elif panel['can_confirm'] and not notes['too_old']:
        choices.append(CHECK)
    if panel.get('document'):
        choices.append('Show the minutes')
    if panel.get('actions'):
        choices.append('Show project actions')
    return show(f, '\n'.join(lines), status='Notes need renewal' if notes['too_old'] else 'Meeting notes',
                suggestions=choices)


def apply(f, action):
    work_id = f.state['work_id']
    panel = f.read(minutes.detail, work_id)
    notes = panel['notes']
    if action == 'show_notes':
        return summary(f, panel)
    if not notes['too_old']:
        raise Unavailable('These notes are still current or the draft is already available. There’s nothing to replace.')
    if not notes['can_replace']:
        raise Unavailable('These notes need renewal by someone who can manage this work and supply evidence.')
    upload = f.uploaded('notes_file', 'New source', ('.pdf', '.txt', '.docx', '.xlsx'),
                        'Attach the current meeting notes as text, Word, Excel or a readable PDF. '
                        'You can use the same file again if it still reflects the meeting.')
    file = file_for(upload)
    try:
        excerpt = document_parser.extract(file.name, file.read())
    except (ValidationError, PdfReadError, IndexError, ValueError):
        f.clear('notes_file')
        f.state.pop('attachments', None)
        f.ask('notes_file', 'I couldn’t read these notes. Attach a readable text, Word, Excel or PDF copy.', upload=True)
    file.seek(0)
    f.facts.extend([('Meeting', f"{panel['reference']} · {panel['audience']}"),
                    ('Earlier notes', f"{notes['filename'] or 'Typed notes'} · {notes['added_at'][:10]}"),
                    ('New notes excerpt', display(excerpt[:800]) + ('…' if len(excerpt) > 800 else ''))])
    body = versions(panel)
    f.confirm('Confirm notes renewal', body,
              'I’ll replace the source for this draft and retain the earlier record. '
              'The meeting details, decisions and commitments need your confirmation again.', durable=True)
    invoke(f.actor, commands.renew_minutes_notes, work_id, body=body, files={'notes_file': file})
    return recorded(f, 'I added the notes again. Check the meeting details before confirming the new version.',
                    suggestions=[READ, CHECK])

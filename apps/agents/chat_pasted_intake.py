"""Quoted intake is text for review. Never feed it to the command or field parser."""
import re

from .chat_line_inputs import ISSUE

REQUEST = re.compile(
    r'^(?:please[ ,]+)?(?:log|raise|open|draft|record|create|report|request|start) '
    r'(?:(?:a|an|this|the) )?(issue|bug|change(?: request)?) '
    r'(?:from|using|based on) (?:(?:this|the|a|an|pasted|client|customer) )*'
    r'(?:e-?mail|message|note)(?:[ \t]*:[ \t]*|[ \t]*\r?\n|[.?!]?$)', re.I)
HEADER = re.compile(r'^(from|sent|date|to|cc|bcc|reply-to|subject):\s*(.*)$', re.I)
QUOTE = re.compile(r'^(?:>|-{2,}\s*(?:original|forwarded) message|on .{1,130} wrote:|--$)', re.I)


def match(conversation, text):
    if conversation.persona == 'tola':
        return REQUEST.match(text.strip())
    return None


def proposed(text, request):
    """Copy only intact short text. A human still supplies classification, people and evidence."""
    line = ISSUE if request[1].casefold() in ('issue', 'bug') else 'pmo-change/v1'
    subject = ''
    body = []
    for source in text.strip()[request.end():].splitlines():
        source = source.strip()
        if not source:
            continue
        if QUOTE.match(source):
            break
        header = HEADER.match(source)
        if not body and header:
            if header[1].lower() == 'subject':
                subject = header[2]
            continue
        body.append(source)
    message = ' '.join(body)
    fields = {}
    if line == ISSUE:
        title = subject or (body[0] if body else '')
        if title and len(title) <= 240:
            fields['title'] = title
        if message and message != title and len(message) <= 4000:
            fields['note'] = message
    else:
        description = message or subject
        if 0 < len(description) <= 400:
            fields['description'] = description
    return line, fields

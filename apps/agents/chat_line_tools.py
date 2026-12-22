"""Conversational forms for factory operations.

Every selected value is resolved again against the caller's authorised choices.
Only an exact, previously shown proposal can be executed. Model hints can help
find wording in the request but never select a principal, endpoint or verdict.
"""
import copy
import hashlib
import json
import re
from datetime import datetime, time, timedelta
from pathlib import PurePath
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpRequest, QueryDict
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from adapters import case_uploads
from apps.documents.contracts import digest
from apps.identity.services import require

from .assistant_models import AssistantConversation
from .chat_types import Reply, link
from .models import CaseUpload

ZONE = ZoneInfo('Africa/Lagos')
PAGE = 6
SKIP = {'none', 'skip', 'not set', 'no', 'leave blank', 'unknown', 'not available', 'not applicable', 'no thanks'}
NEXT = {'more', 'next', 'next page', 'show more', 'more options', 'show more options'}
BACK = {'previous', 'previous page', 'back a page'}


def normal(text):
    return ' '.join(re.findall(r'[\w]+', str(text).casefold().replace('_', ' ')))


def display(text):
    return ' '.join(str(text).split())


def say_day(value):
    return value.strftime('%d %b %Y').lstrip('0')


def parse_day(text):
    today = timezone.localdate(timezone=ZONE)
    value = re.sub(r'(\d)(st|nd|rd|th)\b', r'\1', text.lower().replace(',', '').strip())
    if value in ('today', 'tomorrow', 'yesterday'):
        return today + timedelta(days={'today': 0, 'tomorrow': 1, 'yesterday': -1}[value])
    for fmt in ('%Y-%m-%d', '%d %B %Y', '%d %b %Y', '%B %d %Y', '%b %d %Y', '%d/%m/%Y'):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise ValueError


def parse_when(text):
    value = re.sub(r'\s+(wat|lagos time)$', '', text.strip(), flags=re.I)
    if value.lower() in ('now', 'just now'):
        return timezone.now().astimezone(ZONE).replace(microsecond=0).isoformat()
    if 'T' in value and ':' in value:
        dt = datetime.fromisoformat(value)
        return (dt if dt.tzinfo else dt.replace(tzinfo=ZONE)).astimezone(ZONE).isoformat()
    match = re.fullmatch(r'(.+?)\s+(?:at\s+)?(\d{1,2})(?::(\d\d))?\s*(am|pm)?', value.lower())
    if not match or not (match[3] or match[4]):
        raise ValueError
    hour, minute = int(match[2]), int(match[3] or '0')
    if match[4]:
        if hour not in range(1, 13):
            raise ValueError
        hour = hour % 12 + 12 * (match[4] == 'pm')
    return datetime.combine(parse_day(match[1]), time(hour, minute), ZONE).isoformat()


def flag(value):
    return {True: 'Yes', False: 'No', None: 'Unknown'}[value]


def past(text):
    stamp = timezone.now().isoformat() if normal(text) in ('now', 'just now') else parse_when(text)
    if parse_datetime(stamp) > timezone.now():
        raise ValueError
    return stamp


class Stop(Exception):
    """A question or hold, before any write."""


class Unavailable(Exception):
    def __init__(self, message, *, status=422):
        self.message = message
        self.status = status
        super().__init__(message)


def invoke(actor, operation, *ids, query=None, body=None, files=None):
    """Use a fixed application operation in process, including its strict validator.

    No URL, request method or controller is resolved from user or model text.
    Only native JSON and form handlers designated by code below are called.
    """
    request = HttpRequest()
    request.method = operation.operation['method']
    request.user = actor
    request.GET = QueryDict(urlencode({k: v for k, v in (query or {}).items() if v is not None}))
    if operation.operation['multipart']:
        request.content_type = 'multipart/form-data'
        request.POST = QueryDict(urlencode({k: v for k, v in body.items() if v is not None}))
        for field, file in (files or {}).items():
            request.FILES[field] = file
    elif body is not None:
        request.content_type = 'application/json'
        request._body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
    result = operation(request, *ids)
    data = json.loads(result.content)
    if result.status_code >= 400:
        if result.status_code in (401, 403, 404):
            raise PermissionDenied
        messages = [item['message'] for item in data.get('fields', [])[:2]]
        raise Unavailable(' '.join(messages) or data['message'], status=result.status_code)
    return data


def cases(conversation):
    from .assistant import cases_for, open_cases
    source = open_cases if conversation.scope == 'department' else cases_for
    scope = source(conversation.actor, conversation.persona).filter(
        tenant=conversation.case.tenant, synthetic=conversation.case.synthetic, kind='project')
    return scope if conversation.scope == 'department' else scope.filter(pk=conversation.case_id)


def attachment(actor, case, pk):
    from .upload_views import file_workspaces
    require(actor, case, 'evidence.add')
    upload = CaseUpload.objects.filter(actor=actor, case=case, case__in=file_workspaces(actor), pk=pk).first()
    if not upload:
        raise PermissionDenied
    return upload


def file_for(upload):
    raw = case_uploads.read(upload)
    if len(raw) != upload.size or hashlib.sha256(raw).hexdigest() != upload.sha256:
        raise ValidationError('The file changed since you selected it. Attach the correct copy again.')
    return SimpleUploadedFile(upload.name, raw)


def ordinal(text):
    value = re.sub(r'^(?:(?:choose|use|select|pick|go with|the|number|option|item|project)\s+)+', '', normal(text))
    value = re.sub(r' (one(?: please)?|please)$', '', value)
    order = ('first', 'second', 'third', 'fourth', 'fifth', 'sixth')
    for names in (order, ('one', 'two', 'three', 'four', 'five', 'six')):
        if value in names:
            return names.index(value)
    if re.fullmatch(r'[1-6](?:st|nd|rd|th)?', value):
        return int(value[0]) - 1
    return None


def match_choice(text, rows):
    """Resolve a visible name, distinct reference or unambiguous fragment."""
    q = normal(text)
    if not q:
        return None
    for test in (lambda value: value == q, lambda value: value.startswith(q+' '),
                 lambda value: len(q) >= 3 and ' '+q+' ' in ' '+value+' '):
        hits = [row for row in rows if any(test(normal(name)) for name in row[1:] if name)]
        if hits:
            return hits[0] if len(hits) == 1 else None
    return None


# Inline details let a person supply several answers at once. Correcting any
# field discards the confirmation and rechecks the dependent source choices.
ALIASES = {
    'project': ('project', 'workspace'), 'owner_id': ('owner', 'responsible owner'),
    'project_reference': ('project reference', 'project filter'), 'share_url': ('share link', 'workbook link'),
    'engineers': ('engineers', 'assigned engineer', 'assigned engineers'), 'date_opened': ('opened on', 'date opened'),
    'jira_ticket': ('jira', 'jira ticket'), 'category': ('category', 'change category'),
    'sections': ('sections', 'section'), **{
        'text_' + key: (key.replace('_', ' ') + ' text',) for key in (
            'status', 'risks', 'timeline', 'next_steps', 'progress', 'dependencies', 'blockers',
            'delivery_health', 'performance', 'escalations', 'critical_incidents')},
    'evidence_id': ('evidence', 'proof'), 'title': ('title', 'issue title'), 'kind': ('kind', 'type'),
    'next_action': ('next action', 'next step'), 'note': ('note', 'comment', 'review note'),
    'reason': ('reason', 'why'), 'severity': ('severity',), 'description': ('description', 'details'),
    'mode': ('mode', 'start from', 'basis of work'), 'module_type': ('module type',),
    'module': ('module', 'service'), 'name': ('name', 'module name'), 'requested_by': ('requested by', 'requester'),
    'due_date': ('due date', 'due'), 'reference': ('reference', 'bid reference', 'billing reference'),
    'received_at': ('received', 'received at', 'received on'), 'project_name': ('project name',),
    'prospect_name': ('prospect', 'prospect name'), 'submission_method': ('submission method', 'submit by'),
    'submission_target': ('submission target', 'submit to'),
    'deadline': ('deadline', 'deadline status'), 'audience': ('audience',), 'to': ('destination', 'to'),
    'plan_edit': ('plan edit', 'plan change'), 'plan_field': ('phase detail',),
    'phase': ('phase', 'target phase'), 'phase_name': ('phase name', 'new phase'),
    'weeks': ('weeks', 'phase weeks'), 'position': ('position',), 'billing_stage': ('billing stage',),
    'other_phase': ('alternate phase',),
    'plan': ('plan', 'fix'), 'critical_production': ('critical', 'critical production'), 'p1': ('p1',),
    'issue_id': ('issue',), 'template_id': ('template',), 'objective': ('objective',),
    'dependencies': ('dependencies',), 'notes': ('notes', 'meeting notes'),
    'content': ('content', 'information'), 'amount': ('amount',), 'amount_basis': ('tax basis', 'amount basis'), 'source': ('bank', 'source'),
    'locator': ('statement reference', 'locator'), 'transaction_ref': ('transaction reference', 'bank reference'),
    'not_before': ('not before', 'schedule for'), 'delivered_at': ('delivered at', 'delivery time'),
    'party': ('responder',), 'channel': ('channel',), 'responded_at': ('reply time',),
    'source_ref': ('source reference',), 'sent_to': ('sent to',), 'sent_on': ('sent on',),
    'where': ('address',), 'how': ('how',), 'answer': ('client reply', 'new answer'), 'answered_on': ('answered on',),
    'planned_start': ('planned start', 'start date'), 'brief': ('brief', 'project brief'), 'client_name': ('client name',),
    'client_title': ('client title',), 'duration': ('duration',), 'starts_on': ('starts on',),
    'customer_date': ('customer date', 'customer decision date'), 'reminder': ('reminder',), 'remind_at': ('remind at',),
    'currency': ('currency',), 'message': ('message', 'wording'), 'route': ('route',), 'loss_reason': ('loss reason',),
    'price_target': ('price line', 'price target'), 'terms': ('terms', 'new terms'),
    'cover_note': ('cover note',), 'file_extension': ('file extension', 'file type'), 'file_count': ('file count',),
    'file_size_rule': ('size rule',), 'file_size_bytes': ('byte limit',), 'requirement_key': ('requirement',), 'disposition': ('disposition', 'coverage'), 'page_number': ('page',),
    'timing': ('timing',), 'required': ('support required',), 'gaps': ('gaps',),
    'contact_name': ('contact name',), 'email': ('email',), 'summary': ('summary',), 'purpose': ('purpose',),
    'held_at': ('held at',), 'decisions': ('decisions',), 'participants': ('participants',), 'followups': ('actions',),
    'retro_well': ('what went well',), 'retro_issues': ('what went wrong', 'what did not', "what didn't", 'what didn’t'),
    'retro_lessons': ('lessons learned', 'lessons for next projects'),
    'method': ('method',), 'signer_name': ('signer',), 'sow_locator': ('sow reference',), 'prd_locator': ('prd reference',),
    'design_deliverables': ('design deliverables',), 'development_deliverables': ('development deliverables',),
    'modules': ('modules',), 'out_of_scope': ('out of scope', 'exclusions'), 'roles': ('estimates', 'roles', 'team estimates'),
    'running_costs': ('running costs',), 'milestones': ('milestones',), 'billing_stages': ('billing stages', 'billing split'),
    'price_level': ('price level',), 'overview': ('overview',), 'objectives': ('objectives',),
    'implemented_at': ('implemented at',), 'customers_affected': ('customers affected',), 'side_effects': ('side effects',),
    'contributor': ('contributor', 'assessor'), 'scope_items': ('scope items',), 'effort_person_days': ('person days', 'effort'),
    'production_impact': ('production impact',), 'cost_impact': ('cost impact',), 'client_facing': ('client facing',),
    'timeline_impact': ('timeline impact',), 'timeline': ('timeline',), 'discipline': ('discipline',),
    'cost_resource': ('cost resource',), 'risk': ('risk',), 'dependency': ('dependency',),
    'pm_signature': ('pm signature',), 'client_signature': ('client signature',),
    'pm_signature_id': ('pm evidence',), 'client_signature_id': ('client evidence',),
    'observed_at': ('observed at',), 'confirmed': ('confirmed',), 'metrics': ('metrics',),
    'released_at': ('released at',), 'environment': ('environment',), 'verify_sample': ('verify sample',),
    'requires_ui': ('ui required',), 'client_signoff_required': ('client signoff required', 'client sign off required'),
    'fix_id': ('fix proof', 'resolution proof'), 'root_cause_id': ('root cause', 'root cause proof'),
    'milestone_id': ('milestone', 'blocked milestone'), 'team_key': ('team',),
    'record_id': ('record', 'owner record'), 'artifact_ref': ('artifact reference',), 'artifact_version': ('artifact version',),
    'artifact_sha256': ('artifact hash',), 'source_version': ('source version',), 'signatory_ref': ('signatory',),
    'decided_at': ('decided at',), 'report_text': ('report text', 'corrected report'), 'retrospective_id': ('retrospective',),
    'readiness_id': ('readiness',), 'decided_on': ('decided on',), 'result': ('result', 'outcome'),
    'role': ('role',), 'proof': ('statement', 'bank statement'), 'period': ('period', 'week'),
}
FIELD_NAMES = {word: name for name, aliases in ALIASES.items() for word in aliases}
LABELS = '|'.join(map(re.escape, sorted(FIELD_NAMES, key=len, reverse=True)))
INLINE = re.compile(r'(?:^|[\n;,]\s*)('+LABELS+r')\s*[:=]\s*', re.I)
EDIT = re.compile(r'^(?:please\s+)?(?:change|replace|correct|edit|set|update)\s+(?:the\s+)?('+LABELS+
                  r')(?:\s+(?:to|with)\s+(.+))?$', re.I | re.S)


def command_text(text):
    """Labeled answers may contain other commands, references or document numbers."""
    return re.split(r'[;\n]|,\s*[a-z][\w -]*[:=]', text, maxsplit=1, flags=re.I)[0]


def inline(text, hint=None):
    fields = {}
    if isinstance(hint, dict) and isinstance(hint.get('fields'), dict):
        for name, val in list(hint['fields'].items())[:20]:
            key = name.split('.')[-1]
            if (key in ALIASES and key not in ('role', 'owner_id', 'engineers', 'evidence_id', 'proof', 'issue_id', 'template_id', 'content', 'source')
                    and isinstance(val, str) and val.strip() and val.strip().casefold() in text.casefold()):
                fields[key] = val.strip()
    found = list(INLINE.finditer(text))
    for i, match in enumerate(found):
        end = found[i+1].start() if i+1 < len(found) else len(text)
        fields[FIELD_NAMES[match[1].lower()]] = text[match.end():end].strip()
    return fields


class Flow:
    """A small, replayable native form. State stays server-side on one turn."""

    def __init__(self, conversation: AssistantConversation, text, previous, key, hint=None):
        self.conversation = conversation
        self.actor = conversation.actor
        self.text = text.strip()
        self.key = key
        self.state = copy.deepcopy(previous)
        self.waiting = self.state.pop('asking', '')
        self.offered = self.state.pop('offered', [])
        self.page = self.state.pop('page', 0)
        self.confirmation = self.state.pop('confirmation', '')
        self.state.pop('durable', None)
        self.values = self.state.setdefault('values', {})
        self.raw = self.state.setdefault('raw', {})
        self.titles = self.state.setdefault('labels', {})
        self.facts = []
        self.links = []
        self.title = ''
        self.case = None
        self.edited = False
        self.pins = self.state.setdefault('pins', {})
        self.state.pop('reads', None)
        self.state.pop('files', None)
        self.state.pop('upload_waiting', None)
        self.state.pop('option_cases', None)
        self.state.pop('option_works', None)
        updates = inline(self.text, hint if self.state.get('flow') == 'start' else None)
        editing = EDIT.fullmatch(self.text)
        if editing and self.waiting and self.waiting != 'project':
            updates[FIELD_NAMES[editing[1].lower()]] = (editing[2] or '').strip()
        if updates:
            self.edited = True
            for name, new in updates.items():
                self.clear(name)
                self.raw[name] = new

    def clear(self, name):
        self.values.pop(name, None)
        self.titles.pop(name, None)
        self.pins.pop(name, None)
        self.raw.pop(name, None)
        self.confirmation = ''

    def reply(self, text, status, *, suggestions=(), upload=False, metrics=()):
        raise Stop(Reply(text, state=self.state, title=self.title, status=status, metrics=list(metrics),
                         suggestions=list(suggestions), links=self.links,
                         upload_case_id=str(self.case.pk) if upload and self.case else ''))

    def ask(self, field, text, *, suggestions=(), upload=False):
        self.state['asking'] = field
        self.reply(text, 'Your input', suggestions=suggestions, upload=upload)

    def remember(self, name, value, label, shown):
        self.values[name] = value
        self.titles[name] = label
        self.facts.append((label, display(shown)))
        return value

    def input(self, name):
        if name in self.raw:
            return self.raw.pop(name)
        if self.waiting == name and not self.edited and normal(self.text) not in NEXT | BACK:
            return self.text
        return ''

    def field(self, name, label, prompt, *, max_len=2000, skip=False, parse=None, suggestions=(), upload=False):
        value = self.values.get(name)
        if name not in self.values:
            raw = self.input(name)
            if not raw:
                self.ask(name, prompt, suggestions=suggestions, upload=upload)
            if skip and normal(raw) in SKIP:
                value = None
            elif len(raw) > max_len or '\0' in raw:
                self.ask(name, f'{label} needs plain text of up to {max_len:,} characters. {prompt}')
            elif parse:
                try:
                    value = parse(raw)
                except (ValueError, OverflowError):
                    self.ask(name, prompt, suggestions=suggestions, upload=upload)
            else:
                value = raw
        return self.remember(name, value, label, value if value is not None else 'Not provided')

    def choose(self, name, label, rows, *, prompt='', empty='', auto=True, optional=False, upload=False):
        """rows contain a service key, its visible label and optional aliases."""
        rows = list(rows)
        if optional and rows:
            rows.append((None, 'Skip', 'none', 'no', 'leave blank'))
        if not rows:
            if optional:
                return self.remember(name, None, label, 'None')
            self.ask(name, empty or f'I couldn’t find a current {label.lower()} here. '
                     'Add the missing record, then say “check again”, or choose another project.',
                     suggestions=['Check again', 'Change project', 'Cancel'], upload=upload)
        value = None
        changed = False
        if name in self.values:
            value = next((r for r in rows if r[0] == self.values[name]), None)
            if not value or self.pins.get(name) != digest(value[1]):
                self.clear(name)
                changed, value = True, None
        if not value:
            raw = self.input(name)
            index = ordinal(raw)
            if index is not None and self.waiting == name and not self.edited:
                if index < len(self.offered):
                    expected = self.offered[index]
                    value = next((r for r in rows if [r[0], digest(r[1])] == expected), None)
                    changed = value is None
            elif raw and normal(raw) != 'check again':
                value = match_choice(raw, rows)
            elif len(rows) == 1 and auto and not changed:
                value = rows[0]
        if value:
            self.pins[name] = digest(value[1])
            return self.remember(name, value[0], label, value[1])
        page = 0
        if self.waiting == name and not self.edited:
            page = max(0, min((len(rows)-1)//PAGE, self.page + int(normal(self.text) in NEXT) - int(normal(self.text) in BACK)))
        visible = rows[page*PAGE:(page+1)*PAGE]
        self.state.update(page=page, offered=[[item[0], digest(item[1])] for item in visible])
        text = prompt or f'Which {label.lower()} should I use?'
        if changed:
            text = 'The choices changed. Please select again.\n' + text
        lines = [text] + [f'{i}. {display(item[1])}' for i, item in enumerate(visible, 1)]
        suggestions = [item[1] if len(item[1]) <= 42 and len(set(x[1] for x in visible)) == len(visible)
                       else f'Option {i}' for i, item in enumerate(visible, 1)]
        if len(rows) > (page+1)*PAGE:
            suggestions = suggestions[:4] + ['Show more']
            lines.append('Say “show more” for the next choices.')
        if page:
            suggestions.append('Previous page')
        self.ask(name, '\n'.join(lines), suggestions=suggestions, upload=upload)

    def several(self, name, label, rows, *, limit=50, required=False):
        """A named or numbered set, pinned to the exact options the person saw."""
        rows = list(rows)
        if not rows:
            if required:
                raise Unavailable(f'I couldn’t find a current selection for {label.lower()}.')
            return self.remember(name, [], label, 'None available')
        current = {r[0]: r for r in rows}
        chosen = self.values.get(name)
        if chosen is not None:
            if (any(pk not in current for pk in chosen) or
                    self.pins.get(name) != digest([current[pk][1] for pk in chosen])):
                self.clear(name)
                chosen = None
        if chosen is None:
            raw = self.input(name)
            if raw and normal(raw) in SKIP and not required:
                chosen = []
            elif raw and normal(raw) in ('all', 'all listed', 'everyone') and len(rows) <= min(limit, PAGE):
                pins = [[row[0], digest(row[1])] for row in rows]
                if pins == self.offered:
                    chosen = list(current)
            elif raw:
                selected = []
                for piece in re.split(r'\s*(?:,|;|\n|\band\b)\s*', raw, flags=re.I):
                    index = ordinal(piece)
                    if index is None:
                        row = match_choice(piece, rows)
                    else:
                        row = None
                        if self.waiting == name and index < len(self.offered):
                            shown = self.offered[index]
                            row = next((r for r in rows if [r[0], digest(r[1])] == shown), None)
                    if not row or row[0] in selected:
                        break
                    selected.append(row[0])
                else:
                    if selected and len(selected) <= limit:
                        chosen = selected
        if chosen is None:
            page = 0
            if self.waiting == name:
                page = max(0, min((len(rows)-1)//PAGE, self.page + int(normal(self.text) in NEXT) - int(normal(self.text) in BACK)))
            shown = rows[page*PAGE:(page+1)*PAGE]
            self.state.update(page=page, offered=[[r[0], digest(r[1])] for r in shown])
            lines = [f'{label} · give names or numbers separated by commas.' + ('' if required else ' Say “skip” for none.')]
            lines.extend(f'{i}. {display(item[1])}' for i, item in enumerate(shown, 1))
            suggestions = (['All listed'] if len(rows) <= min(limit, PAGE) else []) + ([] if required else ['Skip'])
            if len(rows) > (page+1)*PAGE:
                suggestions.append('Show more')
            if page:
                suggestions.append('Previous page')
            self.ask(name, '\n'.join(lines), suggestions=suggestions)
        labels = [current[pk][1] for pk in chosen]
        self.pins[name] = digest(labels)
        return self.remember(name, chosen, label, ', '.join(labels) or 'None selected')

    def uploaded(self, name, label, extensions, prompt):
        ids = self.state.get('attachments', [])
        if not ids:
            self.state['upload_waiting'] = True
            self.ask(name, prompt, suggestions=['Cancel'], upload=True)
        files = [attachment(self.actor, self.case, pk) for pk in ids]
        allowed = [u for u in files if PurePath(u.name).suffix.lower() in extensions]
        if not allowed:
            self.state.pop('attachments', None)
            self.state['upload_waiting'] = True
            self.ask(name, prompt, suggestions=['Cancel'], upload=True)
        # The upload turn's caption is not an answer to a file picker. When
        # several files arrive, offer a choice before accepting an ordinal.
        if self.waiting == name and not self.offered:
            self.edited = True
        pk = self.choose(name, label, [(u.pk, u.name) for u in allowed], upload=True)
        upload = next(u for u in allowed if u.pk == pk)
        self.state.setdefault('files', {})[name] = [pk, upload.sha256]
        return upload

    def confirm(self, phrase, facts, effect, *, durable=False, ordinary=False):
        """Never accept a confirmation supplied out of turn, in a file or by a model."""
        code = digest([str(self.conversation.pk), self.state.get('flow'), self.state.get('line'),
                       self.state.get('work_id'), self.state.get('case_id'), phrase, facts,
                       self.state.get('files', {}), self.state.get('reads', []), self.facts])
        allowed = {phrase.casefold(), normal(phrase)}
        if ordinary:
            allowed.update(('confirm', 'yes', 'yes please', 'go ahead', 'yes go ahead', 'start it', 'do it'))
        if (self.waiting == 'confirm' and code == self.confirmation and not self.edited
                and self.text.casefold().rstrip(' !.') in allowed):
            return
        self.state.update(asking='confirm', confirmation=code, durable=durable)
        lines = [effect] + [f'{label} · {value}' for label, value in self.facts]
        if self.confirmation and code != self.confirmation:
            lines.insert(0, 'The details changed. Check this updated proposal before continuing.')
        lines.append(f'Use the confirmation button marked “{phrase}” to continue, or tell me what to change.')
        self.reply('\n'.join(lines), 'Check before I proceed', suggestions=[phrase, 'Cancel'])

    def read(self, fn, *args, query=None):
        """Pin the exact authorised read used to present a select list or review."""
        data = invoke(self.actor, fn, *args, query=query)
        name = fn.__module__.rsplit('.', 1)[-1] + '.' + fn.__name__
        self.state.setdefault('reads', []).append([name, list(args), query, read_pin(data, name)])
        return data


def read_pin(data, name=''):
    # Request timestamps move on each read, while all authorising records remain pinned.
    # Adding a private attachment can change the native upload picker between
    # turns. Chat selects only explicit attachments, pinned separately by SHA.
    volatile = {'as_of'}
    if name == 'commercial.desk':
        volatile.add('owned_files')
    return digest({key: value for key, value in data.items() if key not in volatile})


def cache_read(conversation, key, load):
    """Share only within the current, read-only thread response."""
    cache = getattr(conversation, '_chat_read_cache', None)
    if cache is None:
        return load()
    key = ('line', conversation.actor_id, str(conversation.pk), key)
    if key not in cache:
        cache[key] = load()
    return cache[key]


def current_reads(conversation, state):
    if not state.get('reads'):
        return True
    from apps.core.factory_api import (
        accounting_work, archive_files, assets, bank_payments, bid_assignments, business_units, changes, closure, commercial, delivery, documents, emergency, engagements, escalations, hypercare,
        commercial_decisions, forecasting, intake_sources, invoice_recovery, invoice_stations, issue_communications, issues, leadership_reports, ledger,
        bid_delivery, bid_submission, bid_pricing, bid_requirements, bid_responses, bid_review, commands, received_bids, go_live_replies, meeting_records, minutes, planning, project_operations, project_rates, proposal_discount, schedule_work, sow,
        support_contract, support_replies, weekly_reports, work, work_information, work_proofs, work_tracking,
    )
    from .chat_line_billing import READERS as billing_readers
    # Only listed GET operations, even when decoding an old or damaged turn.
    readers = (accounting_work.detail, archive_files.inventory, assets.detail, bank_payments.detail, bank_payments.options,
               bid_assignments.detail, business_units.detail, business_units.intake_options, forecasting.detail, ledger.detail,
               changes.detail, changes.version, closure.checklist, closure.finance_options, commercial.desk, documents.preview,
               delivery.overview, delivery.go_live, hypercare.detail, hypercare.events,
               bid_submission.detail, bid_delivery.portal, bid_delivery.followup, bid_responses.outcomes,
               bid_pricing.detail, bid_review.detail, commands.bid_pack,
               bid_responses.answers, bid_requirements.clarifications,
               bid_responses.team_inputs, received_bids.receipt, received_bids.document,
               go_live_replies.detail, go_live_replies.decline_options,
               commercial_decisions.detail, invoice_recovery.milestone_proof, invoice_stations.read, project_rates.detail,
               proposal_discount.detail, schedule_work.detail, sow.detail,
               delivery.planning_exit, delivery.release_register, delivery.support_publication, delivery.support_receipt,
               emergency.detail, emergency.followups, emergency.followup_options, engagements.detail, engagements.options,
               escalations.start_options, escalations.detail,
               intake_sources.forecast_selection, intake_sources.options, issues.register, issues.workbook, issues.work_detail, issues.milestone_options, issue_communications.index,
               leadership_reports.options, leadership_reports.detail, minutes.detail, meeting_records.collection, meeting_records.detail, meeting_records.options,
               planning.detail, project_operations.action, project_operations.milestone_options,
               support_contract.read, support_replies.options,
               weekly_reports.detail, work.task, work_information.detail, work_proofs.proofs, work_tracking.tracking,
               work_tracking.delivery_observations, *billing_readers)
    allowed = {fn.__module__.rsplit('.', 1)[-1] + '.' + fn.__name__: fn for fn in readers}
    for name, args, query, pin in state.get('reads', []):
        fn = allowed.get(name)
        if fn is None or fn.operation['method'] != 'GET':
            return False
        now = cache_read(conversation, (name, digest([args, query])),
                         lambda: read_pin(invoke(conversation.actor, fn, *args, query=query), name))
        if now != pin:
            return False
    return True

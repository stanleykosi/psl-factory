"""Chidi's trial balance intake. The model never supplies a source, verdict, file or confirmation."""
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.http import Http404

from apps.core.factory_api import accounting, accounting_work, intake_sources
from apps.core.read_budget import ReadLimit
from apps.documents.contracts import digest
from apps.workflows.factory_accounting import DEFINITION

from . import chat_accounts_review as review
from . import assistant, chat_accounting_intake as intake, chat_accounting_work as work
from . import chat_line_actions as actions
from .chat_line_inputs import project, project_candidates
from .chat_line_tools import (
    Flow, Stop, Unavailable, attachment, cache_read, command_text, invoke, normal, read_pin,
)
from .chat_report_intents import MONTH, dates, today_local
from .chat_types import Reply, link

CANCEL = {'cancel', 'cancel it', 'cancel this', 'cancel request', 'never mind', 'nevermind', 'stop', 'start over'}
WORK = {'progress', 'correct', 'recheck', 'reassess', 'accounts_status'} | {
    'accounts_' + station for station in review.LABEL}
INTAKE = {'upload', 'existing', 'submissions', 'units', 'resume'}
READERS = {fn.__module__.rsplit('.', 1)[-1] + '.' + fn.__name__: fn for fn in (
    accounting.intake_options, accounting.mapping, accounting_work.detail, review.api.detail, intake_sources.options)}
CHECK_ERRORS = (PermissionDenied, ValidationError, Http404, ObjectDoesNotExist, ReadLimit, Unavailable)
# Only labelled answers are taken from a multi-field message. A CSV caption cannot answer a confirmation.
FIELDS = {
    'project': 'project', 'reference': 'reference', 'entity': 'entity', 'period': 'period', 'month': 'period',
    'currency': 'currency', 'accounting basis': 'accounting_basis', 'basis': 'accounting_basis',
    'extracted': 'extracted_at', 'extracted at': 'extracted_at', 'completeness': 'completeness',
    'control total': 'control_total', 'total': 'control_total', 'source proof': 'proof', 'proof': 'proof',
    'extract': 'extract', 'submission': 'receipt', 'receipt': 'receipt', 'units': 'unit', 'unit': 'unit',
    'note': 'note', 'reason': 'note', 'source': 'source_id', 'adjustments': 'adjustment_ids',
}
FIELD = re.compile(r'(?:^|[\n;,]\s*)(' + '|'.join(FIELDS) + r')\s*[:=]\s*', re.I)
MONTH_NAME = r'(?:(?:' + MONTH + r')(?: 20\d\d)?|(?:last|this|previous) month)'
SPOKEN = r'(?:(?:please|can you|could you|would you|chidi) )*'


def export_request(question):
    """Only a request to supply a file may divert an explicit QuickBooks question from the books."""
    return bool(re.fullmatch(SPOKEN + r'(?:load|upload|import|attach|submit) (?:my |our |the |this |a )?'
                             r'(?:quick ?books|qbo) (?:trial balance )?(?:export|csv)(?: file)?(?: please)?',
                             normal(command_text(question))))


def _source_request(q):
    if re.fullmatch(SPOKEN + r'(?:here (?:s|is)|i (?:have|ve got)|i am sending) (?:my |our |the |a )?'
                    r'(?:' + MONTH_NAME + r' )?trial balance(?: (?:file|export|csv))?', q):
        return 'upload'
    if re.fullmatch(SPOKEN + r'(?:line up|align|match) (?:my |our |the |this )?(?:' + MONTH_NAME +
                    r' )?trial balance (?:to|with|against) (?:the |our )?(?:accounts? )?workbook', q):
        return 'map'
    return ''


def _intent(question, prior):
    if station := review.intent(question, prior):
        return station
    q = normal(command_text(question))
    if prior.get('asking') == 'extract' and prior.get('attachments'):
        return 'answer'
    if prior.get('asking') and (q in CANCEL or q.startswith('confirm ') or q == 'no' or FIELD.match(question)):
        return 'answer'
    if export_request(question):
        return 'upload'
    if re.search(r'\b(?:quick ?books?|qbo|intuit)\b', q):
        return ''
    if request := _source_request(q):
        return request
    if re.fullmatch(SPOKEN + r'(?:is (?:the|this|my) trial balance (?:complete|ready|valid)|'
                    r'check (?:the|this|my) trial balance (?:submission|for gaps|for completeness))', q):
        return 'receipt' if prior.get('receipt_id') else 'submissions'
    if re.fullmatch(SPOKEN + r'(?:(?:which|what) accounts (?:are not |aren t |are still not |are un)mapped|'
                    r'(?:show|list)(?: me)? (?:the |all )?unmapped accounts)(?: for work \d+)?', q):
        return 'unmapped'
    if prior.get('mapping_id') and q in ('why does this line show 0', 'why does this line show zero',
                                          'are any amounts missing', 'which amounts are missing'):
        return 'amounts'
    if prior.get('work_id') and not prior.get('asking'):
        if q in ('check progress', 'what s next', 'what is next', 'check again', 'show progress'):
            return 'progress'
        if q in ('recheck reviewers', 'check the reviewers', 'find a reviewer'):
            return 'recheck'
        if q in ('reassess', 'reassess it', 'reassess this source'):
            return 'reassess'
    if prior.get('receipt_id'):
        if q in ('confirm units', 'declare units'):
            return 'units'
        if q in ('resume', 'resume it', 'resume this submission'):
            return 'resume'
        if q in ('what s missing', 'what is missing', 'check again', 'check submission'):
            return 'receipt'
    if re.search(r'\b(?:corrected|returned|revised) (?:accounting |trial balance )?(?:extract|file|csv|trial balance)\b', q):
        return 'correct'
    if re.search(r'\b(?:confirm|declare|verify) (?:the )?(?:accounting|source|trial balance) units?\b', q):
        return 'units'
    if re.search(r'\b(?:accounting|trial balance|intake) (?:submissions?|receipts?|holds?|imports?)\b', q):
        return 'resume' if re.search(r'\b(?:resume|retry|continue|recheck)\b', q) else 'submissions'
    if re.search(r'\b(?:recheck|refresh|check again)\b.*\b(?:accounting|accounts|trial balance) reviewers?\b', q):
        return 'recheck'
    if re.search(r'\breassess\b.*\b(?:accounts?|accounting|trial balance)\b', q):
        return 'reassess'
    if re.search(r'\b(?:check|track|show|open|status)\b.*\b(?:accounting work|accounting run|accounting progress)\b', q):
        return 'progress'
    if re.search(r'\bmap\b.*\b(?:reviewed source|accounting source|trial balance)\b|\bprepare (?:an? )?accounting mapping\b', q):
        return 'map'
    if re.search(r'\b(?:trial balance|accounting extract|accounting intake)\b', q):
        if re.search(r'\b(?:saved|existing|recorded|supplied)\b', q):
            return 'existing'
        if re.search(r'\b(?:upload|attach|use|submit|send|start|import|supply|add|load|record|resubmit|intake)\b', q):
            return 'upload'
        if re.search(r'\b(?:resume|continue|retry)\b', q):
            return 'resume'
        return ''
    if prior.get('asking') and not re.search(
            r'\b(?:dashboard|invoices?|payments?|management accounts?|generate|reports?|approve|reject|what can i start)\b', q):
        return 'answer'
    return ''


def matches(conversation, question, previous=None):
    return conversation.persona == 'chidi' and bool(_intent(question, previous or {}))


def needs_worker(conversation, question, state, *, hint=None):
    # Private object storage must be read outside the conversation reservation transaction.
    return bool(state.get('durable') and normal(question) not in CANCEL)


def _form(conversation, question, previous, key):
    action = _intent(question, previous)
    if action == 'answer':
        state = previous
    else:
        state = dict(flow='accounting', line=DEFINITION, action='submissions' if action == 'receipt' else action)
        if action in ('unmapped', 'amounts'):
            work_id = actions.work_ref(question)
            if not work_id and previous.get('mapping_id') and previous.get('case_id'):
                state.update(case_id=previous['case_id'], mapping_id=previous['mapping_id'])
            if work_id or previous.get('work_id'):
                state['work_id'] = work_id or previous['work_id']
        elif action in WORK:
            state['work_id'] = actions.work_ref(question) or previous.get('work_id')
        elif previous.get('case_id'):
            state['case_id'] = previous['case_id']
        if action in ('upload', 'map') and _source_request(normal(command_text(question))):
            periods = dates(normal(command_text(question)), today_local(), 'accounts')
            if len(periods) == 1:
                state['requested_period'] = periods[0][0]
    f = Flow(conversation, '', state, str(key))
    f.text = question.strip()
    if state['action'].startswith('accounts_'):
        return f
    fields = list(FIELD.finditer(f.text))
    for index, match in enumerate(fields):
        name = FIELDS[match[1].lower()]
        end = fields[index + 1].start() if index + 1 < len(fields) else len(f.text)
        f.clear(name)
        f.raw[name] = f.text[match.end():end].strip()
        f.edited = True
    if action in ('resume', 'units', 'submissions', 'receipt'):
        target = re.search(r'\b(?:submission|receipt)\s*(?:number|#)?\s*([1-9][0-9]{0,18})\b', command_text(question), re.I)
        if target:
            f.raw['receipt'] = 'Submission ' + target[1]
        elif action != 'submissions' and previous.get('receipt_id'):
            f.raw.setdefault('receipt', 'Submission ' + str(previous['receipt_id']))
    if action == 'map' and previous.get('source_id'):
        f.raw.setdefault('source_id', 'Source ' + str(previous['source_id']))
    if action == 'upload' and state.get('requested_period'):
        f.raw.setdefault('period', state['requested_period'])
    return f


def _run(f):
    action = f.state['action']
    if action in ('unmapped', 'amounts'):
        return work.mapping_checks(f)
    if action.startswith('accounts_'):
        return review.handle(f, actions.select(f))
    if action in WORK:
        return work.manage(f)
    if action == 'map':
        f.title = 'Reviewed source'
        project(f, DEFINITION)
        return work.mapping(f)
    f.title = 'Trial balance'
    project(f, DEFINITION, rows=intake.projects(f.conversation))
    f.links = [link('Open accounting intake', f'/projects/{f.case.pk}/accounts')]
    options = f.read(accounting.intake_options, str(f.case.pk))
    if action in ('upload', 'existing'):
        return intake.submit(f, options)
    return intake.submission(f, options)


def handle(conversation, question, previous, key, *, hint=None):
    prior = previous or {}
    if not matches(conversation, question, prior):
        return None
    if normal(question) in CANCEL or prior.get('asking') == 'confirm' and normal(question) == 'no':
        return Reply('I’ve set this request aside. Any existing submissions stay in your history.',
                     kind='lines', status='Cancelled')
    try:
        assistant.check(conversation.actor, conversation)
        result = _run(_form(conversation, question, prior, key))
    except Stop as stop:
        result = stop.args[0]
    except (PermissionDenied, Http404, ObjectDoesNotExist):
        result = Reply('I can’t open that accounting record with your current Finance access. '
                       'Check the project and your assignment.', status='Access required')
    except Unavailable as exc:
        result = Reply(exc.message, status='On hold', suggestions=[intake.LIST, intake.UPLOAD])
    except (ValidationError, ReadLimit, OSError):
        result = Reply('I couldn’t verify the current source and submission. Check your submissions before retrying.',
                       status='Check the source', suggestions=[intake.LIST])
    result.kind = 'lines'
    return result


def _reads(conversation, state):
    for name, args, query, pin in state.get('reads', []):
        fn = READERS.get(name)
        if not fn or fn.operation['method'] != 'GET':
            return False
        if fn in (accounting_work.detail, review.api.detail):
            if args != [state.get('work_id')]:
                return False
        elif args[0] != state.get('case_id'):
            return False
        actual = cache_read(conversation, (name, digest([args, query])),
                            lambda: read_pin(invoke(conversation.actor, fn, *args, query=query)))
        if actual != pin:
            return False
    return True


def current(conversation, state):
    """Recheck access on history, and the exact native records before replaying a proposed write."""
    actor = conversation.actor
    if conversation.persona != 'chidi' or not actor.is_active:
        return False
    try:
        cache_read(conversation, 'conversation', lambda: assistant.check(actor, conversation) or True)
        if not state:
            return True
        action = state['action']
        if state.get('flow') != 'accounting' or state.get('line') != DEFINITION:
            return False
        case_id = state.get('case_id')
        mapping_read = action in ('unmapped', 'amounts')
        if action in WORK or mapping_read and (state.get('work_id') or not state.get('mapping_id')):
            if not actions.current(conversation, state):
                return False
            case = actions.bound(conversation, state['work_id']).case if state.get('work_id') else None
        elif action in INTAKE or action == 'map' or mapping_read:
            keys = [case_id] if case_id else state.get('option_cases', [])
            mapping = action == 'map' or mapping_read

            def read_cases():
                rows = project_candidates(conversation, DEFINITION) if mapping else intake.projects(conversation)
                return list(rows.filter(pk__in=keys))

            rows = cache_read(conversation, ('accounts', mapping, tuple(keys)), read_cases)
            if not rows or len(rows) != len(keys):
                return False
            case = rows[0] if case_id else None
        else:
            return False
        if not case:
            return not state.get('attachments') and bool(state.get('option_cases') or state.get('option_works'))
        if state.get('attachments'):
            [pk] = state['attachments']
            if state.get('files', {}).get('extract') != [pk, attachment(actor, case, pk).sha256]:
                return False
        if state.get('receipt_id') and not cache_read(conversation, ('receipt', case_id, state['receipt_id']),
                lambda: intake.own_receipt(actor, case, state['receipt_id'])):
            return False
        return _reads(conversation, state)
    except CHECK_ERRORS + (KeyError, IndexError, TypeError, ValueError):
        return False

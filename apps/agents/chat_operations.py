"""Bridge a saved staff turn to a bounded operation, without granting a model command authority."""
from contextvars import ContextVar
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import PurePath
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from apps.core.read_budget import ReadLimit
from apps.documents.contracts import digest
from apps.identity.factory_access import role_managed
from apps.identity.services import require
from .assistant_models import AssistantTurn
from .chat_types import Reply

PROGRESS = {
    'scenarios': 'Checking forecast scenarios',
    'contract_terms': 'Checking contract terms',
    'adjustments': 'Checking reporting adjustments',
    'restatements': 'Checking restatements',
    'forecast_publication': 'Checking forecast reports',
    'hr_disclosures': 'Checking HR handoffs',
    'allocations': 'Checking staff costs',
    'performance': 'Checking BU performance',
    'progress': 'Checking progress handoffs',
    'finance_index': 'Checking Finance records',
    'budget': 'Checking budget versions',
    'usage': 'Checking usage evidence',
    'station_records': 'Checking Finance stations',
    'forecast_actuals': 'Checking forecast actuals',
    'stations': 'Checking Finance stations',
    'processes': 'Checking handoffs', 'accounting': 'Checking the accounting source',
    'register': 'Checking issued invoices', 'ledger_sales': 'Checking posted sales',
    'books': 'Reading QuickBooks', 'lines': 'Checking the current step', 'documents': 'Checking attached document',
    'migration': 'Preparing project migration', 'ops': 'Running Ops diagnostics',
    'reports': 'Checking report inputs', 'briefing': 'Checking your work', 'guidance': 'Thinking it through',
}
CHECK_ERRORS = (PermissionDenied, ValidationError, ObjectDoesNotExist, Http404, ReadLimit)


def _tool(name):
    if name == 'scenarios':
        from . import chat_scenarios
        return chat_scenarios
    if name == 'contract_terms':
        from . import chat_contract_terms
        return chat_contract_terms
    if name == 'adjustments':
        from . import chat_finance_adjustments
        return chat_finance_adjustments
    if name == 'restatements':
        from . import chat_restatements
        return chat_restatements
    if name == 'forecast_publication':
        from . import chat_forecast_publication
        return chat_forecast_publication
    if name == 'hr_disclosures':
        from . import chat_hr_disclosures
        return chat_hr_disclosures
    if name == 'allocations':
        from . import chat_allocations
        return chat_allocations
    if name == 'performance':
        from . import chat_performance
        return chat_performance
    if name == 'progress':
        from . import chat_progress
        return chat_progress
    if name == 'finance_index':
        from . import chat_finance_index
        return chat_finance_index
    if name == 'budget':
        from . import chat_budget
        return chat_budget
    if name == 'usage':
        from . import chat_usage
        return chat_usage
    if name == 'station_records':
        from . import chat_station_records
        return chat_station_records
    if name == 'forecast_actuals':
        from . import chat_forecast_actuals
        return chat_forecast_actuals
    if name == 'stations':
        from . import chat_finance_stations
        return chat_finance_stations
    if name == 'ledger_sales':
        from . import chat_ledger_sales
        return chat_ledger_sales
    if name == 'register':
        from . import chat_report_register
        return chat_report_register
    if name == 'accounting':
        from . import chat_accounting
        return chat_accounting
    if name == 'processes':
        from . import chat_processes
        return chat_processes
    if name == 'guidance':
        from . import chat_guidance
        return chat_guidance
    if name == 'books':
        from . import chat_books
        return chat_books
    if name == 'reports':
        from . import chat_reports
        return chat_reports
    if name == 'lines':
        from . import chat_lines
        return chat_lines
    if name == 'documents':
        from . import chat_doc_intake
        return chat_doc_intake
    if name == 'migration':
        from . import chat_project_migration
        return chat_project_migration
    if name == 'ops':
        from . import chat_ops
        return chat_ops
    if name == 'briefing':
        from . import chat_briefing
        return chat_briefing
    raise ValidationError('Choose an available assistant tool.')


def _scope(conversation):
    return conversation.persona in ('chidi', 'tola', 'ops') and role_managed(conversation.actor)


def greeting(conversation):
    from .chat_briefing import first_name
    name = first_name(conversation.actor)
    return 'Hello' + (', ' + name if name else '') + '. ' + {
        'chidi': 'What would you like to check in Finance?',
        'tola': 'Which project or decision should we work on?',
        'zainab': 'How can I help with your HR work?',
        'ops': 'What system health check, audit log, or permission issue should we investigate?',
    }[conversation.persona]


def starters(conversation):
    if not _scope(conversation):
        return []
    if conversation.persona == 'ops':
        return ['Check system health', 'Show recent audit log', 'Show stuck or held work', 'Audit organisation policies']
    extra = ['Generate a report', 'What can you see in QuickBooks?'] if conversation.persona == 'chidi' else [
        'Log an issue', 'Start a weekly client report']
    return ['What do I have left to do?', *extra, 'What can I start?']


FINANCE_FORMS = (
    'station_records',
    'usage', 'budget', 'finance_index', 'progress', 'performance', 'allocations', 'hr_disclosures', 'forecast_publication',
    'restatements', 'forecast_actuals', 'scenarios', 'contract_terms', 'adjustments',
)


def _route(conversation, question, active, state, files):
    from . import chat_assignments, chat_briefing, chat_books, chat_doc_intake, chat_guidance, chat_lines, chat_ops, chat_processes, chat_project_migration, chat_reports
    q = question.casefold().strip()
    if conversation.persona == 'ops':
        if not files and active == 'ops' and chat_ops.matches(question, state):
            return 'ops'
        return ''
    if files:
        if active in ('reports', 'lines', 'accounting', 'ledger_sales', 'scenarios', 'budget', 'usage'):
            return active
        return 'documents'
    if active == 'migration' and chat_project_migration.matches(question, state):
        return 'migration'
    if active == 'documents' and chat_doc_intake.matches(question, state):
        return 'documents'
    if active in ('guidance', 'books') and state.get('uploaded_docs') and chat_doc_intake.matches(question, state):
        return 'documents'
    # A human's review note can itself mention invoices or payments. Keep it inside
    # the scoped form and out of free-form retrieval until confirmation.
    if conversation.persona == 'chidi':
        from . import chat_accounts_review
        if chat_accounts_review.intent(question, state if active == 'accounting' else {}):
            return 'accounting'
    if active == 'lines' and state.get('asking') == 'note' and state.get('flow') == 'action':
        return 'lines'
    if q in ('cancel', 'never mind') and active in FINANCE_FORMS and (not state or active == 'finance_index'):
        # Dismiss the last view, even after a permission or evidence hold.
        return 'processes'
    if conversation.persona == 'chidi' and _tool('stations').matches(question, state if active == 'stations' else {}):
        return 'stations'
    if conversation.persona == 'tola' and _tool('progress').matches(
            question, state if active == 'progress' else {}):
        return 'progress'
    if conversation.persona == 'chidi':
        for tool in FINANCE_FORMS:
            if _tool(tool).matches(question, state if active == tool else {}):
                return tool
    if chat_lines.pasted.match(conversation, question):
        return 'lines'
    if chat_assignments.matches(question, state if active == 'briefing' else {}):
        return 'briefing'
    if conversation.persona == 'chidi':
        from . import chat_ledger_sales, chat_report_ledger, chat_report_register, chat_service_activity
        if (chat_reports.pack.matches(question, state if active == 'reports' else {})
                or chat_reports.corrections.command(question, state if active == 'reports' else {})
                or chat_reports.template_check.matches(question, state if active == 'reports' else {})):
            return 'reports'
        if active == 'ledger_sales' and _sales_return(question):
            return 'reports'
        if chat_ledger_sales.matches(conversation, question, state if active == 'ledger_sales' else {}):
            return 'ledger_sales'
        if chat_report_register.matches(conversation, question, state if active == 'register' else {}):
            return 'register'
        if active == 'register' and _register_return(question):
            return 'reports'
        if (chat_reports.language.briefing(question, state if active == 'reports' else {})
                or chat_reports.language.books_readiness(question)):
            return 'reports'
        if active == 'reports' and chat_reports.sources_guide.matches(question, state):
            return 'reports'
        if chat_report_ledger.matches(question, state if active == 'reports' else {}):
            return 'reports'
        if chat_service_activity.command(question):
            return 'lines'
        if active == 'lines' and _report_recheck(q, state):
            return 'reports'
    if chat_processes.line_request(conversation, question):
        return 'lines'
    if chat_processes.matches(conversation, question, state if active == 'processes' else {}):
        return 'processes'
    if conversation.persona == 'chidi':
        from . import chat_accounting
        if chat_accounting.export_request(question):
            return 'accounting'
        if chat_lines.finance_request(conversation, question, state if active == 'lines' else {}):
            return 'lines'
    if (active == 'books' and state.get('reports') and chat_books.has(chat_books.ADVICE, q)
            and not re.search(r'\b(?:dashboard|tasks?|assignments?|start|approv\w*|projects?|generate|prepare|send|pay)\b', q)
            and re.search(r'\b(?:these|those|that|this|balances?|numbers?|check|suggest|recommend|stands? out|risks?|red flags?)\b', q)):
        return 'books'
    if chat_briefing.matches(conversation, question, state if active == 'briefing' else {}):
        return 'briefing'
    if chat_lines.intent(conversation, question, {}) == 'browse':
        return 'lines'
    # New explicit requests can change topics. A bare confirmation can only use the last turn.
    books = conversation.persona == 'chidi' and re.search(r'\b(?:quick[\s-]*books?(?: online)?|qbo|intuit)\b', q)
    template = re.search(r'\b(?:management accounts?|business.units?|cash (?:flow )?forecast|'
                         r'(?:generate|prepare|draft|create|build|make|produce|run) (?:a |the |my |our )?'
                         r'(?:finance |financial |receivables? |monthly )?report)\b', q)
    if (conversation.persona == 'chidi' and not template
            and chat_books.questions.direct(chat_books.text(question), state if active == 'books' else {})
            and not (active == 'reports' and chat_reports.references_books(question, state))):
        return 'books'
    if books and not template and not (active == 'reports' and (
            chat_reports.references_books(question, state) or re.search(r'go ahead|anyway|proceed', q))):
        return 'books'
    if conversation.persona == 'chidi' and not books and not template:
        from . import chat_accounting
        if chat_accounting.matches(conversation, question, state if active == 'accounting' else {}):
            return 'accounting'
    if conversation.persona == 'chidi' and not books and active != 'lines':
        from . import chat_line_billing
        from .chat_line_tools import normal
        if chat_line_billing.command(normal(re.split(r'[;\n]', question, maxsplit=1)[0])):
            return 'lines'
    if chat_guidance.matches(question, follow_up=active == 'guidance') and not template:
        return 'guidance'
    if active == 'reports' and chat_reports.matches(conversation, question, state) and not (
            re.search(r'\b(?:start|prepare|record|review|log)\b.*\b(?:invoice|payment|scenario|line)\b', q)):
        return 'reports'
    if active == 'lines' and chat_lines.matches(conversation, question, state):
        return 'lines'
    if template and chat_reports.matches(conversation, question):
        return 'reports'
    if active == 'books' and chat_books.matches(conversation, question, state) and not re.search(
            r'\b(?:generate|prepare|draft|create|approve|send|record|log|start|report inputs|latest reports)\b', q):
        return 'books'
    if chat_lines.matches(conversation, question):
        return 'lines'
    if chat_reports.matches(conversation, question):
        return 'reports'
    if chat_books.matches(conversation, question):
        return 'books'
    return ''


def _file_scope(conversation, operation, ids, *, freeform=False):
    from .models import CaseUpload
    from .upload_views import file_workspaces

    if not ids:
        return
    target = (operation.get('result') or {}).get('upload_case_id')
    if not target and freeform:
        target = str(conversation.case_id)
    if (not target or type(ids) is not list or not 0 < len(ids) <= 3 or
            any(type(pk) is not int or pk < 1 for pk in ids) or len(set(ids)) != len(ids)):
        raise ValidationError('Choose the files requested by the current step.')
    case = file_workspaces(conversation.actor).filter(pk=target, tenant=conversation.case.tenant,
                                                      synthetic=conversation.case.synthetic).first()
    if case is None or (conversation.scope == 'project' and case.pk != conversation.case_id):
        raise PermissionDenied
    require(conversation.actor, case, 'evidence.add')
    uploads = CaseUpload.objects.filter(pk__in=ids, actor_id=conversation.actor_id, case=case)
    if len(uploads) != len(ids) or any(PurePath(u.name).suffix.lower() not in {
            '.pdf', '.docx', '.xlsx', '.csv', '.txt'} or not 0 < u.size <= 5 * 1024 * 1024 for u in uploads):
        raise ValidationError('Use a private PDF, Word, Excel, text or CSV file from this workspace, up to 5 MiB each.')


def _last(conversation, before=None):
    recent = conversation.turns.all()
    if isinstance(before, AssistantTurn):
        before = (before.created_at, before.pk)
    if isinstance(before, tuple):
        at, pk = before
        recent = recent.filter(Q(created_at__lt=at) | Q(created_at=at, pk__lt=pk))
    elif before is not None:
        recent = recent.filter(created_at__lt=before)
    return recent.only('pk', 'created_at', 'status', 'operation').order_by('-created_at', '-pk').first()


def _report_recheck(question, state):
    return (state.get('flow') == 'service_activity' and state.get('report_context') and
            question.casefold().strip().rstrip('.!?') == 'check report inputs again')


def _register_return(question):
    if question.casefold().strip().rstrip('.!?') == 'prepare a corrected draft':
        return True
    if re.search(r'\b(?:quick\s*books?|qbo)\b', question, re.I):
        return False
    return re.match(r'^(?:please )?(?:check|recheck|show|review) (?:the )?(?:accounts? )?receivables?\b',
                    question.strip(), re.I)


def _sales_return(question):
    from .chat_report_intents import text
    from .chat_report_ledger import OPEN, RECHECK, REFRESH
    from .chat_template_check import matches
    return (text(question) in (text(OPEN), text(RECHECK), text(REFRESH), 'prepare a corrected draft',
                               'recheck signed sources') or matches(question))


def _report_handoff(conversation, prior, name, question):
    """Carry only a verified period and scope between the native Finance tools."""
    if conversation.persona != 'chidi':
        return {}
    source = prior.get('tool')
    before = prior.get('state') or {}
    if (source == 'reports' and name == 'ledger_sales'
            or source == 'ledger_sales' and name == 'reports' and _sales_return(question)):
        from .chat_report_book import interim
        if (before.get('kind') not in ('accounts', 'units') or not before.get('period') or not before.get('case_id')
                or interim(before['kind'], before.get('cutoff'))):
            return {}
        if source == 'reports' and before.get('stage') not in (
                'gaps', 'preview', 'ready', 'waiting', 'edition', 'ledger', 'template_match'):
            return {}
        if not _tool(source).current(conversation, before):
            raise ValidationError('The sales records changed. Check the latest reading first.')
        return {k: before[k] for k in ('case_id', 'period', 'kind')}
    if source == 'reports' and name == 'register':
        from .chat_report_book import interim
        if (before.get('kind') != 'receivables' or not before.get('period') or not before.get('case_id')
                or before.get('stage') not in ('gaps', 'preview', 'ready', 'waiting', 'edition')
                or interim('receivables', before.get('cutoff'))):
            return {}
        if not _tool(source).current(conversation, before):
            raise ValidationError('Recheck receivables before choosing invoices.')
        return {k: before[k] for k in ('case_id', 'period')}
    if source == 'register' and name == 'reports' and _register_return(question):
        if before.get('case_id') and before.get('period'):
            if not _tool(source).current(conversation, before):
                raise ValidationError('Check the current invoice list before returning to receivables.')
            return dict(kind='receivables', period=before['period'], case_id=before['case_id'])
        return {}
    if source == 'books' and name == 'reports':
        from .chat_report_intents import briefing
        from .chat_template_check import matches
        if not (before.get('pin') and before.get('reports') and (briefing(question, {}) or matches(question))):
            return {}
        start, end = before.get('start', ''), before.get('end', '')
        if not start.endswith('-01') or start[:7] != end[:7] or not _tool('books').current(conversation, before):
            return {}
        from .chat_books import period_bounds
        from .chat_reports import _home
        # A company observation can select a month, never stand in for an approved template input.
        selection = {'period': start[:7], 'case_id': _home(conversation)}
        if end != period_bounds(start[:7])[1]:
            selection.update(cutoff=end, day_explicit=True)
        return selection
    if source == 'reports' and name == 'lines':
        from . import chat_service_activity
        if (before.get('stage') not in ('gaps', 'preview', 'waiting') or
                before.get('kind') not in ('accounts', 'units') or not chat_service_activity.command(question)):
            return {}
        context = before
    elif source == 'lines' and name == 'reports' and _report_recheck(question, before):
        context = before['report_context']
    else:
        return {}
    if not _tool(source).current(conversation, before):
        raise ValidationError('The underlying records or your access changed. Check the report again.')
    selection = {k: context[k] for k in ('kind', 'period', 'case_id', 'cutoff') if k in context}
    if source == 'reports':
        if 'input_pin' in context:
            selection['input_pin'] = context['input_pin']
        return {'service_report': selection}
    return selection


def _state(conversation, last, name, files, question='', *, reviewed=False):
    prior = (last.operation or {}) if last and last.status == 'answered' else {}
    if (not files and name == prior.get('tool') and name in ('stations', 'station_records')
            and question.strip().lower().rstrip('?.') in ('check progress', 'cancel')):
        # The station reauthorizes the read after a handoff changes its revision.
        return deepcopy(prior.get('state') or {})
    if name in ('stations', *FINANCE_FORMS) and _tool(name).matches(question, {}):
        return {}
    if (not files and name == prior.get('tool') == 'lines'
            and _tool(name).independent_menu(conversation, question, prior.get('state') or {})):
        return {}
    if not files and name != prior.get('tool'):
        if name == 'documents' and prior.get('tool') in ('guidance', 'books') and (prior.get('state') or {}).get('uploaded_docs'):
            return {'uploaded_docs': deepcopy(prior['state']['uploaded_docs'])}
        return _report_handoff(conversation, prior, name, question)
    if name != prior.get('tool'):
        prior = {}
    state = deepcopy(prior.get('state') or {})
    # An edit may reuse form values but never the previous authorisation to commit.
    if not reviewed and state.get('asking') == 'confirm':
        state.pop('confirmation', None)
    # File IDs come from private, actor-owned uploads and are never provider arguments.
    if files:
        _file_scope(conversation, prior, files, freeform=name in ('guidance', 'documents'))
        state['attachments'] = files
    # These handlers re-read and compare their own pins inside the action transaction.
    if (state and name not in ('briefing', 'forecast_actuals', 'contract_terms')
            and not _tool(name).current(conversation, prior.get('state') or {})):
        # Reopen from the new request, without reusing a stale month, selection or scope.
        if name in ('register', 'ledger_sales') and not files and _tool(name).matches(conversation, question):
            return {}
        if name == 'reports' and not files and (
                _tool(name).pack.matches(question, {}) or _tool(name).corrections.command(question, {})
                or _tool(name).template_check.matches(question)):
            # Only a new read-only proposal. It must choose scope again and cannot reuse a confirmation.
            return {}
        # A changed source cannot validate an old command, even if the actor says "confirm".
        raise ValidationError('The source or your access changed. Ask for a fresh reading before continuing.')
    return state


def _reply_data(turn, reply, name):
    now = timezone.now()
    if not isinstance(reply, Reply) or not reply.answer.strip():
        raise ValidationError('I couldn’t verify that result. Please check the current record.')
    operation = {'tool': name, 'state': reply.state, 'files': (turn.operation or {}).get('files', []),
                 'result': reply.display(name, now.isoformat())}
    disclosure = (turn.operation or {}).get('disclosure', 'restricted')
    if name not in ('guidance', 'books', 'briefing', 'reports', 'lines') or reply.status == 'Interrupted':
        disclosure = 'restricted'
    operation['disclosure'] = disclosure
    if (turn.operation or {}).get('effect'):
        operation['effect'] = turn.operation['effect']
    if reply.work_id:
        operation['work'] = reply.work_id
    data = json.loads(json.dumps(dict(operation=operation, sources=reply.sources), cls=DjangoJSONEncoder, allow_nan=False))
    return dict(**data, status='answered', answer=reply.answer, context_hash=digest(data),
                started_work_id=reply.work_id, next_work=reply.next_work or '', finished_at=now)


def _record(turn, reply, name, claim):
    from .assistant import record_answer
    # An invoice readiness question can lead to a native preparation proposal.
    # Only the existing line service can recheck it and accept the next confirmation.
    if (name == 'briefing' and turn.conversation.persona == 'chidi' and reply.state.get('invoice_ready')
            and reply.state.get('flow') == 'start' and reply.state.get('asking') == 'confirm'
            and reply.state.get('line') == 'pmo-finance/v1'):
        name = 'lines'
    values = _reply_data(turn, reply, name)
    return record_answer(turn, claim, values, tool=name, work=reply.work_id)


def _changed():
    return Reply('The record or your access changed since my last check. I haven’t repeated the request. '
                 'Ask me to check the current version before continuing.', status='Check again',
                 suggestions=['What do I have left to do?', 'What can I start?'])


_SWITCH_PREFIX = re.compile(
    r'^(?:(?:actually|wait|hold on|sorry|hey|tola|chidi|please)[,\s—–-]*)*'
    r'(?:(?:cancel|drop|pause|stop|forget|discard|leave)\s+(?:that|this|it|the\s+(?:draft|bid|form|request))|'
    r'never\s*mind|scratch\s+that)'
    r'(?:[\s,;—–-]+(?:and\s+)?(?:(?:let(?:\'s|’s| us)\s+)?(?:switch(?:\s+focus)?(?:\s+to)?|move\s+on(?:\s+to)?|go\s+to|focus\s+on|instead[,:\s]*)\s*)?)?'
    r'(.*)$',
    re.I | re.S,
)
_PURE_SWITCH = re.compile(
    r'^(?:(?:actually|wait|hold on|please)[,\s—–-]*)*'
    r'(?:let(?:\'s|’s| us)\s+)?(?:switch\s+focus\s+to|change\s+focus\s+to)\s+(.+)$',
    re.I | re.S,
)


def _switch_focus(question):
    """Extract a new request when the user cancels or switches focus away from an open form in one sentence."""
    text = question.strip()
    match = _SWITCH_PREFIX.match(text) or _PURE_SWITCH.match(text)
    if not match:
        return ''
    tail = match.group(1).strip(' ,;—–-')
    return tail if len(tail) >= 3 else ''


_REVIEW = re.compile(r'(.+) \[review ([a-f0-9]{24})\]', re.S)


def _proposal_action(op):
    """Only server-produced decision cards can issue a review reference."""
    state, result = op.get('state', {}), op.get('result', {})
    choices = result.get('suggestions', [])
    if not choices:
        return ''
    if (any(state.get(k) == 'confirm' for k in ('asking', 'stage', 'step'))
            or result.get('status') in ('Your confirmation', 'Awaiting your confirmation', 'Review action')
            or state.get('stage') == 'signed_proposal'
            or (op.get('tool') == 'register' and choices[0].startswith('I checked '))
            or choices[0].startswith('Confirm ')):
        return choices[0]
    return ''


def review_command(turn):
    """The latest turn ID is the thread revision. Bind its saved facts, preview and exact command."""
    action = _proposal_action(turn.operation or {})
    if not action or turn.status != 'answered':
        return ''
    payload = digest([str(turn.conversation_id), str(turn.pk), turn.context_hash, turn.answer, action])
    code = salted_hmac('assistant.review.v1', payload, algorithm='sha256').hexdigest()[:24]
    return f'{action} [review {code}]'


def _reviewed(last, question, files):
    op = (last.operation or {}) if last and last.status == 'answered' else {}
    action = _proposal_action(op)
    if _REVIEW.fullmatch(question):
        if (action and not files and constant_time_compare(question, review_command(last))
                and digest(dict(operation=op, sources=last.sources)) == last.context_hash):
            return action
        raise ValidationError('STALE_VERSION: Review the current proposal before confirming.')
    # The native forms accept additional spellings. Reject every one, including
    # aliases on historical cards that never offered a review command.
    name = op.get('tool')
    if (name in ('documents', 'migration', 'ops') and op.get('state', {}).get('stage') == 'confirm'
            and _tool(name)._CONFIRM_RE.fullmatch(question.strip().rstrip('.!?'))):
        raise ValidationError('STALE_VERSION: Use the confirmation button on the current proposal.')
    if action:
        from .chat_line_tools import normal
        q = normal(question)
        if (q == normal(action) or q.startswith('confirm ')
                or q in ('confirm', 'yes', 'yes please', 'go ahead', 'yes go ahead', 'start it', 'do it')):
            raise ValidationError('STALE_VERSION: Use the confirmation button on the current proposal.')
    return ''


def reserve(conversation, key, question, files):
    """Called with the conversation already locked. A short direct request commits once with its turn."""
    last = _last(conversation)
    reviewed = _reviewed(last, question, files)
    previous = (last.operation or {}) if last and last.status == 'answered' else {}
    active = previous.get('tool', '')
    switched = ''
    if not files and active in ('lines', 'processes'):
        switched = _switch_focus(question)
        if switched:
            previous, active, last = {}, '', None
    # Exact process shortcuts may open a fresh form, never carry approval or field values.
    route_q = reviewed or switched or question
    intake = '' if files else _tool('processes').source_intake(conversation, route_q)
    if intake or (not files and conversation.persona == 'chidi'
                  and re.fullmatch(r'(?:start|run|open|launch|begin) f[0-9]{2}', route_q.strip(), re.I)):
        previous, active, last = {}, '', None
    follow_up = (_tool('briefing').follow_up(route_q, previous.get('state', {}))
                 if active == 'briefing' and not files else '')
    name = 'reports' if follow_up else _route(conversation, intake or route_q, active, previous.get('state', {}), files)
    from . import chat_dialogue
    deliberate = False
    if files and name == 'documents' and chat_dialogue.enabled(conversation):
        name, deliberate = 'guidance', True
    if not files and not intake and not follow_up and chat_dialogue.enabled(conversation):
        # Keep private forms and explicit commands on their native path. A subject mentioned in
        # prose (especially a draft) does not establish an intent to open a billing action.
        offered = route_q in previous.get('result', {}).get('suggestions', [])
        if not offered and chat_dialogue.freeform(conversation, name, active, previous.get('state', {}), route_q):
            name = 'guidance'
        if name == 'books':
            books = _tool('books')
            prior_books = previous.get('state', {}) if active == 'books' else {}
            view = books._kind(books.text(route_q), prior_books, {})
            deliberate = view in ('summary', 'ProfitAndLoss', 'CashFlow', 'BalanceSheet') and (
                route_q not in previous.get('result', {}).get('suggestions', []))
        elif name in ('', 'guidance'):
            name, deliberate = 'guidance', True
    if not name:
        return None
    engine = _tool(name)
    line_request = _tool('processes').line_request(conversation, route_q) if name == 'lines' and not files else ''
    if line_request:
        active, last = '', None
    try:
        state = _state(conversation, last, name, files, route_q, reviewed=bool(reviewed))
        if follow_up and not _tool('briefing').current(conversation, previous['state']):
            state = None
    except CHECK_ERRORS:
        if files:
            raise
        state = None
    defer = state is not None and (name in ('books', 'guidance') or files
        or (reviewed and name in ('documents', 'migration')) or (
        name in ('lines', 'reports', 'accounting', 'register', 'ledger_sales', 'usage')
        and engine.needs_worker(conversation, intake or follow_up or route_q, state)))
    operation = dict(tool=name, files=files, prior=str(last.pk) if last and (active == name or follow_up or state) else '')
    # Classify the input before execution. Only an explicit conversational route
    # can contribute verbatim text to a future provider request.
    if reviewed:
        if not last or name != active or operation['prior'] != str(last.pk):
            raise ValidationError('STALE_VERSION: Review the current proposal before confirming.')
        operation['reviewed'] = reviewed
        operation['disclosure'] = 'decision'
    elif files:
        operation['disclosure'] = 'attachment'
    elif name in ('guidance', 'books') and (
            active in ('', 'guidance', 'books', 'briefing')
            or active == 'reports' and previous['state'].get('stage') in ('gaps', 'ready', 'preview')):
        operation['disclosure'] = 'conversation'
    elif name in ('reports', 'briefing'):
        operation['disclosure'] = 'report'
    elif name == 'lines' and not previous.get('state', {}).get('asking'):
        operation['disclosure'] = 'topic'
    else:
        operation['disclosure'] = 'private'
    operation['effect'] = effect_category(name, state or {}, reviewed)
    if deliberate:
        operation['deliberate'] = True
    if follow_up:
        operation['briefing_check'] = True
    turn, created = AssistantTurn.objects.get_or_create(pk=key, defaults=dict(
        conversation=conversation, question=question, operation=operation))
    if not created:
        raise ValidationError('This request key has already been used.')
    cached = (engine.cached_reply(conversation, intake or route_q, state, str(key))
              if defer and not deliberate and name in ('books', 'reports') and not files and not follow_up else None)
    if defer and deliberate and name == 'books' and active == name and state.get('dialogue'):
        cached = chat_dialogue.repeat(conversation, last, question, state, str(key))
    if not defer or cached is not None:
        reply = cached
        if reply is None:
            reply = _changed() if state is None else engine.handle(
                conversation, intake or follow_up or line_request or route_q, state, str(key))
        if reply is None:
            reply = Reply('What would you like to check first?', suggestions=starters(conversation))
        if not _record(turn, reply, name, AssistantTurn.objects.filter(pk=turn.pk, status='queued')):
            raise ValidationError('STALE_VERSION: the Assistant turn changed before the reply was saved.')
        turn.refresh_from_db()
        turn._fresh_result = True
    conversation.save(update_fields=['updated_at'])
    return turn


# These categories describe business effects. A network read is still a read.
READ_ONLY = 'read_only'
DB_ONLY = 'db_only'
EXTERNAL_RESERVATION = 'external_reservation'
EXTERNAL_DISPATCH = 'external_dispatch'
_boundary = ContextVar('assistant_effect_boundary', default=None)


def effect_category(name, state, reviewed):
    if name in {'books', 'guidance', 'briefing', 'finance_index', 'processes'}:
        return READ_ONLY
    if name in {'migration', 'documents'}:
        return DB_ONLY if reviewed else READ_ONLY
    if name == 'lines' and reviewed:
        if state.get('action') == 'email':
            return EXTERNAL_DISPATCH
        if state.get('flow') == 'payment' and state.get('action') in ('report', 'amount', 'verify'):
            return EXTERNAL_RESERVATION
        if (state.get('action') == 'finance_reading' and reviewed == 'Confirm Finance reading'
                or reviewed in ('Confirm bid', 'Confirm bid and instructions')):
            return EXTERNAL_RESERVATION
        if reviewed in ('Confirm bid reading', 'Confirm draft'):
            return READ_ONLY
    if reviewed and (name in {'register', 'ledger_sales'} or name == 'reports' and (
            state.get('review') == 'approved' or state.get('stage') in {'ledger', 'coverage', 'workbook_offer'})):
        return EXTERNAL_RESERVATION
    if name in {'lines', 'accounting', 'register', 'ledger_sales', 'reports', 'usage'}:
        return DB_ONLY if reviewed else READ_ONLY
    if name in {'ops', 'stations', 'station_records', 'scenarios', 'contract_terms', 'adjustments',
                'restatements', 'forecast_publication', 'hr_disclosures', 'allocations', 'performance',
                'progress', 'budget', 'forecast_actuals'}:
        return DB_ONLY if reviewed else READ_ONLY
    raise ValidationError('Unclassified assistant operation.')


def begin_effect(category, case_id):
    """Called only after native confirmation checks, immediately before the effect service."""
    from adapters import openrouter
    openrouter.check_deadline()
    boundary = _boundary.get()
    if boundary is None:
        return  # Native callers outside assistant workers retain their own controls.
    claim, op, expected = boundary
    if category != expected or not claim.filter(operation=op).update(operation={
            **op, 'effect': category, 'dispatching': True, 'effect_case': str(case_id),
            'progress': 'Action started. Checking the outcome.'}):
        raise PermissionDenied('This operation no longer owns the assistant claim.')


def unresolved(op):
    # Older workers incorrectly fenced non-mutating document previews.
    return bool(op and op.get('dispatching') and not (
        op.get('tool') == 'documents' and op.get('files') and not op.get('reviewed')))


def reconciliation_required(turn):
    op = turn.operation or {}
    return bool(turn.status == 'held' and unresolved(op) or
                turn.status == 'answered' and not turn.stale and op.get('state', {}).get('uncertain_effect'))


def execute(turn, claim):
    """Only the stored route and the original caller's current permission can dispatch a worker tool."""
    from .assistant import check
    conversation, op = turn.conversation, turn.operation
    check(conversation.actor, conversation)
    if not _scope(conversation):
        raise PermissionDenied
    name = op['tool']
    engine = _tool(name)
    last = _last(conversation, turn) if op.get('prior') else None
    if op.get('prior') and (not last or str(last.pk) != op['prior']):
        return _record(turn, _changed(), name, claim)
    try:
        reviewed = _reviewed(last, turn.question, op.get('files', []))
        if reviewed != op.get('reviewed', ''):
            return _record(turn, _changed(), name, claim)
        prompt = reviewed or turn.question
        state = _state(conversation, last, name, op.get('files', []), prompt, reviewed=bool(reviewed))
        if not last and not op.get('files'):
            prompt = _tool('processes').source_intake(conversation, turn.question) or prompt
        if op.get('briefing_check'):
            prior = last.operation if last and last.status == 'answered' else {}
            if name != 'reports' or not prior or prior.get('tool') != 'briefing':
                return _record(turn, _changed(), name, claim)
            prompt = _tool('briefing').follow_up(turn.question, prior['state'])
            if not prompt or not _tool('briefing').current(conversation, prior['state']):
                return _record(turn, _changed(), name, claim)
    except CHECK_ERRORS:
        return _record(turn, _changed(), name, claim)
    if not claim.exists():
        return False
    start = _tool('processes').line_request(conversation, turn.question) if name == 'lines' and not last else ''
    category = effect_category(name, state, reviewed)
    if op.get('deliberate') and name in ('books', 'guidance'):
        from . import chat_dialogue
        # A weak match against the previous topic is not authority to fetch another statement.
        seed = None
        if name == 'books' and engine.matches(conversation, prompt):
            seed = engine.handle(conversation, prompt, state, str(turn.pk))
        if seed and (not seed.state.get('reports') or seed.state.get('view') not in chat_dialogue.VIEWS):
            reply = seed
        else:
            def report_progress(label):
                if label:
                    claim.update(operation={**op, 'progress': label})
            def report_delta(_partial):
                # Provisional text stays in the provider client until terminal validation.
                return bool(claim.update(operation={**op, 'progress': 'Writing reply'}))
            name, reply = chat_dialogue.respond(turn, seed, on_progress=report_progress, on_delta=report_delta)
    elif reviewed and name in ('documents', 'migration'):
        from .chat_doc_intake import prepare_evidence
        from .document_parser import prepared_documents
        with prepared_documents():
            prepare_evidence(conversation, state['files' if name == 'migration' else 'uploads'])
            # Database-only changes and the receipt commit together. A stop during
            # preflight wins before any business record can be written.
            with transaction.atomic():
                if not claim.select_for_update().first():
                    return False
                check(conversation.actor, conversation)
                reply = engine.handle(conversation, prompt, state, str(turn.pk))
                return _record(turn, reply, name, claim)
    else:
        def handle():
            return engine.handle(conversation, start or prompt, state, str(turn.pk),
                                 hint={'attached': True} if op.get('files') else None)

        if category == DB_ONLY:
            with transaction.atomic():
                if not claim.select_for_update().first():
                    return False
                check(conversation.actor, conversation)
                reply = handle()
                check(conversation.actor, conversation)
                return _record(turn, reply or _changed(), name, claim)
        token = _boundary.set((claim, op, category))
        try:
            reply = handle()
        finally:
            _boundary.reset(token)
    check(conversation.actor, conversation)
    if not reply:
        reply = _changed()
    if reply.status == 'Interrupted':
        from .assistant import hold
        return hold(turn, claim, 'interrupted')
    return _record(turn, reply, name, claim)


def verified(turn):
    from . import chat_dialogue
    op = turn.operation
    return bool(op and not op.get('state', {}).get('stopped')
                and op.get('result', {}).get('status') != 'Interrupted'
                and op.get('tool') in PROGRESS and turn.status == 'answered'
                and turn.context_hash == digest({'operation': op, 'sources': turn.sources})
                and _tool(op['tool']).current(turn.conversation, op['state'])
                and chat_dialogue.current(turn.conversation, op['state']))


def project(turn, *, latest):
    """Project a current display only. Refreshing does not execute any command or replace history."""
    try:
        if turn.status != 'answered':
            return
        if turn.operation.get('stopped'):
            turn.answer = 'Stopped before finishing.'
            return
        if not verified(turn):
            turn.stale = True
            return
        op = turn.operation
        if latest and op['result']['refresh']:
            result = _tool(op['tool']).refresh(turn.conversation, op['state'])
            if result:
                values = _reply_data(turn, result, op['tool'])
                turn.answer, turn.sources, turn.operation = result.answer, values['sources'], values['operation']
            else:
                turn.operation['result']['refresh'] = False
    except CHECK_ERRORS:
        turn.stale = True


def public_result(turn):
    if turn.status == 'running':
        # Also suppress legacy partial rows during rolling upgrades.
        turn.answer = ''
    if turn.stale:
        return None
    op = turn.operation or {}
    if turn.status == 'held' and unresolved(op):
        return Reply('', title='Check the original action before retrying',
                     status='Outcome uncertain. Reconcile the original action.').display(
                         op['tool'], turn.created_at.isoformat())
    if turn.status == 'answered':
        result = op.get('result')
        command = review_command(turn)
        if command:
            return {**result, 'suggestions': [command, *result['suggestions'][1:]]}
        return result
    if turn.status in ('queued', 'running') and op.get('tool') in PROGRESS:
        name = op['tool']
        label = op.get('progress') or PROGRESS[name]
        return Reply('', title=label, status=label).display(
            'lines' if name == 'accounting' else 'reports' if name in ('register', 'ledger_sales') else name,
            turn.created_at.isoformat())
    return None


def download(turn, *, invoice=False):
    if not verified(turn):
        raise Http404
    name, state = turn.operation['tool'], turn.operation['state']
    suffix = 'invoice.pdf' if invoice else 'download'
    if not any(s.get('download') and s.get('url') == f'/api/v1/assistant/turns/{turn.pk}/{suffix}'
               for s in turn.operation['result']['links']):
        raise Http404
    if invoice:
        if name != 'lines' or state.get('flow') != 'billing_receipt' or state.get('action') not in ('pdf', 'status'):
            raise Http404
        from . import chat_line_billing
        return chat_line_billing.download(turn.conversation, state)
    if name not in ('books', 'reports', 'ledger_sales'):
        raise Http404
    return _tool(name).download(turn.conversation, state)


def catalogue(conversation):
    from .chat_lines import catalogue as choices
    from apps.identity.factory_access import startable_lines
    can_start = startable_lines(conversation.actor)
    lines = {key: name for key, name in choices(conversation.persona).items()
             if can_start is None or key in can_start}
    tools = {'briefing': ['work', 'waiting', 'decisions', 'exceptions'], 'lines': lines}
    if conversation.persona == 'chidi':
        from .chat_books import can_read
        from adapters.quickbooks_reports import ENTITIES, REPORTS
        tools['reports'] = ['accounts', 'units', 'forecast', 'receivables']
        if can_read(conversation):
            tools['books'] = ['summary', 'inventory', *REPORTS, *ENTITIES]
    return tools


def relevant(context, question):
    """Rank the permitted facts, always retaining the scope and role. Bound input, never the reply."""
    words = set(re.findall(r'\b\w{3,}\b', question.casefold())) - {
        'what', 'the', 'and', 'are', 'for', 'how', 'can', 'would', 'please', 'you', 'with', 'show'}
    def weight(row):
        if row['label'] in ('Projects in this view', 'Your role', 'Department record counts', 'Work by status'):
            return 100
        return len(words.intersection(re.findall(r'\w+', (row['label'] + ' ' + row['fact']).casefold())))
    if len(context) <= 22 and sum(len(r['fact']) for r in context) <= 14000:
        return context
    selected, size = [], 0
    for item in sorted(context, key=weight, reverse=True):
        if len(selected) >= 22 or size >= 14000:
            break
        excerpt = item['fact'][:min(1900, 14000 - size)]
        selected.append(dict(item, fact=excerpt))
        size += len(excerpt)
    return selected


def model_reply(turn, claim, raw):
    """A proposed tool can begin a form or read. It cannot supply prior state, confirm or approve."""
    from .assistant import check
    hint = raw.pop('tool', None)
    if not isinstance(hint, dict):
        return False
    conversation = turn.conversation
    check(conversation.actor, conversation)
    name = hint.get('name')
    if not isinstance(name, str) or name not in catalogue(conversation) or not claim.exists():
        return False
    # Never give a generated proposal an earlier confirmation, file, principal, recipient or command.
    if name == 'lines':
        if hint.get('action') not in ('start', 'browse', 'status'):
            return False
        if hint.get('action') == 'start' and not re.search(
                r'\b(?:start|kick off|raise|launch|draft|set up|open|record|log|prepare|initiate|capture|begin|create|register|file)\b',
                turn.question, re.I):
            return False
        fields = hint.get('fields')
        hint = {k: v for k, v in hint.items() if k in ('action', 'line', 'project') and type(v) is str}
        if isinstance(fields, dict):
            hint['fields'] = {k: v for k, v in fields.items() if type(k) is str and type(v) is str
                              and 0 < len(k) <= 60 and v.strip() and v in turn.question}
    elif name == 'reports':
        hint = {k: v for k, v in hint.items() if k in ('intent', 'period', 'kind', 'workspace') and type(v) is str}
        if hint.get('intent') not in ('readiness', 'summary', 'explain', 'compare', 'download', 'status'):
            hint['intent'] = 'readiness'
    elif name == 'books':
        hint = {'report': hint.get('report')} if isinstance(hint.get('report'), str) else {}
    else:
        hint = {}
    reply = _tool(name).handle(conversation, turn.question, {}, str(turn.pk), hint=hint)
    if not reply:
        return False
    check(conversation.actor, conversation)
    return _record(turn, reply, name, claim)

"""Finance and PMO conversations. Only native services may change factory records."""
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.http import Http404

from apps.core.factory_api import issues, received_bids
from apps.core.factory_api.http import Problem
from apps.core.read_budget import ReadLimit
from apps.core.workbench import granted
from apps.identity.factory_access import LineNotInRole, startable_lines
from apps.workflows import factory, factory_views

from . import assistant, chat_line_actions as actions, chat_line_billing as billing
from . import chat_line_payments as payments, chat_line_projects as projects, chat_line_bid_reader as bid_reader
from . import chat_service_activity as activity, chat_pasted_intake as pasted
from .chat_line_inputs import (
    BID, INVOICE, ISSUE, LEADERSHIP, MENU, PMO_ANSWERS, PMO_MENUS, RELEASE, WEEKLY,
    bid_scope, catalogue, pmo_menu, project_candidates, start,
)
from .chat_line_tools import (
    BACK, NEXT, Flow, Stop, Unavailable, attachment, cache_read, cases, command_text, current_reads, invoke, normal,
)
from .chat_report_intents import MONTH, dates, today_local
from .chat_types import Reply


def has(pattern, text):
    return re.search(r'\b(?:' + pattern + r')\b', text) is not None


CANCEL = {'cancel', 'cancel it', 'cancel this', 'cancel the request', 'never mind', 'nevermind',
          'stop', 'forget it', 'no thanks', 'start over', 'discard this', 'cancel draft'}
BROWSE = (r'what (?:else |work )?can (?:i|we|you) (?:start|launch|kick off)|'
          r'(?:show|list|browse|see|available|which|what|all|my) (?:me )?(?:the |my |our |available |all |pmo |finance |production )*'
          r'(?:lines|workflows|processes|work types)|(?:start|launch|kick off) (?:some |new |a |a new )?(?:work|process|line|workflow)')
BEGIN = (r'start|open|create|log|record|capture|kick ?off|begin|prepare|raise|run|build|draft|launch|generate|make|'
         r'initiate|request|submit|put together|draw up|set up|file|track a new|write|make me|take|new')
CHECK = (r'check progress|follow progress|what s blocking|where (?:are we|is it)|how far|track|status|progress|'
         r'what s next|what next|what now|next step|how is it going|is it (?:done|ready)|check (?:the )?work|'
         r'show (?:my |our |active )?(?:work|work items)|ongoing work|current work|work in progress')
OTHER = (r'quick ?books?|qbo|dashboard|what do i (?:need|have) to do|what s left for me|my priorities|'
         r'management accounts?|receivables report|cash flow report|business unit report')


# Numbered process requests use this department's published intake or an
# explicit native decision phrase. A number alone never supplies a verdict.
NUMBERED = re.compile(
    r'^(?:(?:please|can you|could you|help me)\s+)*(start|launch|begin|run|open|approve|return|reject|assess|'
    r'authorise|authorize|resolve|pause|resume|continue|stop|review)\s+(?:the\s+)?(?:(pmo|finance)\s+)?'
    r'(?:(process|workflow|line)\s+(?:number\s+)?)?(?:#\s*)?([pf])?[- ]?([0-9]{1,2})\b(.*)$', re.I | re.S)
DECISION_TARGETS = {
    'P07': 'proposal', 'P33': 'go-live report', 'P39': 'project closure', 'P40': 'leadership report',
    'P41': 'weekly client report', 'P42': 'leadership report', 'P43': 'meeting minutes', 'P44': 'escalation',
    'P58': 'change', 'P61': 'emergency request', 'P62': 'retrospective', 'P63': 'planning exit',
    'F01': 'ledger reference', 'F07': 'fixed asset schedule', 'F12': 'income schedule',
    'F13': 'inventory schedule', 'F29': 'invoice', 'F30': 'invoice', 'F39': 'forecast scenario',
}


def numbered(conversation, question):
    match = NUMBERED.match(question.strip())
    if not match:
        return question
    verb, department, noun, prefix, number, tail = match.groups()
    if not (prefix or noun):
        return question
    expected = {'tola': 'P', 'chidi': 'F'}.get(conversation.persona)
    if (not expected or prefix and prefix.upper() != expected or
            department and department[0].upper() != expected):
        return question
    pid = expected + number.zfill(2)
    verb = verb.lower()
    if verb in ('start', 'launch', 'begin', 'run', 'open'):
        from .chat_processes import line_request
        return line_request(conversation, 'Start ' + pid + tail) or question
    if verb in ('approve', 'return', 'reject', 'review'):
        target = DECISION_TARGETS.get(pid)
    elif verb in ('authorise', 'authorize'):
        target = {'P58': 'change', 'P61': 'emergency'}.get(pid)
    elif verb in ('assess', 'resolve'):
        target = {('P57', 'assess'): 'change', ('P50', 'resolve'): 'issue'}.get((pid, verb))
    else:
        from .chat_processes import catalogue as processes
        line = processes(conversation.persona).get(pid, ('', '', ''))[1]
        target = catalogue(conversation.persona).get(line)
    return f'{verb} {target}{tail}' if target else question


def identify(conversation, q):
    labels = catalogue(conversation.persona)
    for line, name in labels.items():
        if q == normal(name):
            return line
    # An escalation can refer to an issue, an invoice to its milestone, a change to an emergency.
    priority = ('pmo-emergency/v1', 'pmo-escalation/v1', WEEKLY, LEADERSHIP, INVOICE)
    for line in (*priority, *(key for key in labels if key not in priority)):
        if line in labels and has(MENU[line][1], q):
            return line
    return ''


def independent_menu(conversation, question, previous):
    """An explicit new PMO menu needs no evidence, permissions or inputs from a prior work item."""
    if pasted.match(conversation, question):
        return True
    if (conversation.persona != 'tola' or previous.get('attachments') or
            previous.get('asking') not in (None, 'line') and not (
                previous.get('asking') == 'work' and previous.get('readiness_question'))):
        return False
    q = normal(question)
    return bool(pmo_menu(q) or re.fullmatch(BROWSE, q))


READINESS_QUESTION = re.compile(
    r'(?:are we|is (?:this|the project|this project|it)) ready (?:to go live|for (?:go live|release))|'
    r'can we go live|(?:check|show|review) (?:our |the )?go live readiness')


def pmo_followup(conversation, question, previous):
    if conversation.persona != 'tola' or previous.get('asking') not in (None, 'line'):
        return question
    # Translate only a whole opening request. Leave field answers and labelled
    # details intact. A readiness question reads the gates, never acceptance.
    command = command_text(question)
    q = normal(command)
    if READINESS_QUESTION.fullmatch(q):
        return 'Show release checks' + question[len(command):]
    if re.fullmatch(r'(?:(?:i|we) (?:have|have got|need to report)|(?:i|we) ve got|report) '
                    r'(?:an? )?(?:client |customer )?(?:issue|problem|bug|defect)(?: to report)?', q):
        return 'Log an issue' + question[len(command):]
    if re.fullmatch(r'(?:something (?:is |s )?(?:broken|down|not working) in (?:production|prod)|'
                    r'(?:production|prod) (?:is |s )?(?:down|broken|not working))', q):
        return 'Log an emergency fix' + question[len(command):]
    q = normal(question)
    if ((previous.get('action') or '').startswith('tracker_')
            and re.fullmatch(r'(?:download|export|get) (?:the |this )?(?:excel )?template', q)):
        return 'Download issue template'
    if (previous.get('flow') == 'bid_receipt' or previous.get('action') == 'bid_document') and re.fullmatch(
            r'(?:download|export|get) (?:the |this )?original(?: file| document)?', q):
        return 'Download original bid document'
    return question


_MONTH = r'(?:(?:' + MONTH + r')(?: 20\d\d)?|(?:this|last|previous) month)'
_WHEN = r'(?:' + _MONTH + r' )?'
_READ = r'(?:show|review|check|open|inspect)(?: me)? (?:the |my |our |this )?'
_FINANCE_REQUESTS = (
    # A spoken request can open a picker or a packet. It never supplies a verdict.
    (_READ + r'asset register|why is depreciation this amount', 'Show fixed asset schedule'),
    (_READ + _WHEN + r'(?:fixed )?asset schedule', 'Show fixed asset schedule'),
    (r'(?:start|prepare|build) (?:the |a )?' + _WHEN + r'(?:fixed )?asset schedule', 'Start a fixed asset schedule'),
    (r'break down (?:the |our )?' + _WHEN + r'income by (?:client|customer)', 'Prepare an income schedule'),
    (r'which schedules are missing from (?:the |our )?accounts workbook', 'Show inventory schedule'),
    (r'does this extra income count twice', 'Show income schedule'),
    (r'(?:what|which) ledger references are waiting (?:for|on) me', 'Show my ledger reference'),
    (r'what (?:s|is) waiting (?:for|on) me on (?:the |my )?' + _WHEN + r'accounts|'
     r'(?:approve|review) (?:the |my )?' + _WHEN + r'source and mapping',
     'Show the review packet · accounting preparation'),
    (_READ + _WHEN + r'(?:business unit|bu|unit) totals', 'Show BU aggregate'),
    (r'(?:add|bring) ' + _WHEN + r'(?:payroll|staff costs) (?:to|into) (?:the )?(?:bu|business unit) totals',
     'Review business unit inputs; mode: Reviewed staff match'),
    (r'review (?:the |this |our )?(?:cash (?:flow )?)?forecast', 'Show forecast scenario'),
)


def finance_request(conversation, question, previous):
    """Translate whole staff requests only. Never interpret evidence, a file caption or a field as a command."""
    if (conversation.persona != 'chidi' or previous.get('attachments')
            or previous.get('asking') not in (None, 'line', 'work', 'project', 'recheck')):
        return ''
    text = command_text(question)
    if actions.ledger_reference(text):
        return 'Show ledger reference'
    q = normal(text)
    q = re.sub(r'^(?:(?:chidi|please|can you|could you|would you|help me) )+', '', q)
    q = q.removesuffix(' please')
    work_id = actions.work_ref(text)
    if work_id:
        q = re.sub(r' (?:for )?work (?:number )?' + str(work_id) + '$', '', q)
    for pattern, command in _FINANCE_REQUESTS:
        if re.fullmatch(pattern, q):
            if work_id:
                if not command.startswith('Show'):
                    return ''
                command += f' for work #{work_id}'
            return command + question[len(text):]
    return ''


def intent(conversation, question, previous):
    question = finance_request(conversation, question, previous) or question
    question = pmo_followup(conversation, question, previous)
    if previous.get('asking') in (None, 'work', 'project', 'line', 'recheck'):
        question = numbered(conversation, question)
    q = normal(command_text(question))
    stage = previous.get('asking')
    if not q and not previous.get('attachments'):
        return ''
    if stage and (q in CANCEL | NEXT | BACK or stage == 'confirm' and q.startswith('confirm ') or q in ('yes', 'no', 'go ahead')):
        return 'answer'
    # The menu is a picker, never a constraint on the next request. Keep its
    # ordered choices for short answers, while handling explicit requests afresh.
    if (stage == 'line' and previous.get('flow') == 'browse' or
            stage in ('work', 'project', 'recheck') and re.match(r'^(?:please )?(?:show|review|check|start|log|prepare|list|record|what|where|download|export)\b', q)):
        explicit = intent(conversation, question, {})
        if explicit:
            return explicit
    if not stage and conversation.persona == 'chidi' and activity.command(q):
        return 'service_activity'
    if has(OTHER, q) and not stage == 'notes':
        return ''
    if (has(BROWSE, q) or q in ('start', 'lines', 'pmo lines', 'finance lines', 'start something')
            or not stage and conversation.persona == 'tola' and pmo_menu(q)):
        return 'browse'
    line = identify(conversation, q)
    if not stage and line == BID and bid_reader.command(question):
        return 'start'
    project_action = projects.command(q, conversation.persona) if not stage else ''
    if project_action and (conversation.persona == 'tola' or project_action in projects.FINANCE_ACTIONS):
        return 'project'
    if not stage and actions.recovery(q):
        return 'action'
    if not stage and conversation.persona == 'chidi' and actions.invoice_question(q, previous):
        return 'action'
    if not stage and conversation.persona == 'chidi' and billing.command(q):
        return 'billing'
    if not stage and actions.transition(q, conversation.persona, previous)[1]:
        return 'action'
    if not stage and conversation.persona == 'chidi' and payments.command(q):
        return 'payment'
    if not stage and line and has('open (?:my |the )?(?:invoices|issues|reports)|review (?:my |the )?invoices', q):
        return 'status'
    if not stage and actions.command(q, line, previous, explicit=bool(actions.work_ref(question))):
        return 'action'
    # “Status of the handover” and “where is the archive?” are reads. Keep the
    # verb forms “hand over to support” and “archive project records” as starts.
    request = re.match(r'^(?:(?:please|could you|can you|can we|could we|would you|help me|i want to) )*'
                       r'(?:archive|hand ?over|follow up)\b', q)
    if line and (has(BEGIN, q) or q == normal(MENU[line][0]) or request and not has(CHECK, q)
                 or line in (WEEKLY, LEADERSHIP) and has('produce', q) or has(
            'add a module|close (?:this |the )?project|check release readiness|'
            'escalate|plan (?:this|the|a) project', q)):
        if not stage or stage == 'line' or re.match(r'^(?:please )?(?:'+BEGIN+r')\b', q):
            return 'start'
    if not stage and (has(CHECK, q) or actions.work_ref(question)):
        return 'status'
    if not stage and line and has('show|find|list|review|check|open my|see|pull up|locate|where is|where s|how is', q):
        return 'status'
    if not stage and previous.get('flow') == 'payment_receipt' and q in ('check again', 'refresh', 'show receipt'):
        return 'payment'
    if stage and not has(r'(?:generate|create|prepare|start|run|draft|make) (?:a |the |my |new )?(?:financial )?report', q):
        # When waiting for a file upload and the user sends plain text instead of attaching a file,
        # let non-upload questions or topic changes escape rather than trapping them in the upload prompt.
        if previous.get('upload_waiting') and not previous.get('attachments'):
            if q in ('skip', 'none', 'no', 'leave blank') or bid_reader.command(question):
                return 'answer'
            return ''
        return 'answer'
    return ''


def matches(conversation, question, previous=None):
    return conversation.persona in ('tola', 'chidi') and bool(intent(conversation, question, previous or {}))


def needs_worker(conversation, question, previous, *, hint=None):
    # Uploads, bank records and reconciliation can involve external I/O or a durable transaction.
    if normal(question) in CANCEL:
        return False
    if previous.get('action') in ('tracker_import', 'renew_notes') and previous.get('attachments'):
        return True
    if actions.recovery(normal(command_text(question))) == 'invoice_recheck':
        return True
    if previous.get('action') in ('invoice_findings', 'invoice_recheck') or has('invoice (?:source )?(?:findings|questions)|billing findings', normal(question)):
        return True
    return bool(previous.get('durable') and previous.get('asking') == 'confirm')


def choices(conversation, only=()):
    actor = conversation.actor
    allowed = startable_lines(actor)
    scope = cases(conversation).values('pk')
    grants = {key: permissions for key, _, _, permissions in factory_views.INTAKES}
    available = {}
    result = []
    for line, label in catalogue(conversation.persona).items():
        if (only and line not in only) or (allowed is not None and line not in allowed):
            continue
        if line == BID:
            enabled = bid_scope(conversation).exists()
        else:
            required = tuple(grants[line])
            if required not in available:
                available[required] = granted(actor, required).filter(pk__in=scope).exists()
            enabled = available[required]
        if enabled:
            result.append((line, label))
    return result


def finance_starts(conversation, options):
    """Use the same report catalogue as Start work. Keep supporting stations separate."""
    from apps.core.factory_api.intake import report_choices
    from . import chat_reports
    entries = []
    if chat_reports._cases(conversation).exists():
        entries.extend(report_choices(conversation.actor))
    if INVOICE in dict(options):
        entries.extend([
            dict(kind='invoice', title=MENU[INVOICE][0],
                 description='Check the signed agreement, completed milestone or accepted usage before billing.'),
            dict(kind='collections', title='Review invoices and record payments',
                 description='Check what is still owed and match payment evidence to the right invoice.'),
        ])
    return entries


def browse(flow):
    if flow.conversation.persona == 'chidi':
        entries = finance_starts(flow.conversation, choices(flow.conversation))
        if entries:
            return Reply('Tell me what you want to get done. I’ll check the records and flag anything missing.\n\n'
                         + '\n\n'.join(f"• {row['title']} — {row['description']}" for row in entries),
                         title='Start work', status='Finance',
                         suggestions=['Review my invoices' if row['kind'] == 'collections' else row['title']
                                      for row in entries])
    topic = flow.state.get('topic')
    flow.title, only, prompt = PMO_MENUS.get(topic, (
        'Start work', (), 'Which would you like to start? Give me a name or number and I’ll check the source records.'))
    options = choices(flow.conversation, only)
    if not options:
        raise PermissionDenied
    if topic in ('overview', 'project'):
        descriptions = {line: when for line, _, when, _ in factory_views.INTAKES}
        descriptions[BID] = 'Start from the original bid documents'
        options = [(line, f'{label} · {descriptions[line]}', label) for line, label in options]
    if topic:
        options = [(*row, *PMO_ANSWERS.get(row[0], ())) for row in options]
    line = flow.choose('line', 'Work', options, auto=False, prompt=prompt)
    flow.facts.clear()
    flow.state.pop('topic', None)
    flow.state.update(flow='start', line=line)
    return start(flow)


def seed(flow, line, hint):
    """Capture optional natural phrasing. The same project picker and form still validate every input."""
    text, raw = command_text(flow.text), flow.raw
    if line == INVOICE and not text and isinstance(hint, dict) and hint.get('billing_request'):
        text = hint['billing_request']
        flow.billing_request = text
    q = normal(text)
    project = hint.get('project') if isinstance(hint, dict) else None
    if isinstance(project, str) and project.strip() and project.casefold() in text.casefold():
        raw.setdefault('project', project.strip())
    named = re.search(r'\b(?:for|on|in)\s+(?:project\s+)?([^,;\n.]+)', text, re.I)
    if named and line != BID:
        candidate = re.split(r'\s+(?:from|using|based on|with|due|for the week|covering|as of)\s+',
                             named[1], maxsplit=1, flags=re.I)[0].strip()
        if candidate and not has(r'signing|milestone|usage|preparation|week|today|yesterday|'
                                 r'this project|the project|me|us|client|internal|management|'
                                 r'approval|review|billing|a customer', normal(candidate)):
            raw.setdefault('project', candidate)
    if line == INVOICE:
        modes = [value for pattern, value in (
            ('usage', 'usage'), ('milestone|completion', 'milestone'),
            ('signing|signed', 'signing'), ('existing preparation', 'preparation'),
        ) if has(pattern, q)]
        if len(modes) == 1 and not has('not|never|unsure|instead|without|haven t|hasn t|didn t', q):
            raw.setdefault('mode', modes[0])
    if line == LEADERSHIP:
        if has('monthly|tuesday', q):
            raw.setdefault('kind', 'monthly' if 'monthly' in q else 'tuesday')
    if line in ('pmo-minutes/v1', LEADERSHIP, 'finance-forecast/v1'):
        for audience in ('internal', 'management', 'client', 'group'):
            if has(audience, q):
                raw.setdefault('audience', audience)
                break
    if line == 'finance-schedules/v1' and has('inventory|income', q):
        raw.setdefault('kind', 'inventory' if 'inventory' in q else 'income')
    if line == 'pmo-change/v1' and has('add|modify|update', q):
        raw.setdefault('mode', 'add' if has('add', q) else 'change')
    if line == ISSUE and has('follow up|existing issue', q) or line == 'pmo-emergency/v1' and has('existing', q):
        flow.state['existing_source'] = True


def route(conversation, question, previous, key, hint):
    if request := pasted.match(conversation, question):
        if previous.get('attachments'):
            return Reply('Please use a pasted message on its own. I haven’t applied the attachment.')
        line, fields = pasted.proposed(question, request)
        if not fields:
            return Reply('Send the request and the pasted message together, with the text on the next line. For a change, use up to 400 characters. '
                         'You can also start without pasting the message.', suggestions=[MENU[line][0], 'Cancel'])
        flow = Flow(conversation, MENU[line][0], {'flow': 'start', 'line': line}, key)
        flow.raw.update(fields)
        try:
            return start(flow)
        except Stop as step:
            result = step.args[0]
            if result.status == 'Your input':
                quotes = '\n'.join(f'{k.title()} · “{v}”' for k, v in fields.items())
                result.answer = ('Here’s the wording I picked up from the pasted message. You can edit it before confirming.\n'
                                 + quotes + '\n\n' + result.answer)
            return result
    readiness = conversation.persona == 'tola' and READINESS_QUESTION.fullmatch(normal(command_text(question)))
    spoken = finance_request(conversation, question, previous)
    requested_period = None
    reference = actions.ledger_reference(command_text(question)) if spoken else ''
    if spoken:
        original = normal(command_text(question))
        if not reference and has(_MONTH, original):
            periods = dates(original, today_local(), 'accounts')
            if len(periods) == 1:
                requested_period = periods[0][0]
        question = spoken
    question = pmo_followup(conversation, question, previous)
    if previous.get('asking') in (None, 'work', 'project', 'line', 'recheck'):
        question = numbered(conversation, question)
    mode = intent(conversation, question, previous)
    if not mode:
        mode = {'status': 'status', 'start': 'start', 'browse': 'browse'}.get(hint.get('action'))
    if not mode:
        return None
    if mode == 'answer' and (normal(question) in CANCEL or
                             previous.get('asking') == 'confirm' and normal(question) == 'no'):
        return Reply('I’ve set that request aside. Any work already recorded stays in place.',
                     status='Request cancelled', suggestions=['What can I start?', 'Show my work'])
    if mode == 'answer':
        flow = Flow(conversation, question, previous, key, None if previous.get('flow') in ('billing', 'service_activity') else hint)
    else:
        line = '' if mode == 'service_activity' else identify(conversation, normal(command_text(question)))
        proposed = None if mode == 'service_activity' else hint.get('line')
        if not line and isinstance(proposed, str) and proposed in catalogue(conversation.persona):
            line = proposed
        if mode == 'start' and not line:
            mode = 'browse'
        state = {'flow': mode, 'line': line}
        if reference:
            state['ledger_reference'] = reference
        if requested_period:
            state['requested_period'] = requested_period
        if mode == 'browse' and conversation.persona == 'tola' and (topic := pmo_menu(normal(command_text(question)))):
            state['topic'] = topic
        if previous.get('attachments') and not previous.get('asking'):
            state['attachments'] = previous['attachments']
        flow = Flow(conversation, question, state, key, None if mode in ('billing', 'service_activity') else hint)
        if mode in ('start', 'status', 'action', 'payment', 'project'):
            seed(flow, line, hint)
        if mode in ('status', 'action'):
            actions.plan(flow, {} if requested_period or reference else previous, hint)
            if readiness and flow.state.get('line') == RELEASE and flow.state.get('action') == 'preview':
                flow.state['readiness_question'] = True
        if mode == 'service_activity':
            activity.plan(flow, previous)
        if mode == 'billing':
            billing.plan(flow, previous)
        if mode == 'payment':
            payments.plan(flow, previous)
        if mode == 'project':
            projects.plan(flow, previous)
    handler = {'start': start, 'browse': browse, 'action': actions.apply,
               'service_activity': activity.apply, 'status': actions.apply,
               'billing': billing.apply, 'payment': payments.apply, 'project': projects.apply}.get(flow.state['flow'])
    if handler:
        try:
            return handler(flow)
        except Unavailable as exc:
            if (flow.state.get('line') == RELEASE and flow.state.get('action') == 'preview'
                    and not flow.state.get('work_id') and project_candidates(conversation, RELEASE).exists()):
                return Reply('I couldn’t find release checks in this scope, so I can’t confirm readiness. '
                             'I can check for a delivery record to start from.',
                             status='Release checks needed', suggestions=[MENU[RELEASE][0], 'Show my work'])
            flow.state.pop('confirmation', None)
            flow.state.pop('durable', None)
            flow.state['asking'] = 'recheck'
            return Reply(exc.message, state=flow.state, title=flow.title, status='On hold', links=flow.links,
                         suggestions=['Check again', 'Cancel'])


def handle(conversation, question, previous, key, *, hint=None):
    if conversation.persona not in ('chidi', 'tola'):
        return None
    try:
        assistant.check(conversation.actor, conversation)
        return route(conversation, question, previous or {}, str(key), hint if isinstance(hint, dict) else {})
    except Stop as stop:
        return stop.args[0]
    except LineNotInRole:
        return Reply('Your current role doesn’t include that line. I can show what you can start here.',
                     status='Role required', suggestions=['What can I start?'])
    except (PermissionDenied, Http404):
        return Reply('I couldn’t open that item with your current project and role. '
                     'Try a different project, or ask your lead to check your assignment.',
                     status='Access required', suggestions=['What can I start?', 'Show my work'])
    except (ValidationError, Unavailable, ReadLimit, Problem):
        return Reply('I couldn’t verify this step against the current records. '
                     'Check progress before trying it again.', status='Check the source',
                     suggestions=['Show my work', 'What can I start?'])


def current(conversation, state):
    """Re-authorise historical cards as well as proposals on each read."""
    try:
        actor = conversation.actor
        flow = state.get('flow')
        if not state:
            return True
        if not actor.is_active or conversation.persona not in ('chidi', 'tola'):
            return False

        def attest():
            assistant.check(actor, conversation)
            return True

        cache_read(conversation, 'conversation', attest)
        line = state.get('line')
        case_id = state.get('case_id')
        if flow in ('bid_link', 'bid_receipt'):
            if flow == 'bid_link' and not bid_reader.may_open_link(conversation, state):
                return False
            receipt = cache_read(conversation, ('bid', case_id, state['receipt_id']),
                                 lambda: invoke(actor, received_bids.receipt, case_id, state['receipt_id']))
            return bool(receipt and conversation.persona == 'tola' and
                        (flow == 'bid_link' or cases(conversation).filter(pk=case_id).exists()))
        if flow == 'issue_receipt':
            return bool(conversation.persona == 'tola' and cases(conversation).filter(pk=case_id).exists()
                        and issues.issue_records(issues.project(actor, case_id)).filter(pk=state['issue_id']).exists())
        if flow == 'start':
            if 'invoice_ready' in state:
                from . import chat_invoice_readiness
                if not chat_invoice_readiness.proposal_current(conversation, state):
                    return False
            if line not in catalogue(conversation.persona):
                return False
            if line == BID:
                if not bid_scope(conversation).filter(pk=state.get('authority')).exists():
                    return False
                case = conversation.case
            else:
                keys = [case_id] if case_id else state.get('option_cases', [])

                def allowed_start():
                    rows = list(project_candidates(conversation, line).filter(pk__in=keys))
                    if len(rows) != len(keys) or not rows:
                        return None
                    if case_id:
                        factory.access(actor, rows[0], 'factory.start', line)
                    return rows[0]

                case = cache_read(conversation, ('start', line, tuple(keys)), allowed_start)
                if not case:
                    return False
        elif flow in ('action', 'status', 'track'):
            if not actions.current(conversation, state):
                return False
            case = cases(conversation).get(pk=case_id) if state.get('attachments') else None
        elif flow == 'service_activity':
            return bool(conversation.persona == 'chidi' and not state.get('attachments')
                        and activity.current(conversation, state))
        elif flow == 'project':
            case = projects.current(conversation, state)
            if not case:
                return False
        elif flow in ('billing', 'billing_receipt'):
            case = billing.current(conversation, state)
            if not case or (state.get('attachments') and not hasattr(case, 'pk')):
                return False
        elif flow in ('payment', 'payment_receipt'):
            case = payments.current(conversation, state)
            if not case:
                return False
        elif flow == 'browse':
            return True
        else:
            return False
        for pk in state.get('attachments', []):
            item = attachment(actor, case, pk)
            if any(item.sha256 != sha for doc, sha in state.get('files', {}).values() if doc == pk):
                return False
        return current_reads(conversation, state)
    except (ObjectDoesNotExist, PermissionDenied, ValidationError, Http404, Unavailable, Problem, ReadLimit, KeyError, TypeError, ValueError):
        return False


def refresh(conversation, state):
    if state.get('action') == 'finance_reading' and current(conversation, state):
        return billing.readings.refresh(conversation, state)
    if state.get('flow') == 'track' and current(conversation, state):
        try:
            return actions.track(conversation, state)
        except (PermissionDenied, ValidationError, Http404, Unavailable, ReadLimit, Problem):
            return None

"""Production catalogue and native handoffs in chat. The source service still owns the event."""
from functools import lru_cache
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.core.factory_api import handoffs
from apps.core.presentation import workspace_name
from apps.documents.contracts import digest
from apps.workflows import native_station_access as stations, native_stations
from apps.workflows.process_directory import definitions, trigger_guide
from .chat_line_tools import Unavailable, cache_read, cases, invoke
from .chat_report_intents import MONTH
from .chat_types import Reply, link, metric
from .specialists import routes

GROUP = {'chidi': 'Finance', 'tola': 'PMO'}
CODE = r'\b([pf])[- ]?([0-9]{2})\b'
REFERENCE = r'\b(?:handoff|receiving record|handover record)(?: number)?\s*#?([1-9]\d{0,17})\b'
BROWSE = (r'\b(?:(?:all|list|browse|find|search|which|what|show|available|supported|how many|automatic)'
          r'(?: me| my| our| the| on| for| all| supported| active| available| pmo| finance| \d+| different| automatic|'
          r' background| operating| source| department| department.s)* processes|'
          r'(?:process|workflow) (?:catalogue|catalog|directory|library|guide)|'
          r'(?:show|check|track|list|any|my|open|pending|current|recent)(?: me| our| the| my| recent| department|'
          r' open| pending| current)* handoffs)\b')
FOLLOW = {'next page', 'more processes', 'more', 'next', 'show more', 'previous page', 'next handoffs'}
ACTIONS = {'review': ('Resolve findings', 'Confirm resolution'), 'acknowledge': ('Acknowledge receipt', 'Confirm receipt'),
           'retry': ('Retry coordinator check', 'Confirm coordinator retry')}
ACCESS = (Http404, PermissionDenied, Unavailable, ValidationError)
PAGE = 8


@lru_cache(maxsize=2)
def catalogue(persona):
    return {pid: (title, line, handoff) for pid, department, title, line, handoff in definitions()
            if department == GROUP.get(persona)}


def _code(q):
    found = re.search(CODE, q, re.I)
    return found[1].upper() + found[2] if found else ''


def _text(question):
    return ' '.join(question.casefold().split()).strip('.,!? ')


def _intent(q, state):
    if re.search(REFERENCE, q):
        return 'detail'
    if _code(q) and (re.fullmatch(CODE, q) or re.search(
            r'\b(?:process|workflow|explain|describe|check|tell me|about|start|track|run|launch|open|status|'
            r'show|what|how|why|help|find|inputs|needed|requirements?|handoff)\b', q)):
        if re.search(r'\b(?:track|status|handoffs?|in progress|what.s running)\b', q):
            return 'tracking'
        return 'explain'
    if re.search(BROWSE, q) or q in ('processes', 'handoffs', 'all processes', 'process list', 'department handoffs'):
        return 'tracking' if 'handoff' in q else 'browse'
    if not state:
        return ''
    if q in ('cancel', 'never mind', 'stop', 'no thanks'):
        return 'cancel'
    if state.get('mode') in ('tracking', 'browse') and q in FOLLOW:
        return state['mode']
    if state.get('mode') == 'browse' and re.fullmatch(r'(?:option )?[1-8]', q):
        return 'explain'
    if state.get('mode') == 'detail':
        if state.get('step') == 'note' or (state.get('step') == 'confirm' and q in ('yes', 'go ahead', 'confirm')):
            return 'action'
        if any(q in (prepare.lower(), confirm.lower()) for prepare, confirm in ACTIONS.values()):
            return 'action'
    return ''


_WHEN = r'(?:(?:' + MONTH + r')(?: 20\d\d)? |(?:this|last|previous) month )?'
# Source-owned steps show their actual entry requirements or authorised
# handoffs. No spoken shortcut can manufacture a source event or decision.
_FINANCE_GUIDES = (
    ('Explain F04', r'add (?:the )?accrual and (?:the )?prepayment|capture (?:a )?reporting adjustment'),
    ('Track F04', r'do (?:the )?totals tie after adjustments'),
    ('Explain F05', r'prepare (?:the )?(?:accounts |income )?notes for (?:' + MONTH + r')(?: 20\d\d)?'),
    ('Track F08', r"what(?: is|['’]s) in (?:the )?liabilities note"),
    ('Explain F13', r'what do we need for (?:the )?loan schedule'),
    ('Explain F16', r'(?:here are (?:the |my )?|start (?:the )?)' + _WHEN + r'payroll(?: files)?|'
                    r'combine (?:the |my )?payroll (?:files|inputs)'),
    ('Explain F17', r"match (?:the )?payroll (?:to|with|against) hr|what(?: is|['’]s) waiting for me on payroll"),
    ('Track F35', r"did hr(?:['’]s)? (?:list|staff snapshot) arrive"),
    ('Explain F19', r'share (?:the )?(?:other )?staff costs by headcount'),
    ('Explain F20', r'(?:do|prepare) (?:the )?shared[ -]service allocation'),
    ('Explain F27', r'(?:request|propose|start) (?:a )?(?:historical |reporting )?restatement'),
    ('Explain F36', r'set up (?:the )?cash in and out for (?:\d{1,2}|thirteen) weeks'),
    ('Explain F38', r'set (?:the )?opening cash(?: balance)?'),
    ('Explain F41', r'match (?:the )?actuals(?: to (?:the )?forecast)?'),
    ('Explain F42', r'roll (?:' + MONTH + r")(?:['’]s)? unresolved items|move (?:the )?horizon to (?:" + MONTH + r')'),
)


def _staff_request(conversation, question, previous):
    q = _text(question)
    if conversation.persona == 'chidi' and not previous.get('step'):
        spoken = re.sub(r'^(?:(?:chidi,?|please|can you|could you|would you) )+', '', q).removesuffix(' please')
        for target, pattern in _FINANCE_GUIDES:
            if re.fullmatch(pattern, spoken):
                return target.casefold()
    return q


def matches(conversation, question, previous):
    return conversation.persona in GROUP and bool(_intent(_staff_request(conversation, question, previous), previous))


def source_intake(conversation, question):
    if conversation.persona != 'chidi':
        return ''
    match = re.fullmatch(r'(?:please )?(?:start|open|launch|begin|run) (?:process )?(f[0-9]{2})[.]?',
                         question.strip(), re.I)
    if not match:
        return ''
    return {'F02': 'Show QuickBooks trial balance', 'F04': 'Capture a reporting adjustment',
            'F05': 'Generate management accounts', 'F06': 'Generate management accounts',
            'F08': 'Generate management accounts', 'F14': 'Generate business unit financials',
            'F15': 'Generate business unit financials', 'F27': 'Request restatement',
            'F32': 'Show my invoices', 'F34': 'What can we invoice now?',
            'F35': 'Request HR disclosure', 'F36': 'Capture forecast scenario',
            'F37': 'Capture forecast scenario', 'F38': 'Capture forecast scenario',
            'F42': 'Roll forward forecast'}.get(match[1].upper(), '')


def line_request(conversation, question):
    """An exact process can open a supported intake. It cannot emulate a source event."""
    from .chat_line_inputs import catalogue as starts
    match = re.fullmatch(r'(?:please )?(?:start|launch|begin|run|open)(?: the)?(?: process| workflow)?\s+'
                         + CODE + r'(?: please)?([.;,\n].*| (?:for|on|in) .*)?',
                         question.strip(), re.I | re.S)
    if not match:
        return ''
    pid = match[1].upper() + match[2]
    line = catalogue(conversation.persona).get(pid, ('', None, False))[1]
    if pid in ('P12', 'P34'):
        return ('Complete a milestone' + (match[3] or '')) if conversation.persona == 'tola' else ''
    if not line:
        return ''
    if pid in ('P40', 'P42', 'F12', 'F13'):
        label = {'P40': 'Prepare a Tuesday leadership report', 'P42': 'Prepare a monthly executive report',
                 'F12': 'Prepare an income schedule', 'F13': 'Prepare an inventory schedule'}[pid]
        return label + (match[3] or '')
    label = starts(conversation.persona).get(line)
    if not label:
        return ''
    return label + (match[3] or '')


def _page(q, previous):
    if q in FOLLOW:
        return max(0, previous.get('page', 0) + (-1 if q == 'previous page' else 1))
    return 0


def _browse(conversation, q, previous):
    available = catalogue(conversation.persona)
    search = previous.get('search', '') if q in FOLLOW else ''
    if 'processes' in q:
        search = re.split(r'\bprocesses\b', q, maxsplit=1)[-1].strip()
        search = re.sub(r'^(?:for|about|matching|related to|involving|with|on) ', '', search)[:80]
        if search in ('can you do', 'are there', 'do you support', 'are available', 'are available here',
                      'can i start', 'can i start from here', 'can we start', 'can we start from here',
                      'in finance', 'in pmo'):
            search = ''
    automatic = previous.get('automatic') if q in FOLLOW else 'automatic' in q
    words = set(re.findall(r'[a-z]{3,}', search)) - {'and', 'for', 'the', 'what', 'are', 'you', 'pmo', 'finance'}
    rows = [pid for pid, (title, line, handoff) in available.items()
            if (not automatic or handoff) and all(w.rstrip('s') in title.lower() for w in words)]
    page = _page(q, previous)
    if page * PAGE >= len(rows):
        page = 0
    subset = rows[page*PAGE:page*PAGE+PAGE]
    suggestions = []
    if (page+1)*PAGE < len(rows):
        suggestions.append('Next page')
    if page:
        suggestions.append('Previous page')
    if subset and conversation.persona != 'chidi':
        suggestions.append('Explain ' + subset[0])
    if not rows:
        example = '“bid” or “planning”' if conversation.persona == 'tola' else '“invoice”'
        return Reply(f'I couldn’t match that topic. Try one word, such as {example}, or ask for the complete process list.',
                     suggestions=['Show all processes', 'What can I start?'])
    info = [f"Here are {page*PAGE+1}–{page*PAGE+len(subset)} of {len(rows)}. Ask about a number to see the inputs "
            'and how work begins. I’ll check your access before opening anything.']
    for index, pid in enumerate(subset, 1):
        title, _, handoff = available[pid]
        code = '' if conversation.persona == 'chidi' else ' · ' + pid
        info.append(f"{index}. {title}{code}" + (' · Source event' if handoff else ''))
    return Reply('\n'.join(info), state=dict(mode='browse', page=page, options=subset, search=search, automatic=automatic),
                 title=GROUP[conversation.persona] + ' processes', status='Process guide',
                 metrics=[metric('Matching processes', len(rows)), metric('From a source event', sum(available[p][2] for p in rows))],
                 suggestions=[*suggestions, 'What can I start?'])


def _explain(conversation, pid):
    from .chat_line_inputs import catalogue as starts
    from .chat_lines import choices
    title, line, handoff = catalogue(conversation.persona)[pid]
    entry = routes()[pid]
    inputs = entry['entry_gate']['business_inputs_to_validate']
    suggestions, parts = [], []
    if handoff:
        guide = trigger_guide(pid)
        if pid in native_stations.no_handoff_processes():
            parts.append(f'This step belongs to {guide["screen"]}. It follows the source record directly.')
        else:
            parts.extend([f'This begins from a saved record in {guide["screen"]}.', guide['action']])
            if conversation.persona != 'chidi':
                suggestions.append('Track ' + pid)
        related = {'F02': 'Show QuickBooks trial balance', 'F04': 'Capture a reporting adjustment',
                   'F05': 'Generate management accounts', 'F06': 'Show QuickBooks balance sheet',
                   'F08': 'Show QuickBooks balance sheet', 'F10': 'Compare management accounts',
                   'F11': 'Capture budget version', 'F14': 'Generate business unit financials',
                   'F15': 'Generate business unit financials', 'F19': 'Allocate staff costs by headcount', 'F20': 'Prepare shared-service allocation',
                   'F24': 'Build BU comparison', 'F25': 'Build BU comparison',
                   'F26': 'Build BU comparison', 'F28': 'Client usage intake',
                   'F31': 'Show contract register', 'F32': 'Show my invoices', 'F33': 'Show progress packets', 'F34': 'Prepare an invoice',
                   'F27': 'Request restatement', 'F35': 'Request HR disclosure',
                   'F36': 'Capture forecast scenario', 'F37': 'Capture forecast scenario',
                   'F38': 'Capture forecast scenario', 'F40': 'Show forecast runs', 'F41': 'Show forecast runs',
                   'F42': 'Roll forward forecast', 'F43': 'Show forecast runs', 'F45': 'Show contract register',
                   'P12': 'Complete a milestone', 'P17': 'Start planning', 'P18': 'Start planning',
                   'P21': 'Start planning', 'P25': 'Start planning', 'P27': 'Draft meeting minutes',
                   'P38': 'Draft meeting minutes', 'P54': 'Show open issues', 'P56': 'Request a change',
                   'P58': 'Show my work', 'P63': 'Check release readiness'}.get(pid)
        if related:
            suggestions.insert(0, related)
    references = {
        'F31': 'Show contract preparation #…',
        'F41': 'Show forecast actuals for work #… in YYYY-MM',
        'F43': 'Draft forecast report for run #…',
        'F45': 'Draft contract terms from evidence #…',
    }
    if pid in references:
        parts.append(f"To continue here, replace … with the record number in “{references[pid]}”.")
    if pid == 'P34':
        suggestions.insert(0, 'Complete a milestone')
        parts.append('PMO records completion and hands the billing evidence to Finance.')
    elif line and line in starts(conversation.persona):
        if line in dict(choices(conversation)):
            prompt = 'Start ' + pid
            if conversation.persona == 'chidi':
                prompt = line_request(conversation, prompt) or starts(conversation.persona)[line]
            suggestions.insert(0, prompt)
            parts.append(f'To open the intake here, say “{starts(conversation.persona)[line]}”.')
        else:
            parts.append('This intake isn’t available for your current role and project access.')
    elif line == 'finance-payroll/v1':
        parts.append('HR owns the payroll handoff. Only the named recipient can open a released staff-cost report.')
    if inputs:
        parts.append('Have these ready\n' + '\n'.join('• ' + str(value) for value in inputs[:6]))
    if entry['human_reserved_decisions']['source_responsibilities']:
        parts.append(entry['human_reserved_decisions']['source_responsibilities'][0])
    return Reply('\n\n'.join(parts), state=dict(mode='guide', pid=pid), title=title,
                 status=pid + ' · Process guide', suggestions=[*suggestions, 'What can I start?', 'Show all processes'])


def _authorized(conversation, work):
    return (work.native_station.process in catalogue(conversation.persona)
            and cases(conversation).filter(pk=work.case_id).exists())


def _tracker_rows(conversation, pid, page):
    def load():
        ids = [p for p, (_, _, handoff) in catalogue(conversation.persona).items() if handoff]
        query = stations.candidates(conversation.actor).filter(
            case__in=cases(conversation), native_station__process__in=[pid] if pid else ids).order_by('-pk')
        work = list(query[page*PAGE:page*PAGE+PAGE+1])
        rows = []
        for item in work[:PAGE]:
            try:
                _, receipt = stations.observe(conversation.actor, item)
            except ACCESS:
                continue
            rows.append(dict(pk=item.pk, project=workspace_name(item.case), process=item.native_station.process,
                             status=item.get_status_display() if hasattr(item, 'get_status_display') else item.status,
                             receipt=bool(receipt), revision=item.revision))
        return rows, len(work) > PAGE
    return cache_read(conversation, ('handoff_rows', pid, page), load)


def _tracker(conversation, pid, q, previous):
    if pid and pid in native_stations.no_handoff_processes():
        guide = _explain(conversation, pid)
        guide.answer = 'This process uses its source record. There is no separate review queue for it.\n\n' + guide.answer
        return guide
    if pid and not catalogue(conversation.persona)[pid][2]:
        guide = _explain(conversation, pid)
        guide.answer = 'This process runs on an active line. Ask for its work number or say “Show my work”.\n\n' + guide.answer
        guide.suggestions.insert(0, 'Show my work')
        return guide
    page = _page(q, previous)
    rows, more = _tracker_rows(conversation, pid, page)
    text = []
    for r in rows:
        status = 'Receipt verified' if r['receipt'] else r['status'].replace('_', ' ').capitalize()
        name = catalogue(conversation.persona)[r['process']][0]
        text.append(f"• {name} · {r['project']} · {status} · Handoff #{r['pk']}")
    if not text:
        text = ['I found no readable handoffs in this check. I can show which source records start them.']
    else:
        text.insert(0, 'These are the latest handoffs I could verify against their source records.')
    suggestions = (['Next handoffs'] if more else []) + [f"Show handoff #{r['pk']}" for r in rows[:2]]
    suggestions.append('Explain ' + pid if pid and conversation.persona != 'chidi' else 'Show all processes')
    return Reply('\n'.join(text), state=dict(mode='tracking', pid=pid, page=page, pin=digest(rows)),
                 title='Department handoffs', status='More to check' if more else 'Checked',
                 links=[link(f"Handoff #{r['pk']}", f"/work/{r['pk']}") for r in rows[:4]], suggestions=suggestions)


def _packet(conversation, number):
    def load():
        work, _, _ = stations.read_work(conversation.actor, number)
        if not _authorized(conversation, work):
            raise PermissionDenied
        data = invoke(conversation.actor, handoffs.detail, number)
        return data, digest(data)
    return cache_read(conversation, ('handoff_packet', number), load)


def _detail(conversation, number, q, question, previous):
    data, pin = _packet(conversation, number)
    state = dict(mode='detail', id=number, pin=pin)
    review, retry, ack = data['source_review'], data['coordinator_retry'], data['finance_acknowledgement']
    eligible = [action for action, available in [('review', review), ('retry', retry), ('acknowledge', ack)] if available]
    if data['process'] in native_stations.no_handoff_processes():
        eligible = []
    if previous.get('mode') == 'detail' and previous.get('id') == number and not re.search(REFERENCE, q):
        action = previous.get('action') or next((a for a in eligible if ACTIONS[a][0].lower() == q), None)
        if action not in eligible:
            raise PermissionDenied
        prepare, confirm = ACTIONS[action]
        step = previous.get('step')
        if step == 'confirm' and q == confirm.lower() and previous.get('pin') == pin:
            if action == 'review':
                invoke(conversation.actor, handoffs.review, number, body=dict(
                    packet_id=review['packet_id'], digest=review['digest'], reason=previous['note']))
            elif action == 'retry':
                invoke(conversation.actor, handoffs.retry, number, retry['check_id'],
                       body=dict(revision=retry['revision'], reason=previous['note']))
            else:
                invoke(conversation.actor, handoffs.acknowledge, number, body=ack)
            return Reply({ 'review': 'Your resolution is on record.', 'retry': 'I requested one fresh coordinator check.',
                           'acknowledge': 'Your receipt is on record.'}[action] + ' I can check the current status now.',
                         title=f'Handoff #{number}', status='Recorded', suggestions=[f'Show handoff #{number}'])
        if action != 'acknowledge' and not step:
            return Reply(f'What reason should I record for “{prepare}” on handoff #{number}?',
                         state=dict(state, action=action, step='note'), title=data['title'], status='Reason needed',
                         suggestions=['Cancel'])
        note = question.strip() if step == 'note' else previous.get('note', '')
        if step == 'note' and (len(note) > 2000 or q in ('yes', 'confirm', confirm.lower())):
            return Reply('Give a reason in your own words, up to 2,000 characters.', state=previous, suggestions=['Cancel'])
        message = f'{prepare} · {data["title"]} · Handoff #{number}'
        if note:
            message += '\n\n' + note
        return Reply(message + f'\n\nSay “{confirm}” to record this exact step.',
                     state=dict(state, action=action, step='confirm', note=note), title=data['title'],
                     status='Your confirmation', suggestions=[confirm, 'Cancel'])
    parts = ['Receipt verified.' if data['receipt'] else 'I found no verified receiving record yet.']
    parts.extend('• ' + line for line in data['evidence'][:10])
    if review:
        parts.extend('• ' + item['issue'] for item in review['findings'])
    return Reply('\n'.join(parts), state=state, title=data['title'], status='Handoff #' + str(number),
                 links=[link('Open work', f'/work/{number}')],
                 suggestions=[*[ACTIONS[a][0] for a in eligible], 'Show handoffs'])


def handle(conversation, question, previous, key, *, hint=None):
    q = _staff_request(conversation, question, previous)
    mode = _intent(q, previous)
    pid = _code(q)
    if mode == 'explain' and not pid:
        index = int(q[-1]) - 1
        options = previous.get('options', [])
        if index < len(options):
            pid = options[index]
    if q in FOLLOW and mode == 'tracking':
        pid = previous.get('pid')
    if (pid or mode == 'explain') and pid not in catalogue(conversation.persona):
        return Reply('Choose a process in this department. I can show the available names and numbers.',
                     suggestions=['Show all processes'])
    try:
        if mode == 'browse':
            return _browse(conversation, q, previous)
        if mode == 'explain':
            return _explain(conversation, pid)
        if mode == 'tracking':
            return _tracker(conversation, pid, q, previous)
        if mode in ('action', 'detail'):
            number = int(re.search(REFERENCE, q)[1]) if mode == 'detail' else previous['id']
            return _detail(conversation, number, q, question, previous)
    except ACCESS:
        return Reply('I couldn’t verify this handoff and your current access. Check the latest record before continuing.',
                     status='Check again', suggestions=['Show handoffs'])
    return Reply('I’ve set that step aside. The source record is unchanged.', suggestions=['Show handoffs'])


def current(conversation, state):
    try:
        if state.get('mode') == 'detail':
            return _packet(conversation, state['id'])[1] == state['pin']
        if state.get('mode') == 'tracking':
            return digest(_tracker_rows(conversation, state['pid'], state['page'])[0]) == state['pin']
    except ACCESS:
        return False
    return True

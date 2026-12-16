"""Follow one authorised item across its real stations, reviews and recovery."""
import re

from django.core.exceptions import PermissionDenied
from django.db.models import F, Q
from django.utils.dateparse import parse_datetime

from apps.core.design_views import discoverable_work
from apps.core.factory_api import work, work_tracking
from apps.core.presentation import workspace_name
from apps.core.workbench import granted
from apps.finance import invoice_numbers
from apps.identity.services import require

from .chat_line_inputs import BID, INVOICE, ISSUE, LEADERSHIP, WEEKLY, catalogue
from .chat_line_tools import (
    BACK, NEXT, ZONE, Unavailable, cache_read, cases, command_text, display, invoke, normal, ordinal,
)
from .chat_types import Reply, link, metric


COMMERCIAL = 'commercial/v1'
RFP = 'rfp-response/v1'  # Existing work only. New received bids move into Costing.
PROPOSAL_GRANTS = ('commercial.read', 'costing.read', 'costing.source.read')
ACCOUNTING = 'finance-accounts/v1'
PRIVATE = 'finance-bu/v1'
LEDGER = 'finance-ledger/v1'
ASSETS = 'finance-ppe/v1'
SCHEDULES = 'finance-schedules/v1'
FORECAST = 'finance-forecast/v1'
FINANCE_PACKETS = (LEDGER, ASSETS, SCHEDULES, FORECAST, PRIVATE)
MINUTES = 'pmo-minutes/v1'
DOCUMENTS = (WEEKLY, LEADERSHIP, MINUTES, 'pmo-escalation/v1')
VERDICTS = ('approve', 'return', 'reject')
ISSUE_ACTIONS = {
    'issue_review': '(?:show|review|check) (?:me )?(?:the |this )?issue (?:record|details|resolution|closure)',
    'close_log': 'close (?:the |this )?issue|(?:record|log|add) (?:the )?(?:(?:qa|pm) )?issue closure(?: entry)?',
    'reopen': 'reopen (?:the |this )?issue',
    'severity': '(?:set|change|classify|update|record) (?:the |this )?(?:issue )?severity',
    'link_issue': '(?:link|attach) (?:an |the |this )?issue to (?:a |the )?milestone|block (?:the )?issue milestone',
    'unlink_issue': '(?:unlink|remove|clear) (?:the |this )?issue milestone(?: block)?',
    'request_update': 'request (?:an )?(?:owner )?update|ask (?:the )?owner|chase (?:an? |the )?(?:owner|update)',
    'acknowledge': 'acknowledge', 'progress': 'record (?:issue )?progress|update (?:this |the )?issue|post (?:an )?update',
    'resolve': 'resolve|mark (?:this |the )?issue resolved', 'assign': 'assign|reassign|change (?:the )?owner',
    'restart': 'restart (?:the )?(?:investigation|issue)',
}
# Commands that name a specific station even without a previous work card.
TRANSITIONS = {
    MINUTES: {
        'renew_notes': (r'(?:replace|renew|refresh|reupload|resupply|add|upload) (?:the |this |these |fresh |new )*'
                        r'(?:meeting|minutes) notes(?: again)?'),
        'show_notes': r'(?:show|review|check|read|inspect) (?:me )?(?:the |my |these )?(?:meeting|minutes) notes',
        'confirm_minutes': r'(?:confirm|check|record) (?:the )?(?:meeting details|meeting decisions|minutes details)',
    },
    'engagement/v1': {
        'assign': r'assign (?:the |a )?(?:project manager|engagement manager|pm)',
        'register': r'register (?:the |this |a )?(?:project|engagement)',
        'details': r'(?:save|confirm|record) (?:the |this )?(?:engagement|project) details',
        'preview': r'(?:show|review|check) (?:the |this )?engagement details',
    },
    'planning/v1': {
        'attach_agreed_plan': r'(?:attach|upload|add) (?:the )?(?:agreed|signed|approved) (?:project )?plan',
        'save_plan': (r'(?:edit|update|revise|change|reset|restore) (?:the |my |this |tola s )?(?:project |delivery )?plan|'
                      r'(?:edit|change|set|add|insert|move|remove|delete|reorder|rename) (?:the |a |this |new )*'
                      r'(?:(?:project |delivery )?plan )?phases?|move (?:a |the )?billing stage'),
        'confirm_plan': r'confirm (?:the |this )?(?:project |delivery )?plan',
        'agree_baseline': r'(?:agree|adopt|confirm) (?:the |this )?(?:signed |project )?baseline',
        'prepare_readiness': r'prepare planning readiness',
        'handoff': r'hand (?:over )?planning to delivery|planning handoff',
        'preview': r'(?:show|check|review) (?:me )?(?:the |this )?(?:project plan|delivery plan|plan phases|planning details|planning packet|baseline)',
    },
    'delivery-release/v1': {
        'exit': r'(?:review|show|check) (?:the )?planning exit',
        'approve': r'approve (?:the )?planning exit',
        'return': r'return (?:the )?planning exit',
        'reject': r'reject (?:the )?planning exit',
        'preview': r'(?:show|review) (?:the )?(?:release|delivery) (?:checks|gates)',
        'capture_gate': r'(?:record|capture|add) (?:the |a )?(?:release )?gate (?:evidence|record|source)',
        'capture_source': r'(?:record|capture|add) (?:the |a )?delivery (?:evidence|source)',
        'verify_gate': r'verify (?:the |a )?(?:release )?gate(?: evidence| record| source)?',
        'verify_source': r'verify (?:the |a )?delivery (?:evidence|source)',
        'observe_release': r'(?:record|capture|log) (?:the |a )?(?:release observation|delivery release)',
        'workaround': r'link (?:the |a )?(?:client |planning )?workaround',
        'record_glpi_request': r'record (?:the )?(?:release|glpi) request',
        'record_progress': r'record (?:the )?delivery progress',
        'prepare_readiness': r'prepare release readiness',
        'reassess_release': r'reassess (?:the |this )?(?:changed |verified |prior )?(?:delivery|release) (?:evidence|readiness|checks|gates)',
    },
    'delivery-handover/v1': {
        'support_sources': r'(?:correct|replace|update|edit) (?:the |this )?(?:support )?handover (?:inputs|sources|documents)',
        'support_replies': r'(?:show|review|check|read) (?:the )?support (?:handover )?(?:repl(?:y|ies)|responses?)',
        'support_record': r'(?:record|capture|correct|log) (?:the |a )?support (?:handover )?(?:reply|response)',
        **{v: rf'{v} (?:the |this )?(?:support )?handover' for v in VERDICTS},
        'preview': r'(?:show|read|review) (?:the )?(?:support )?handover',
        'publish_support': r'publish (?:the )?(?:support )?handover',
        'acknowledge_support': r'acknowledge (?:the )?(?:support )?handover',
    },
}
INFORMATION = {
    'info_preview': 'check (?:the )?missing invoice information|what s missing (?:for|from|on) (?:the |this )?invoice|'
                    'show (?:me )?(?:the |this )?invoice request|missing invoice (?:information|evidence|records)',
    'info_claim': 'claim (?:the |this )?invoice (?:information )?request',
    'info_release': 'release (?:my |the |this )?invoice (?:information )?claim',
    'info_provide': '(?:supply|provide|add) (?:the |this )?(?:requested )?invoice (?:information|evidence)',
    'info_recheck': 'recheck (?:the |this )?invoice (?:routing|responsibility|assignment)',
}
RECOVERY = {
    'observations': r'(?:show|check|review|list) (?:me )?(?:the |my |this )?(?:invoice )?delivery (?:observations?|proofs?)',
    'record_observation': r'(?:record|log|add|capture) (?:a |the |my |this )?(?:invoice )?(?:delivery (?:observation|finding|outcome)|what happened to (?:the )?delivery)',
    'invoice_recheck': r'(?:request|retry|repeat|restart|run|rerun) (?:a |one |the |this )?(?:fresh |paused )?invoice (?:source |coordinator )?check|'
                       r'recheck (?:this |the )?invoice sources?',
}
OPERATIONS = {
    **INFORMATION,
    'export_income': r'export (?:the |this )?(?:reviewed )?income (?:schedule )?adjustment',
    'observe': '(?:record|supply|add) (?:the |a |this )?ledger observation',
    'recheck_ledger': 'recheck (?:the |this )?ledger (?:reference|investigation|check)',
    'restart_ledger': 'restart (?:the |this )?ledger (?:reference|investigation|check)',
    'revoke': 'revoke (?:the |this )?(?:approval|decision)',
    'record_sent': 'record (?:the )?(?:client delivery|sent report|sent minutes)',
    'answer_client': 'record (?:the )?client (?:answer|reply|response)',
    'request_review': 'request (?:a |an independent )?review|submit (?:this |the )?(?:draft |minutes )?for review',
    'proof': 'supply (?:the )?(?:milestone )?proof|attach (?:the )?(?:milestone )?(?:proof|evidence)|claim proof',
    'reference': 'set (?:the )?billing reference|add (?:a )?billing reference',
    'invoice_findings': 'invoice (?:source )?findings|billing findings|invoice (?:source )?questions',
    'release_invoice': 'send (?:the |my |this |an )?invoice|release (?:the |this )?invoice|issue (?:the |this )?invoice',
    'prepare_weekly': 'prepare (?:the |this )?weekly draft|redraft (?:the |this )?weekly report|write this update',
    'claim': 'claim|take (?:this |the )?review',
    'return': 'return|send (?:it |this )?back', 'approve': 'approve|sign off', 'reject': 'reject|decline',
    'preview': 'show (?:me )?(?:the |this )?(?:draft|review packet|report text|minutes|deck)|'
               'preview|download (?:the )?(?:weekly|approved|client|deck)|read (?:the )?(?:report|minutes)|'
               'review (?:this |the |my )?(?:invoice|report|draft|weekly|leadership|minutes)|'
               '(?:show|review|check) (?:me )?(?:the |this )?(?:ledger (?:reference|observation|check)|income schedule|'
               'inventory schedule|fixed asset schedule|forecast scenario|bu aggregate|business unit aggregate)',
    'reconcile': 'reconcile|check (?:the )?original delivery|verify delivery',
    'pause': 'pause|hold (?:this |the )?work', 'cancel': 'cancel|stop',
    'resume': 'resume|restart (?:this |the )?work', 'continue': 'continue|keep going|run (?:in )?(?:the )?background',
}
CONTROLS = {
    'pause': ('Confirm pause', 'I’ll pause background steps for this work. Anything already in flight may still finish.',
              'I recorded your request to pause background work.'),
    'continue': ('Confirm continue', 'I’ll ask the coordinator to continue through the next authorised steps.',
                 'The coordinator has your request to continue.'),
    'cancel': ('Confirm stop', 'I’ll request a stop. This can’t undo work, decisions or deliveries already recorded.',
               'Your stop request is recorded.'),
    'resume': ('Confirm resume', 'I’ll request resumption using the current records and controls.',
               'Your resume request is recorded.'),
    'reconcile': ('Confirm reconciliation', 'I’ll check the original effect and its receipts before any retry.',
                  'I ran the original-effect check. Check progress for the current delivery state.'),
}


def work_ref(text):
    # IDs in evidence, signer references or a pasted note can never pick the work.
    text = command_text(text)
    result = re.search(r'(?:\bwork(?:\s+item)?\s*(?:no\.?|number|#)?\s*|(?:^|\s)#)([1-9]\d{0,18})\b', text, re.I)
    if result and int(result[1]) <= 2**63 - 1:
        return int(result[1])


def ledger_reference(text):
    """An external reference is opaque. Even '#37' here cannot select factory work 37."""
    match = re.fullmatch(r'(?:(?:please|chidi,?|can you|could you|would you) )*'
                         r'(?:show|check|review|inspect)(?: me)? (?:the |this )?(ledger )?'
                         r'reference\b(?: number)?\s*#?\s*([a-z0-9][a-z0-9_.:-]{0,99})',
                         text.strip().rstrip('.!?'), re.I | re.ASCII)
    if match and (match[1] or re.fullmatch(r'20\d\d-\d\d-\d+', match[2])):
        return match[2]
    return ''


def _ledger_matches(actor, rows, reference):
    from django.db.models import Exists, OuterRef
    from django.db.models.fields.json import KeyTextTransform
    from apps.finance.models import LedgerLineage

    # Restrict discovery before offering any choice. A match still goes through
    # bound() and the native ledger detail read before a packet can be shown.
    allowed = granted(actor, ('case.read', 'finance.read', 'ledger.read', 'ledger.private.read'))
    records = LedgerLineage.objects.filter(case_id=OuterRef('case_id'), identity=OuterRef('source_key'),
                                           payload__source_reference=reference)
    return rows.alias(source_key=KeyTextTransform('identity', 'request')).filter(
        Exists(records), definition=LEDGER, case__in=allowed)


def pmo_output(q, previous):
    """Resolve a named document or an unambiguous follow-up, never an arbitrary project's latest file."""
    from .chat_line_reports import WEEK, LEADERSHIP as LEADERSHIP_NAME
    read = (r'\b(?:show|read|review|view|see|open|display|pull up|download|export|get|give|save a copy of) '
            r'(?:(?:me|the|a|my|our|this|that|current|latest|approved|final|exact|copy of) )*')

    def asks(pattern):
        return bool(re.search(read + r'(?:' + pattern + r')\b', q))

    if asks(WEEK + r'|weekly (?:power ?point|deck|pptx)|friday report|client (?:weekly |status )?(?:report|update)'):
        return WEEKLY, 'preview'
    if asks(LEADERSHIP_NAME + r'|monthly executive update'):
        return LEADERSHIP, 'preview'
    if asks(r'meeting minutes|minutes of (?:the )?meeting'):
        return MINUTES, 'preview'
    if asks(r'(?:signed|client signed) (?:sow|(?:statement|scope) of work)'):
        return COMMERCIAL, 'sow_status'
    if asks(r'sow|(?:statement|scope) of work|proposal'):
        return COMMERCIAL, 'preview'
    if asks(r'(?:bid|rfp) (?:submission|(?:pack )?pdf)'):
        return RFP, 'submission'
    if asks(r'(?:support )?hand ?over'):
        return 'delivery-handover/v1', 'preview'
    if asks(r'(?:project )?archive'):
        return 'delivery-archive/v1', 'preview'
    if asks(r'(?:emergency|incident) report'):
        return 'pmo-emergency/v1', 'preview'
    if asks(r'(?:power ?point|pptx|deck)'):
        return WEEKLY, 'preview'
    if asks(r'report|it|file|document|pdf|draft'):
        line = previous.get('line')
        if previous.get('work_id'):
            if line in DOCUMENTS or line in (COMMERCIAL, 'pmo-emergency/v1'):
                return line, 'preview'
            if line == RFP and previous.get('action') == 'submission':
                return RFP, 'submission'
    return '', ''


def transition(q, persona='tola', previous=None):
    from .chat_line_costing import ACTIONS as costing
    if persona == 'chidi':
        if re.search(r'\b(?:show|check|review|open|see) (?:me )?(?:the |this )?invoice (?:stations?|steps?|progress)\b', q):
            return INVOICE, 'stations'
        if re.search(r'\b(?:show|check|review) (?:my |our |the )?(?:commercial |costing )?proposals?\b', q):
            return COMMERCIAL, 'preview'
        for step in ('approvals', 'preview', 'discount', *VERDICTS):
            if re.search(r'\b(?:' + costing[step] + r')\b', q):
                return COMMERCIAL, step if step in VERDICTS else 'preview'
        return '', ''
    from . import chat_line_bid_answers as answers, chat_line_bid_delivery as dispatch, chat_line_bid_prices as prices, chat_line_bid_review as bid
    from . import chat_line_emergency as emergency, chat_line_changes as changes, chat_line_escalations as escalations
    from .chat_line_reports import WEEKLY_STEPS, LEADERSHIP_STEPS
    from .chat_line_chasing import ACTIONS as messages
    from . import chat_line_delivery as delivery, chat_line_closure as closure, chat_line_archive as archive
    bid_steps = {**answers.ACTIONS, **prices.ACTIONS, **bid.ACTIONS, **dispatch.ACTIONS}
    for name, operations in {ISSUE: messages, WEEKLY: WEEKLY_STEPS, LEADERSHIP: LEADERSHIP_STEPS,
                             RFP: bid_steps, COMMERCIAL: costing, emergency.LINE: emergency.ACTIONS,
                             changes.LINE: changes.ACTIONS, closure.LINE: closure.ACTIONS, escalations.LINE: escalations.ACTIONS,
                             archive.LINE: archive.ACTIONS, **delivery.ACTIONS, **TRANSITIONS}.items():
        for action, pattern in operations.items():
            if re.search(r'\b(?:' + pattern + r')\b', q):
                return name, action
    return pmo_output(q, previous or {})


def invoice_question(q, previous):
    """Questions about a send or a payment must never propose a new one."""
    if re.search(r'\b(?:psl inv|invoices|quickbooks|reports?|correction|replacement|reminders?)\b', q):
        return ''
    in_context = previous.get('line') == INVOICE and previous.get('work_id')
    if not (re.search(r'\binvoice\b', q) or in_context and re.search(
            r'\b(?:it|this|client|customer|payments?|sent|balance|outstanding|overdue|owed)\b', q)):
        return ''
    if re.search(r'\b(?:history|timeline|payment records|delivery attempts|send attempts)\b', q):
        return 'invoice_history'
    if re.match(r'^(?:(?:please|can you tell me|do you know|tell me) )*'
                r'(?:did|was|is|have|has|were|does|are|when|how|what|who|which|where)\b', q) and re.search(
            r'\b(?:pay|paid|payments?|received|balance|due|outstanding|overdue|owe|owed|paid off|approved|issued|'
            r'send|sent|emailed|delivered|delivered yet|left to pay|client receive)\b', q):
        return 'invoice_history'
    return ''


def recovery(q):
    return next((name for name, pattern in RECOVERY.items() if re.search(r'\b(?:' + pattern + r')\b', q)), '')


def command(q, line, previous, *, explicit=False):
    requested = recovery(q)
    if requested:
        return requested
    if not (line or explicit or previous.get('work_id') or re.search(r'\b(?:work|review|billing reference|milestone proof|invoice)\b', q)):
        return ''
    expected = line or previous.get('line')
    patterns = {**ISSUE_ACTIONS, **OPERATIONS} if expected == ISSUE else OPERATIONS
    for action, pattern in patterns.items():
        if re.search(r'\b(?:' + pattern + r')\b', q):
            return action
    return ''


def plan(f, previous, hint):
    q = normal(command_text(f.text))
    line = f.state.get('line')
    pk = work_ref(f.text)
    action = command(q, line, previous, explicit=bool(pk)) if f.state['flow'] == 'action' else ''
    if f.state['flow'] == 'action' and action not in RECOVERY:
        inquiry = invoice_question(q, previous) if f.conversation.persona == 'chidi' else ''
        forced_line, step = (INVOICE, inquiry) if inquiry else transition(q, f.conversation.persona, previous)
        if step == 'bid_outcome' and previous.get('line') == RFP and (
                not pk or pk == previous.get('work_id')) and not f.raw.get('project'):
            forced_line, step = RFP, 'outcome'
        if step:
            f.state['line'] = line = forced_line
            action = step
    if not pk and type(hint.get('work_id')) is int and 0 < hint['work_id'] <= 2**63 - 1:
        if re.search(r'\b' + str(hint['work_id']) + r'\b', q):
            pk = hint['work_id']
    if not pk and previous.get('work_id') and (not line or previous.get('line') == line):
        if not f.raw.get('project') and not re.search(r'\b(?:my|all|another|different|other|list|invoices|issues)\b', q):
            pk = previous['work_id']
    if f.conversation.persona == 'tola' and line == BID:
        # Fresh bid intake is a project receipt. Existing work IDs belong to the response line.
        f.state['line'] = line = RFP
    if (f.conversation.persona == 'tola' and action in ('preview', 'submission', 'sow_status')
            and re.search(r'\b(?:download|export|copy of|pdf|power ?point|pptx|deck)\b', q)):
        f.state['export'] = True
        if line == RFP and re.search(r'\bapproved\b', q):
            f.state['approved_copy'] = True
        if line == COMMERCIAL and re.search(r'\bsigned\b', q):
            f.state['signed_copy'] = True
    f.state.update(action=action, work_id=pk, request_key=f.key)
    if not line and (action in INFORMATION or action in ('proof', 'reference', 'invoice_findings', 'invoice_recheck', 'release_invoice')):
        f.state['line'] = INVOICE
    if action == 'message_release' and 'schedule' in q:
        f.state['schedule_message'] = True
    if action == 'save_plan':
        from .chat_line_plan import seed
        seed(f)
    if action == 'prepare_weekly':
        f.state['line'] = WEEKLY
    if not pk:
        f.state['search'] = f.raw.pop('project', '')[:120]


def scope(conversation, line=''):
    rows = discoverable_work(conversation.actor).filter(case__in=cases(conversation))
    # Finance can be the third proposal approver. This grants no costing intake
    # or authoring. Only explicit proposal enquiries include commercial rows.
    if line == COMMERCIAL and conversation.persona == 'chidi':
        return rows.filter(definition=COMMERCIAL, case__in=granted(conversation.actor, PROPOSAL_GRANTS))
    lines = set(catalogue(conversation.persona)) - {BID}
    if conversation.persona == 'tola':
        lines.add(RFP)
    elif conversation.persona == 'chidi' and line in (None, '', INVOICE):
        # Work discovery alone does not grant access to a registered invoice.
        # The history check uses the same filter as the original choice list.
        financial = granted(conversation.actor, ['finance.read'])
        rows = rows.filter(Q(invoice__isnull=True) | Q(
            case__in=financial, invoice__case_id=F('case_id'), invoice__preparation__case_id=F('case_id')))
    return rows.filter(definition__in=lines)


def bound(conversation, pk):
    def load():
        record = work.bound_work(conversation.actor, pk)
        if record.definition == COMMERCIAL and conversation.persona == 'chidi':
            for grant in PROPOSAL_GRANTS:
                require(conversation.actor, record.case, grant)
        elif record.definition == RFP and conversation.persona == 'tola':
            require(conversation.actor, record.case, 'rfp.read')
        elif record.definition not in catalogue(conversation.persona):
            raise PermissionDenied
        if not cases(conversation).filter(pk=record.case_id).exists():
            raise PermissionDenied
        if record.definition == PRIVATE:
            _, _, flags = work.observed_work(conversation.actor, pk)
            if flags.get('recipient_only'):
                raise PermissionDenied
        return record
    return cache_read(conversation, ('work', pk), load)


def current(conversation, state):
    if state.get('work_id'):
        row = bound(conversation, state['work_id'])
        if state.get('line') != row.definition or state.get('case_id') != str(row.case_id):
            return False
        if state.get('escalation_decision'):
            if row.definition != 'pmo-escalation/v1':
                return False
            require(conversation.actor, row.case, 'issue.escalation_decide')
        if 'invoice_target' in state and state.get('flow') == 'track':
            from .chat_line_invoice_summary import current_target
            if row.definition != INVOICE or state['invoice_target'] != current_target(conversation, row):
                return False
        if state.get('handover_preview'):
            from apps.documents.contracts import digest
            from .chat_line_support import review_packet
            if row.definition != 'delivery-handover/v1' or cache_read(conversation, ('handover', row.pk),
                    lambda: digest(review_packet(conversation.actor, row))) != state['handover_preview']:
                return False
        if state.get('change_document'):
            from .chat_line_changes import controlled_document
            purpose, pk, signature = state['change_document']
            if row.definition != 'pmo-change/v1' or cache_read(
                    conversation, ('change_document', row.pk, purpose, pk),
                    lambda: controlled_document(conversation.actor, row, purpose, pk).payload_sha256) != signature:
                return False
        if state.get('go_live_document'):
            from .chat_line_delivery import document
            pk, signature = state['go_live_document']
            if row.definition != 'delivery-go-live/v1' or cache_read(
                    conversation, ('go_live_document', row.pk, pk),
                    lambda: document(conversation.actor, row, pk).payload_sha256) != signature:
                return False
        if state.get('release_reassessment'):
            from .chat_line_release import reassessment
            proposal = cache_read(conversation, ('reassess_release', row.pk),
                                  lambda: reassessment(conversation.actor, row))
            if not proposal or proposal['pin'] != state['release_reassessment']:
                return False
        if state.get('release_options'):
            from apps.documents.contracts import digest
            from .chat_line_release import choices
            dossier_id, step, fingerprint = state['release_options']
            if row.definition != 'delivery-release/v1' or dossier_id != row.request['dossier'] or cache_read(
                    conversation, ('delivery', row.pk, step),
                    lambda: digest(choices(conversation.actor, row.case, dossier_id, step))) != fingerprint:
                return False
        if state.get('closure_head') and row.source_head_id != state['closure_head']:
            return False
        if state.get('invoice_retry'):
            from .chat_line_recovery import retry_pin
            if row.definition != INVOICE or cache_read(conversation, ('retry', row.pk),
                    lambda: retry_pin(conversation.actor, row)) != state['invoice_retry']:
                return False
        if state.get('specialist'):
            from .specialist_packets import review_for
            review = review_for(row, conversation.actor)
            if not review or [review['packet'], review['digest']] != state['specialist']:
                return False
        return True
    options = state.get('option_works', [])
    line = state.get('line')
    if options and state.get('ledger_reference'):
        matches = _ledger_matches(conversation.actor, scope(conversation, LEDGER), state['ledger_reference'])
        return line == LEDGER and matches.filter(pk__in=options).count() == len(options)
    return not options or cache_read(conversation, ('works', line, tuple(options)),
                                     lambda: scope(conversation, line).filter(pk__in=options).count() == len(options))


def title(row):
    label = work.titled(row)
    name = workspace_name(row.case)
    return label if name in label else f'{name} · {label}'


def _period_matches(actor, row, period):
    if row.definition == ASSETS:
        from apps.workflows import factory_ppe
        register, _ = factory_ppe.source(row, actor)
        return register.payload['period_end'][:7] == period
    if row.definition == PRIVATE:
        from apps.workflows import factory_bu
        factory_bu.source(row, actor)
        return row.request['scope']['period'] == period
    if row.definition == ACCOUNTING:
        from apps.workflows import factory_accounting
        require(actor, row.case, 'finance.read')
        source = factory_accounting.source_for(row)
        return {r.get('period') for r in source.batch.rows} == {period}
    return False


def select(f):
    line = f.state.get('line')
    pk = f.state.get('work_id')
    if not pk and line == PRIVATE:
        # BU work is intentionally absent from general discovery. Do not list
        # private projects or guess which aggregate belongs to this person.
        if f.waiting == 'private_work':
            pk = work_ref(f.text) or work_ref('work ' + f.text.strip())
        if not pk:
            f.ask('private_work', 'Which business-unit work number should I check? '
                  'Use the number on the work item. I’ll check your access to that exact record.',
                  suggestions=['Cancel'])
    if not pk:
        f.title = 'Follow work'
        queryset = scope(f.conversation, line)
        billing = f.conversation.persona == 'chidi' and line in (None, '', INVOICE)
        if billing:
            queryset = queryset.select_related('invoice__invoiceissue__number')
        if line:
            queryset = queryset.filter(definition=line)
        if line == LEDGER and f.state.get('ledger_reference'):
            queryset = _ledger_matches(f.actor, queryset, f.state['ledger_reference'])
        term = f.state.get('search', '')
        if f.waiting == 'work' and normal(f.text) not in NEXT | BACK | {'check again'} and ordinal(f.text) is None:
            term = f.text.strip()[:120]
            f.state['search'] = term
        if term:
            names = Q(case__title__icontains=term) | (~Q(definition=INVOICE) & Q(request__reference__icontains=term))
            if billing:
                names |= Q(request__reference__icontains=term) | Q(invoice__reference__icontains=term)
                names |= Q(invoice__invoiceissue__number__number__icontains=term)
            narrowed = queryset.filter(names)
            if narrowed.exists():
                queryset = narrowed
                if f.waiting != 'work':
                    f.raw['work'] = term
            elif f.waiting != 'work':
                f.raw['work'] = term
        rows = []
        for row in queryset.order_by('-updated_at', '-pk')[:120]:
            reference = (row.request.get('reference') or '') if billing or row.definition != INVOICE else ''
            invoice = invoice_numbers.reference(row.invoice) if billing and row.invoice_id else ''
            alias = row.invoice.reference if billing and row.invoice_id else ''
            ref = invoice or reference
            label = f'{title(row)} · {ref} · #{row.pk}' if ref else f'{title(row)} · #{row.pk}'
            rows.append((row.pk, label, row.case.title, reference, invoice, alias, f'work {row.pk}'))
        if not rows and line == RFP:
            f.reply('I couldn’t find an existing bid response in this scope. Check the received file and team inputs '
                    'before preparing a response. I haven’t opened a new bid.', 'Bid response needed',
                    suggestions=['Show received bid document', 'Show bid team inputs'])
        if not rows and f.state.get('ledger_reference'):
            raise Unavailable('I can’t find that exact reference among the ledger checks I can open. '
                              'Check the reference, or use the work number if capture is still pending.')
        if not rows:
            raise Unavailable('I couldn’t find matching work in these projects. Try another project or ask “What can I start?”')
        if f.waiting != 'work' and not term:
            query = ' ' + normal(f.text) + ' '
            named = [r for r in rows if any(x and len(normal(x)) >= 3 and ' '+normal(x)+' ' in query for x in r[2:6])]
            if len(named) == 1:
                f.raw['work'] = named[0][1]
        f.state['option_works'] = [r[0] for r in rows]
        pk = f.choose('work', 'Work', rows, prompt='Which item? Give me its project, reference or the number below.')
        f.facts.pop()
        f.state.pop('option_works', None)
    row = bound(f.conversation, pk)
    if line and row.definition != line:
        raise PermissionDenied
    if period := f.state.get('requested_period'):
        if not _period_matches(f.actor, row, period):
            raise Unavailable(f'I can’t verify this work for {period}. Choose a work number for that month.')
    f.title = title(row)
    f.case = row.case
    f.state.update(work_id=pk, line=row.definition, case_id=str(row.case_id))
    f.facts.append(('Work', f'{f.title} · #{pk}'))
    f.links = [link('Open work', f'/work/{pk}')]
    return row


def tracking_state(state):
    return dict(flow='track', line=state['line'], case_id=state['case_id'], work_id=state['work_id'])


def recorded(f, message, *, suggestions=(), status='Recorded'):
    return Reply(message, title=f.title, status=status, state=tracking_state(f.state),
                 work_id=f.state['work_id'], refresh=True, links=f.links,
                 suggestions=list(suggestions) + ['Check progress'])


def track(conversation, state):
    return track_bound(conversation, state, bound(conversation, state['work_id']))


def track_bound(conversation, state, row, *, history=False):
    actor = conversation.actor
    # A synchronous verification can finish before its queued worker wakes.
    # factory_progress.inspect treats a verified invoice as finished.
    finished = history or (row.definition == INVOICE and row.status == 'verified')
    active = None if finished else getattr(row, 'background_progress', None)
    polling = bool(active and active.status in ('queued', 'running') and not row.cancel_requested)
    if row.definition == INVOICE and conversation.persona == 'chidi' and row.invoice_id:
        from .chat_line_invoice_summary import summary
        invoice = summary(conversation, row, polling=polling, history=history)
        if invoice:
            return invoice
    data = cache_read(conversation, ('track', row.pk), lambda: invoke(actor, work_tracking.tracking, row.pk))
    facts, line = data['facts'], data['line']
    decision = data['station']['key'] == 'decision'
    station = next((s for s in line['stations'] if s['status'] == 'current'), None) if line else None
    name = station['label'] if station else data['station']['name']
    owner = data['owner'] or (station or {}).get('role')
    step = line['next_step']['text'] if line else data['next_step']
    blocked = data['blocker']
    pending = data['uncertain_effects']
    suggestions = []
    if pending:
        message = 'Delivery still needs verification. Check the original operation before trying again.'
        suggestions.append('Reconcile this work')
        if data['can_record_delivery_observation'] and (row.definition != COMMERCIAL or conversation.persona == 'tola'):
            from apps.identity.services import can
            if can(actor, row.case, 'evidence.add'):
                suggestions.append('Record delivery observation')
            suggestions.append('Show delivery observations')
    elif row.status == 'cancelled':
        message = 'Work has stopped. Earlier decisions and delivery receipts remain on record.'
    elif row.definition == INVOICE and facts['verified']:
        message = 'The internal invoice process passed verification. Client delivery and payment require their own records.'
    elif facts['verified']:
        message = ('The owner follow-up passed verification. QA and PM closure are separate checks.'
                   if row.definition == ISSUE else 'The recorded output passed verification.')
    else:
        message = f'{name} is the current step.' + (f' {owner} owns it.' if owner else '')
    if row.definition == INVOICE and conversation.persona == 'chidi' and row.invoice_id:
        from .chat_line_invoice_state import card, read
        panel = read(conversation, row)
        if panel['invoice']:
            return card(conversation, row, panel, polling=polling, recovery=suggestions if pending else (), history=history)
    if blocked:
        message += '\n' + display(blocked)
    if step and display(step) != display(blocked):
        message += '\n' + display(step)
    if row.definition == INVOICE or row.definition in DOCUMENTS:
        states = [('drafted', 'Draft'), ('reviewed', 'Review'), ('approved', 'Approval'),
                  ('sent', 'Delivery'), ('receipt', 'Receipt')]
        if row.definition == INVOICE:
            states = states[:3] + [('sent', 'Internal delivery')]
        confirmed = [label for key, label in states if facts[key] is True]
        if confirmed:
            message += '\nRecorded · ' + ' · '.join(confirmed)
        if row.definition == INVOICE and facts['drafted'] and not facts['sent']:
            message += '\nI don’t see a confirmed receipt from the internal register yet.'
        if row.definition == INVOICE and not facts['drafted'] and not polling:
            from apps.workflows.line_stations import invoice_check
            from .chat_line_recovery import RETRY, retry_pin
            if retry_pin(actor, row):
                suggestions.append(RETRY)
            elif invoice_check(row) == 'review':
                from .specialist_packets import review_for
                if review_for(row, actor):
                    suggestions.append('Show invoice source findings')
            elif blocked:
                suggestions.append('Check missing invoice information')
        if facts['drafted'] and row.definition != INVOICE:
            suggestions.append('Show the draft')
        if row.definition == WEEKLY and not facts['drafted'] and not polling:
            suggestions.append('Prepare the weekly draft')
    if row.definition in FINANCE_PACKETS or row.definition == ACCOUNTING:
        suggestions.append('Show the review packet')
    if row.definition == ACCOUNTING:
        suggestions.append(f'Check accounts progress for work #{row.pk}')
    if row.definition == ISSUE:
        suggestions.append('Show issue details')
    if row.definition == MINUTES and not facts['drafted'] and not facts['verified']:
        suggestions.append('Check meeting details')
    station_links = {RFP: 'Show bid review', 'pmo-emergency/v1': 'Show emergency', 'pmo-change/v1': 'Show change impact',
                     'pmo-escalation/v1': 'Show escalation decision',
                     'delivery-go-live/v1': 'Show go-live report', 'delivery-hypercare/v1': 'Show stability',
                     'delivery-closure/v1': 'Show closure checklist', 'delivery-archive/v1': 'Show archive files',
                     'commercial/v1': 'Show costing', 'engagement/v1': 'Show engagement details', 'planning/v1': 'Show project plan',
                     'delivery-release/v1': 'Show release checks', 'delivery-handover/v1': 'Review handover'}
    if row.definition in station_links:
        suggestions.append(station_links[row.definition])
    metrics = [metric('Work', f'#{row.pk}', name)]
    if data['last_activity']:
        recent = data['last_activity']
        at = parse_datetime(recent['at']).astimezone(ZONE)
        metrics.append(metric('Last activity', at.strftime('%d %b, %H:%M WAT'), recent['kind']))
    status = ('Verified' if facts['verified'] else 'Stopped' if row.status == 'cancelled' else
              'Check delivery' if pending else 'On hold' if blocked else 'Decision needed' if decision else name)
    if not facts['verified'] and row.status != 'cancelled':
        suggestions.append('Check progress')
    return Reply(message, title=title(row), status=status, state=tracking_state(state), work_id=row.pk,
                 links=[link('Open work', f'/work/{row.pk}')], metrics=metrics, suggestions=suggestions,
                 refresh=polling)


def control(f, action, data):
    endpoint = work.control
    available = data['available_control']
    body = dict(expected_revision=data['revision'], action=action)
    if action in ('continue', 'pause'):
        from apps.workflows.factory_progress import ACTIVE
        running = (data.get('progress') or {}).get('status') in ACTIVE
        if (action == 'pause') != running:
            raise Unavailable('Background work is already running.' if running else
                              'No background work is running on this item.')
        endpoint, available = work.background, data['actions']
        body = dict(expected_revision=data['revision'], enabled=action == 'continue')
        action_key = 'background'
    elif action == 'reconcile':
        endpoint, available, action_key = work.action, data['actions'], action
    else:
        action_key = action
    if action_key not in available:
        raise Unavailable(f"I can’t {action} this item in its current state. {data['blocker'] or data['next_step']}")
    phrase, effect, success = CONTROLS[action]
    f.facts.append(('Current state', data['status_label']))
    f.confirm(phrase, body, effect, durable=action == 'reconcile')
    invoke(f.actor, endpoint, f.state['work_id'], body=body)
    return recorded(f, success)


def apply(f):
    if f.state.get('action') == 'escalation_queue' and f.state.get('line') == 'pmo-escalation/v1':
        from .chat_line_escalations import queue
        return queue(f, scope(f.conversation, f.state['line']))
    row = select(f)
    action = f.state.get('action')
    if not action:
        # select() just bound this exact item to the reader and the conversation.
        return track_bound(f.conversation, f.state, row)
    if row.definition == COMMERCIAL and f.conversation.persona == 'chidi':
        from .chat_line_costing import finance_proposal
        return finance_proposal(f, action)
    if action in ('observations', 'record_observation'):
        from . import chat_line_recovery
        return chat_line_recovery.observation(f, row, action)
    if action in CONTROLS:
        return control(f, action, invoke(f.actor, work.detail, row.pk))
    if row.definition == RFP:
        from . import chat_line_bid_answers as answers, chat_line_bid_delivery as dispatch, chat_line_bid_prices as prices, chat_line_bid_review as bid
        if action in dispatch.ACTIONS:
            return dispatch.apply(f, action)
        if action in prices.ACTIONS:
            return prices.pmo(f, action)
        if action in bid.ACTIONS or action == 'preview':
            return bid.apply(f, action, row)
        if action in answers.ACTIONS:
            return answers.apply(f, action)
        raise Unavailable('Ask “Show bid answers” for the steps available on this response.')
    if row.definition in ('delivery-go-live/v1', 'delivery-hypercare/v1'):
        from . import chat_line_delivery
        if row.definition == chat_line_delivery.STABILITY:
            return chat_line_delivery.stability(f, action, row)
        return chat_line_delivery.go_live(f, action, row)
    if row.definition == 'delivery-archive/v1':
        from . import chat_line_archive
        return chat_line_archive.apply(f, action, row)
    if row.definition == 'delivery-closure/v1':
        from . import chat_line_closure
        return chat_line_closure.apply(f, action, row)
    if row.definition == 'pmo-change/v1':
        from . import chat_line_changes
        return chat_line_changes.apply(f, action, row)
    if row.definition == 'pmo-emergency/v1':
        from . import chat_line_emergency
        return chat_line_emergency.apply(f, action, row)
    if row.definition == 'commercial/v1':
        from . import chat_line_costing
        return chat_line_costing.apply(f, action)
    if row.definition in TRANSITIONS:
        from . import chat_line_transitions as steps
        if row.definition == MINUTES and action in ('show_notes', 'renew_notes'):
            from . import chat_line_notes
            return chat_line_notes.apply(f, action)
        if row.definition == MINUTES and action == 'confirm_minutes':
            return steps.confirm_minutes(f)
        if row.definition == steps.ENGAGEMENT:
            return steps.engagement(f, action)
        if row.definition == steps.PLAN:
            return steps.planning_step(f, action, row)
        if row.definition == steps.RELEASE:
            return steps.delivery_step(f, action, row)
        if row.definition == steps.SUPPORT:
            from . import chat_line_support as support
            if action in ('support_record', 'support_replies'):
                return support.replies(f, action == 'support_record')
            if action in ('preview', 'support_sources', *VERDICTS):
                return support.review(f, action, row)
            return steps.handover(f, action)
    if row.definition == ISSUE:
        from .chat_line_reviews import issue_action
        return issue_action(f, action)
    if row.definition in FINANCE_PACKETS:
        from .chat_line_finance import finance_step
        return finance_step(f, action, row.definition)
    if row.definition in (ACCOUNTING, INVOICE):
        from .chat_line_reviews import finance_action
        return finance_action(f, action, row)
    if row.definition in DOCUMENTS:
        from .chat_line_reviews import document_action
        return document_action(f, action)
    raise Unavailable('This item needs a separate decision in its current station. Check progress for the next action.')

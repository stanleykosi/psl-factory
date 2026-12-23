"""Department assistant backed by saved requests and scoped native readers."""
import hashlib
import os
import re
from datetime import datetime, timedelta
from functools import partial
from time import monotonic
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from adapters import openrouter
from adapters.payroll_questions import TOPICS as PAYROLL_REPORT_TOPICS
from apps.core.services import event
from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.identity.factory_access import PERSONA_ROLES, assistant_cases, department_cases, role_managed

from .assistant_links import record_href
from .assistant_models import AssistantConversation, AssistantExecution, AssistantStop, AssistantTurn
from . import assistant_access, assistant_budget, assistant_images


CLAIM_TIMEOUT = timedelta(minutes=5)
EXECUTION_SECONDS = 105
UNSPECIFIED = object()
PERSONAS = {
    'tola': ('Tola', 'Project management', 'factory.read'),
    'chidi': ('Chidi', 'Finance', 'finance.read'),
    'zainab': ('Zainab', 'HR', 'hrfinance.read'),
    'ops': ('Ops', 'System oversight', 'staff.manage'),
}
INSUFFICIENT_EVIDENCE = 'I could not answer from the available records.'
PAYROLL_REPORT_QUESTIONS = tuple(PAYROLL_REPORT_TOPICS.values())
TOTALS_QUESTION = 'What are the approved totals in my received staff-cost report?'


def payroll_questions_for(conversation):
    can_send_metadata = granted(conversation.actor, ['agent.extract']).filter(pk=conversation.case_id).exists()
    if can_send_metadata and not conversation.case.synthetic:
        rule = assistant_access.model_rule(conversation.case, 'zainab')
        can_send_metadata = rule is not None and 'payroll_report' in rule.envelope['value']['sources']
    questions = PAYROLL_REPORT_QUESTIONS if can_send_metadata else ()
    if assistant_access.payroll_disclosure(conversation.case):
        return (*questions, TOTALS_QUESTION)
    return questions


@transaction.atomic
def totals_reply(conversation, publication_id=None):
    from apps.finance.payroll import observe_publication

    sources = payroll_report_sources(conversation, publication_id)
    disclosure = assistant_access.payroll_disclosure(conversation.case)
    if conversation.persona != 'zainab' or not disclosure or not sources:
        raise ValidationError('An approved disclosure and a current received payroll report are required.')
    publication = sources[0]['record']['pk']
    report = observe_publication(conversation.actor, publication)
    fields = assistant_access.payroll_disclosure_fields(conversation.case)
    def amount(value):
        return f"{report['currency']} {value}" if value is not None else 'Unknown'
    parts = [f"Reviewed staff costs for {report['period']}"]
    if 'eligible_total' in fields:
        parts.append(f"Total staff cost: {amount(report['eligible_total'])}")
    if 'by_bu' in fields:
        parts.append("By business unit")
        parts.extend(f"{unit}: {amount(value)}" for unit, value in sorted(report['by_bu'].items()))
    answer = '\n'.join(parts)
    return answer, [dict(sources[0], disclosure=list(disclosure), figures_digest=digest(answer))]


def cases_for(actor, persona):
    if persona == 'zainab':
        from apps.finance.payroll import recipient_workspaces
        from apps.finance.payroll_models import PayrollReportReceipt

        received = PayrollReportReceipt.objects.filter(actor=actor).values('publication__request__case_id')
        report_cases = recipient_workspaces(actor).filter(pk__in=received)
        if role_managed(actor):
            return department_cases(actor, PERSONA_ROLES[persona]).distinct() | report_cases
        hr_cases = granted(actor, ['agent.extract', 'hrfinance.read'])
        return assistant_access.admitted(hr_cases, persona) | report_cases
    if role_managed(actor):
        return assistant_cases(actor, persona)
    actions = ['agent.extract', PERSONAS[persona][2]]
    cases = granted(actor, actions)
    if persona == 'chidi':
        from apps.finance.bu_models import BUReceipt

        received = BUReceipt.objects.filter(actor=actor).values('report__work__case_id')
        aggregate_cases = granted(actor, ['agent.extract', 'bu.read', 'bu.report.read']).filter(pk__in=received)
        cases = cases | aggregate_cases
    return assistant_access.admitted(cases, persona)


def open_cases(actor, persona):
    """The projects an open conversation ("All your projects") covers: exactly the projects this person may ask this
    assistant about through their staff role (members: their assignments; leads: their department). Never wider."""
    from apps.core.models import Case

    if persona not in PERSONAS or not role_managed(actor):
        return Case.objects.none()
    return assistant_cases(actor, persona)


def handoff_cases(conversation, target):
    return open_cases(conversation.actor, target).filter(
        tenant=conversation.case.tenant, synthetic=conversation.case.synthetic)


def handoff_available(conversation, target, destination=None):
    cases = handoff_cases(conversation, target)
    if destination is not None:
        if (destination.actor_id != conversation.actor_id or destination.scope != 'department'
                or destination.persona != target):
            return False
        cases = cases.filter(pk=destination.case_id)
    return cases.exists()


def open_anchor(actor, persona, *, origin=None):
    """Where an open conversation is stored: the organisation home when the person can read it, else their first
    readable project. It holds the conversation's organisation; the answer still reads every project in open_cases."""
    from apps.policy.models import OrganisationRuleSet

    cases = handoff_cases(origin, persona) if origin else open_cases(actor, persona)
    cases = cases.order_by('created_at', 'pk')
    return cases.filter(pk__in=OrganisationRuleSet.objects.values('home_id')).first() or cases.first()


def check(actor, conversation):
    cases = open_cases(actor, conversation.persona) if (
        conversation.scope == 'department') else cases_for(actor, conversation.persona)
    if conversation.actor_id != actor.pk or not cases.filter(pk=conversation.case_id).exists():
        raise PermissionDenied('This conversation is unavailable for your current access.')


def payroll_report_only(conversation):
    if conversation.persona != 'zainab':
        return False
    actor = conversation.actor
    hr = department_cases(actor, 'hr') if role_managed(actor) else assistant_access.admitted(
        granted(actor, ['agent.extract', 'hrfinance.read']), 'zainab')
    return not hr.filter(pk=conversation.case_id).exists()


def payroll_report_sources(conversation, publication_id=None):
    from .payroll import received_report_context

    packet = received_report_context(conversation.actor, conversation.case, publication_id)
    if packet is None:
        return []
    publication = packet['publication_id']
    return [{'label': f'Reviewed staff-cost report {publication}',
             'fact': f'Report version {packet["report_version"]} for {packet["period"]} was received. '
                     'It covers reviewed staff-cost totals by business unit. Open the report for its '
                     'exact figures and the HR question options.',
             'url': record_href('payroll_report', conversation.case_id, publication),
             'record': {'field': 'payroll_report', 'pk': publication}}]


def work_intent(actor, turn_id, definition, case_id=None, *, lock=False):
    turns = AssistantTurn.objects.select_related('conversation__case', 'conversation__actor')
    if lock:
        turns = turns.select_for_update(of=('self',))
    try:
        turn = get_object_or_404(turns, pk=turn_id, conversation__actor=actor, status='answered', next_work=definition)
    except ValidationError:
        raise ValidationError('Open a current suggestion from your Assistant conversation.') from None
    check(actor, turn.conversation)
    if case_id is not None and str(turn.conversation.case_id) != str(case_id):
        raise ValidationError('This suggestion belongs to a different project.')
    if not turn.started_work_id and not turn.transferred_to_id:
        sources, permitted = message_context(turn.conversation, turn.selected_sources or turn.focus, question=turn.question)
        if digest(sources) != turn.context_hash or definition not in permitted:
            raise ValidationError('The suggestion needs a fresh answer before you start work.')
    return turn


def cited_record(turn, field):
    ids = {item['record']['pk'] for item in turn.sources if item.get('record', {}).get('field') == field}
    return ids.pop() if len(ids) == 1 else None


@transaction.atomic
def transfer(actor, turn_id, target):
    if target not in PERSONAS:
        raise PermissionDenied('Choose a department you can use.')
    candidate = AssistantTurn.objects.select_for_update(of=('self',)).select_related(
        'conversation__case', 'conversation__actor').filter(
        pk=turn_id, conversation__actor=actor, status='answered', next_work='assistant:' + target).first()
    if candidate is not None and candidate.operation and candidate.conversation.scope == 'department':
        from . import chat_operations
        from .assistant_presentation import open_conversation
        check(actor, candidate.conversation)
        candidate.conversation.actor = actor
        if not chat_operations.verified(candidate):
            raise ValidationError('The suggestion needs a fresh answer before you pass it on.')
        if not handoff_available(candidate.conversation, target, candidate.transferred_to):
            raise PermissionDenied('This department is unavailable for your current access.')
        if candidate.transferred_to_id:
            return candidate.transferred_to
        anchor = open_anchor(actor, target, origin=candidate.conversation)
        if anchor is None:
            raise PermissionDenied
        conversation = open_conversation(actor, target, anchor, uuid4(), 'department')
        reserve(actor, conversation.pk, uuid4(), candidate.question)
        candidate.transferred_to = conversation
        candidate.save(update_fields=['transferred_to'])
        return conversation
    turn = work_intent(actor, turn_id, 'assistant:' + target, lock=True)
    if not cases_for(actor, target).filter(pk=turn.conversation.case_id).exists():
        raise PermissionDenied('This department is unavailable for your current access.')
    if turn.transferred_to_id:
        destination = turn.transferred_to
        check(actor, destination)
        if (destination.persona != target or destination.scope != 'project'
                or destination.case_id != turn.conversation.case_id):
            raise PermissionDenied
        return destination
    conversation = AssistantConversation.objects.create(actor=actor, case=turn.conversation.case, persona=target)
    # The next department receives the original question and loads its own allowed records.
    reserve(actor, conversation.pk, uuid4(), turn.question)
    turn.transferred_to = conversation
    turn.save(update_fields=['transferred_to'])
    return conversation


def official_rate_source(conversation):
    if conversation.persona != 'tola':
        return []
    actor, case = conversation.actor, conversation.case
    if conversation.scope == 'department':
        cases = open_cases(actor, 'tola').filter(tenant=case.tenant, synthetic=case.synthetic)
        case = granted(actor, ['costing.read', 'costing.source.read']).filter(pk__in=cases.values('pk')).first()
    if case is None:
        return []
    from apps.pmo.official_costing_workbook import assistant_fact

    try:
        official = assistant_fact(actor, case)
    except (PermissionDenied, ValidationError):
        return []
    if official is None:
        return []
    rule, fact = official
    return [{'label': 'Official costing workbook', 'fact': fact, 'url': record_href('rate_card', case.pk),
             'record': {'field': 'rate_card', 'pk': rule.pk}}]


def tool_context(conversation, *, question=''):
    from apps.pmo.bid_sharing import chat_sources

    if payroll_report_only(conversation):
        check(conversation.actor, conversation)
        return payroll_report_sources(conversation), []
    if role_managed(conversation.actor):
        from .department_context import records

        check(conversation.actor, conversation)
        if conversation.persona == 'ops':
            return records(conversation, question), []
        if conversation.scope == 'department':
            return official_rate_source(conversation) + records(conversation, question) + chat_sources(conversation, question), []
        native, next_work = _tool_context(conversation)
        # Keep source pins needed to start drafts and specialist recipient reports.
        pinned_fields = {'packet', 'requirements', 'rfp_intake', 'handoff', 'bu_report', 'payroll_report',
                         'hrfinance_snapshot'}
        pinned = [source for source in native if source.get('record', {}).get('field') in pinned_fields]
        return official_rate_source(conversation) + pinned + records(conversation, question) + chat_sources(conversation, question), next_work
    sources, next_work = _tool_context(conversation)
    from .department_context import work_definitions
    from .specialist_memory import hr_outcome_sources, outcome_sources, sources_for
    definitions=work_definitions(conversation.persona)
    cases=[conversation.case_id]
    sources=outcome_sources(conversation.actor,cases,definitions)+sources_for(conversation.actor,cases,definitions)+sources
    if conversation.persona == 'zainab':
        sources = hr_outcome_sources(conversation.actor, cases) + sources
    sources = assistant_access.project_sources(conversation, official_rate_source(conversation) + sources + chat_sources(conversation, question))
    return sources, next_work if sources else []


def _tool_context(conversation):
    actor, case, persona = conversation.actor, conversation.case, conversation.persona
    check(actor, conversation)
    sources = []

    def source(label, fact, url, *, record=None):
        item = {'label': label, 'fact': fact, 'url': url}
        if record is not None:
            item['record'] = record
        sources.append(item)

    source('Workspace', case.title, record_href('workspace', case.pk))
    next_work = []
    if persona == 'tola':
        from apps.workflows.factory_definitions import DEFINITIONS
        from apps.workflows.factory_views import visible, work_grant_scope
        from apps.core.evidence_access import public_evidence
        from apps.pmo import planning

        candidates = work_grant_scope(actor).filter(case=case).exclude(definition__startswith='finance-').exclude(
            definition='pmo-finance/v1',
        )
        work = visible(actor, candidates=candidates.values('pk')).order_by('-updated_at', '-pk')[:6]
        for item in work:
            status = item.status.replace('_', ' ')
            source(DEFINITIONS[item.definition]['title'],
                   f'Last recorded status: {status}. Updated {item.updated_at.isoformat()}.', record_href('work', case.pk, item.pk))
        if granted(actor, ['factory.start', 'planning.read']).filter(pk=case.pk).exists():
            try:
                packet, _ = planning.packet(case)
            except (PermissionDenied, ValidationError):
                pass
            else:
                source('Current planning packet', f'Planning packet version {packet.version} is available for intake.',
                       record_href('packet', case.pk), record={'field': 'packet', 'pk': packet.pk})
                next_work.append('planning/v1')
        if granted(actor, ['factory.start', 'commercial.prepare', 'commercial.read', 'costing.read',
                           'costing.source.read', 'evidence.add']).filter(pk=case.pk).exists():
            requirements = public_evidence(case.evidence.filter(kind='requirements')).only('version').order_by('-version').first()
            if requirements:
                source('Commercial requirements', f'Requirements version {requirements.version} is available for commercial preparation.',
                       record_href('requirements', case.pk), record={'field': 'requirements', 'pk': requirements.pk})
                next_work.append('commercial/v1')
        # 9 Dec 2026 (D-242): the assistant no longer proposes rfp-response/v1; bids go through Log a received bid -> Costing.
        if granted(actor, ['meeting.read']).filter(pk=case.pk).exists():
            from apps.pmo.models import Meeting, Milestone

            evidence_ids = public_evidence(case.evidence.all()).values('pk')
            meetings = Meeting.objects.filter(case=case, current__evidence_id__in=evidence_ids).select_related('current').order_by('-current__occurred_at', '-pk')[:5]
            for meeting in meetings:
                source(f'Meeting · {meeting.reference}',
                       f'{meeting.current.purpose}. Recorded meeting on {meeting.current.occurred_at.date().isoformat()}, version {meeting.current.number}.',
                       record_href('meeting', case.pk), record={'field': 'meeting', 'pk': meeting.current_id})
            milestones = Milestone.objects.filter(case=case, evidence_id__in=evidence_ids).order_by('-completed_at', '-pk')[:5]
            for milestone in milestones:
                source(f'Milestone · {milestone.name}', f'Completion was recorded on {milestone.completed_at.date().isoformat()}.',
                       record_href('milestone', case.pk), record={'field': 'milestone', 'pk': milestone.pk})
    elif persona == 'chidi':
        from apps.finance import bu
        from apps.finance.bu_models import BUReceipt

        finance_reader = granted(actor, ['finance.read']).filter(pk=case.pk).exists()
        if finance_reader:
            from apps.finance.fixed_charge import preparation_access
            from apps.finance.models import Invoice

            invoices = Invoice.objects.filter(case=case).select_related(
                'preparation', 'case', 'invoiceissue', 'invoicedelivery',
            ).order_by('-pk')[:8]
            for invoice in invoices:
                try:
                    preparation_access(actor, invoice.preparation)
                except (PermissionDenied, ValidationError):
                    continue
                state = 'draft recorded'
                if getattr(invoice, 'invoiceissue', None):
                    state = 'issued'
                if getattr(invoice, 'invoicedelivery', None):
                    state += ', delivery receipt recorded'
                source(f'{invoice.reference} v{invoice.version}',
                       f'{invoice.currency} {invoice.amount:f}. Invoice state: {state}. Payment is separate.',
                       record_href('invoice', case.pk, invoice.pk))
        if finance_reader and granted(actor, ['factory.start']).filter(pk=case.pk).exists():
            from apps.finance.models import Handoff

            handoffs = list(Handoff.objects.filter(case=case).select_related('milestone').order_by('-pk')[:5])
            for handoff in handoffs:
                source('Milestone handoff', f'Finance received completion evidence for {handoff.milestone.name}.',
                       record_href('handoff', case.pk), record={'field': 'handoff', 'pk': handoff.pk})
            if handoffs:
                next_work.append('pmo-finance/v1')
        if granted(actor, ['bu.read', 'bu.report.read']).filter(pk=case.pk).exists():
            reports = BUReceipt.objects.filter(actor=actor, report__work__case=case).order_by('-report_id').values_list(
                'report_id', flat=True)[:3]
            for report_id in reports:
                try:
                    value = bu.read_report(actor, report_id)
                except (PermissionDenied, ValidationError):
                    continue
                amounts = sorted(value['by_bu'].items())
                first = ', '.join(f'{unit}: {value["currency"]} {amount}' for unit, amount in amounts[:8])
                coverage = f' Showing eight of {len(amounts)} units.' if len(amounts) > 8 else ''
                source(f'Reviewed business unit report {report_id}',
                       f'{value["period"]}. Total allocated: {value["currency"]} {value["allocated_total"]}. '
                       f'{first}.{coverage} Totals cover the selected source population.',
                       record_href('bu_report', case.pk, report_id), record={'field': 'bu_report', 'pk': report_id})
        if not finance_reader and len(sources) == 1:
            return [], []
    else:
        from apps.core.presentation import HR_FIELD_LABELS
        from apps.finance.hrfinance import check_snapshot_access
        from apps.finance.models import HRReadSnapshot

        snapshots = HRReadSnapshot.objects.defer('payload').filter(contract__need__case=case, status='accepted').select_related(
            'contract__need__case',
        ).order_by('-pk')[:5]
        for snapshot in snapshots:
            try:
                check_snapshot_access(actor, snapshot)
            except (PermissionDenied, ValidationError):
                continue
            details = snapshot.contract.payload
            field_names = ', '.join(HR_FIELD_LABELS[key] for key in details['fields'])
            source(f'HR handoff #{snapshot.pk}',
                   f"Accepted read-only handoff for {details['period']}. "
                   f"Purpose {details['purpose'].replace('_', ' ')}. Approved fields include {field_names}.",
                   record_href('hrfinance_snapshot', case.pk), record={'field': 'hrfinance_snapshot', 'pk': snapshot.pk})
    next_work.extend('assistant:' + target for target in PERSONAS
                     if target != persona and cases_for(actor, target).filter(pk=case.pk).exists())
    return sources, next_work


def source_focus(sources, focus):
    if not focus:
        return sources
    requested = {focus} if isinstance(focus, str) else set(focus)
    selected = [source for source in sources if digest(source) in requested]
    if {digest(source) for source in selected} != requested:
        raise ValidationError('The selected record changed or is no longer available.')
    return selected


READ_CACHE_SECONDS = 120


def cached_tool_context(conversation, *, question=''):
    """tool_context for readback only (the thread read and its staleness check), remembered briefly.

    A department-scope conversation builds its sources from every department project (thousands of reads), and the
    thread is polled every few seconds while an answer runs. The key holds the conversation, its reader, its last
    change and the question, so a new message or any conversation change rebuilds it. Answering and every write
    call tool_context directly and stay uncached."""
    import hashlib

    from django.core.cache import cache

    # A single thread read shares its permission and record watermark across turns.
    # Every new request rebuilds this part, even when the source context is cached.
    memo = getattr(conversation, '_chat_read_cache', None)
    tag = ('context-access', conversation.actor_id, str(conversation.pk), conversation.persona)
    if memo is not None and tag in memo:
        signature = memo[tag]
    else:
        signature = _context_access(conversation)
        if memo is not None:
            memo[tag] = signature
    if signature is None:
        return tool_context(conversation, question=question)
    access, latest = signature
    key = 'assistant-ctx:v2:' + hashlib.sha256('|'.join([str(conversation.pk), str(conversation.actor_id),
        conversation.updated_at.isoformat() if conversation.updated_at else '', question, repr(access),
        repr(latest)]).encode()).hexdigest()
    hit = cache.get(key)
    if hit is None:
        hit = tool_context(conversation, question=question)
        cache.set(key, hit, READ_CACHE_SECONDS)
    return hit


def _context_access(conversation):
    from apps.identity.models import Grant, StaffMembership

    # Access and domain freshness are part of the key: any grant, staff membership, policy state, bid sharing decision,
    # or domain record update invalidates the readback cache immediately.
    from django.db.models import Max
    from apps.core.models import Evidence
    from apps.policy.models import PolicyState, ScopeState
    from apps.workflows.models import FactoryWork

    tenant = conversation.case.tenant
    synthetic = conversation.case.synthetic
    access = [
        list(Grant.objects.filter(user_id=conversation.actor_id, active=True).order_by('pk').values_list('pk', flat=True)),
        list(StaffMembership.objects.filter(user_id=conversation.actor_id, active=True).order_by('pk')
             .values_list('pk', 'mode', 'role')),
        ScopeState.objects.filter(
            source__kind='organization', source__ref=tenant, source__configuration__case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'],
        PolicyState.objects.filter(
            configuration__case__tenant=tenant, configuration__case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'],
        Evidence.objects.filter(
            case__tenant=tenant, case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'],
        FactoryWork.objects.filter(
            case__tenant=tenant, case__synthetic=synthetic,
        ).aggregate(latest_pk=Max('pk'), latest_upd=Max('updated_at')),
    ]
    if conversation.persona == 'tola':
        from apps.pmo.activity_feed_models import ProjectActivityFeed
        from apps.pmo.models import BidConversationNote, BidSharingDecision
        from apps.identity.factory_access import assistant_cases
        feeds = ProjectActivityFeed.objects.filter(kind='jira', enabled=True, case__in=assistant_cases(conversation.actor, 'tola'),
                                                  case__tenant=tenant, case__synthetic=synthetic)
        if conversation.scope == 'project':
            feeds = feeds.filter(case_id=conversation.case_id)
        access.append(BidSharingDecision.objects.filter(
            bid__case__tenant=tenant, bid__case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'])
        access.append(BidConversationNote.objects.filter(
            bid__case__tenant=tenant, bid__case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'])
        access.append('jira-project-links/v1')
        if feeds.exists():
            # Project and issue visibility can change at the source between two polls of this chat.
            return None
    elif conversation.persona == 'chidi':
        from apps.finance.bu_models import BUReceipt
        from apps.finance.document_models import FinanceDocument, ReviewedFinanceFigure
        from apps.finance.models import Invoice

        # A receipt also depends on the publisher’s current authority and independent review.
        # Recheck these with the native reader even if the recipient's own grants did not change.
        if conversation.scope == 'project' and BUReceipt.objects.filter(
                actor_id=conversation.actor_id, report__work__case_id=conversation.case_id).exists():
            return None
        access.append(FinanceDocument.objects.filter(
            case__tenant=tenant, case__synthetic=synthetic,
        ).aggregate(latest_pk=Max('pk'), latest_upd=Max('updated_at')))
        access.append(ReviewedFinanceFigure.objects.filter(
            document__case__tenant=tenant, document__case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'])
        access.append(Invoice.objects.filter(
            case__tenant=tenant, case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'])
    elif conversation.persona == 'zainab':
        from apps.finance.bu_models import BUReceipt
        from apps.finance.payroll_models import PayrollReportReceipt
        # Receipt metadata and amounts depend on the publisher's and reviewer's live
        # authority, which can change without a new turn or grant for the reader.
        if payroll_report_only(conversation) or (conversation.scope == 'project' and (
                PayrollReportReceipt.objects.filter(actor_id=conversation.actor_id,
                                                    publication__request__case_id=conversation.case_id).exists() or
                BUReceipt.objects.filter(actor_id=conversation.actor_id,
                                         report__work__case_id=conversation.case_id).exists())):
            return None
        access.append(PayrollReportReceipt.objects.filter(
            publication__request__case__tenant=tenant, publication__request__case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'])
        access.append(BUReceipt.objects.filter(
            report__work__case__tenant=tenant, report__work__case__synthetic=synthetic,
        ).aggregate(latest=Max('pk'))['latest'])
    # The latest turn is part of the key: a context remembered while an answer was running is never used to judge the
    # finished answer, so a just-answered question is checked against what the records say now (4 Dec 2026).
    latest = conversation.turns.order_by('-created_at', '-pk').values_list('pk', 'status', 'finished_at').first()
    return access, latest


def message_context(conversation, focus, *, question='', cached=False):
    if focus and conversation.persona == 'tola':
        from apps.pmo import rfp_estimate_model
        if question == rfp_estimate_model.QUESTION:
            return source_focus(rfp_estimate_model.bid_sources(conversation), focus), []
    sources, next_work = (cached_tool_context if cached else tool_context)(conversation, question=question if not focus else '')
    return source_focus(sources, focus), next_work


def turn_context(turn, *, pending=True, cached=False):
    if turn.operation:
        from . import chat_operations
        check(turn.conversation.actor, turn.conversation)
        return (turn.sources if chat_operations.verified(turn) else []), []
    if turn.sources and turn.sources[0].get('record',{}).get('field') in ('report_edition','report_choice','report_inputs'):
        from .report_answers import for_chat
        check(turn.conversation.actor, turn.conversation)
        result = for_chat(turn.conversation,turn.question)
        return (result[1] if result else []), []
    if turn.question == TOTALS_QUESTION:
        publication = cited_record(turn, 'payroll_report')
        if not publication:
            raise ValidationError('The original report is unavailable.')
        return totals_reply(turn.conversation, publication)[1], []
    suggestion = getattr(turn, 'rfp_answer', None)
    if suggestion is not None:
        from apps.pmo.rfp_answers import context_for

        check(turn.conversation.actor, turn.conversation)
        return context_for(suggestion, pending=pending)
    sources, next_work = message_context(turn.conversation, turn.selected_sources or turn.focus, question=turn.question,
                                         cached=cached)
    if turn.image_upload_ids:
        if payroll_report_only(turn.conversation) or any(
                item.get('record', {}).get('field') == 'payroll_report' for item in sources):
            raise PermissionDenied('Attachments are unavailable for received payroll report questions.')
        images = assistant_images.selected(turn.conversation, turn.image_upload_ids)
        sources = [*sources, *(assistant_images.source(upload) for upload in images)]
        return sources, []
    return sources, next_work


@transaction.atomic
def reserve(actor, conversation_id, operation_key, question, focus='', *, publication_id=None, image_upload_ids=None,
            file_upload_ids=None, opening=False, turn_id=None, expected_claim=UNSPECIFIED):
    if (turn_id is not None or expected_claim is not UNSPECIFIED) and question.strip() != '/stop':
        raise ValidationError('Only a stop request can specify a target.')
    if isinstance(expected_claim, str):
        expected_claim = datetime.fromisoformat(expected_claim)

    def check_target(pk, started_at):
        if ((turn_id is not None and str(turn_id).lower() != str(pk))
                or (expected_claim is not UNSPECIFIED and expected_claim != started_at)):
            raise ValidationError('STALE_VERSION: This is not the displayed assistant claim. Refresh before stopping.')

    keys = [focus] if isinstance(focus, str) and focus else [] if focus == '' else focus
    if not isinstance(keys, list) or len(keys) > 5 or any(
            not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key) for key in keys):
        raise ValidationError('Choose up to five current records.')
    keys = sorted(set(keys))
    conversation = AssistantConversation.objects.select_for_update(of=('self',)).select_related('case').get(pk=conversation_id)
    check(actor, conversation)
    conversation.actor = actor
    if opening:
        # Serialize concurrent openings under the same row lock as ordinary turns. A new first
        # question must never inherit a proposal or confirmation pending on an older thread.
        first = conversation.turns.order_by('created_at', 'pk').values_list('pk', flat=True).first()
        if conversation.scope != 'department' or first is not None and str(first) != str(operation_key):
            raise ValidationError('IDEMPOTENCY_CONFLICT: This conversation already started. Open it to continue.')
    file_upload_ids = [] if file_upload_ids is None else file_upload_ids
    image_upload_ids = image_upload_ids if image_upload_ids is not None else []
    if image_upload_ids and (payroll_report_only(conversation) or question == TOTALS_QUESTION):
        raise PermissionDenied('Attachments are unavailable for received payroll report questions.')
    images = assistant_images.selected(conversation, image_upload_ids)
    if payroll_report_only(conversation) and (question not in payroll_questions_for(conversation) or len(keys) > 1):
        raise ValidationError('Choose a question about your received staff-cost report.')
    stop = AssistantStop.objects.select_related('turn').filter(pk=operation_key).first()
    if stop:
        if (question.strip() != '/stop' or stop.turn.conversation_id != conversation.pk
                or keys or images or file_upload_ids):
            raise ValidationError('This request key has already been used.')
        check_target(stop.turn_id, stop.claimed_at)
        return stop.turn
    previous = AssistantTurn.objects.filter(pk=operation_key).first()
    if previous is not None:
        if (previous.conversation_id != conversation.pk or previous.question != question
                or (publication_id is not None and cited_record(previous, 'payroll_report') != publication_id)
                or (previous.selected_sources or ([previous.focus] if previous.focus else [])) != keys
                or previous.image_upload_ids != image_upload_ids
                or (previous.operation or {}).get('files', []) != file_upload_ids):
            raise ValidationError('This request key has already been used. Reload and try again.')
        if question == TOTALS_QUESTION and previous.context_hash != digest(turn_context(previous)[0]):
            raise ValidationError('This report has changed. Open the current report.')
        if previous.status == 'running':
            previous.answer = ''
        return previous
    if question.strip() == '/stop':
        if keys or images or file_upload_ids:
            raise ValidationError('Send the stop request separately.')
        # Serialize with claim acquisition, the dispatch fence and the worker receipt.
        target = conversation.turns.select_for_update().order_by('-created_at', '-pk').first()
        if target is None:
            raise ValidationError('Nothing is currently running to stop.')
        check_target(target.pk, target.started_at)
        AssistantStop.objects.create(pk=operation_key, turn=target, claimed_at=target.started_at)
        from .chat_operations import unresolved
        if target.status in ('queued', 'running') and not unresolved(target.operation):
            target.status = 'answered'
            target.answer = 'Stopped before finishing.'
            target.operation = {'stopped': True, 'files': (target.operation or {}).get('files', [])}
            target.context_hash = ''
            target.sources = []
            target.next_work = ''
            target.finished_at = timezone.now()
            target.save(update_fields=['status', 'answer', 'operation', 'context_hash', 'sources',
                                       'next_work', 'finished_at'])
            conversation.save(update_fields=['updated_at'])
        # Even no-op stops and retries go through the normal authorised projection.
        return target
    if conversation.turns.filter(status__in=['queued', 'running']).exists():
        raise ValidationError('Wait for the current answer before sending another question.')
    if not keys and not images and conversation.persona in ('chidi', 'tola', 'ops') and role_managed(actor):
        from . import chat_operations
        turn = chat_operations.reserve(conversation, operation_key, question, file_upload_ids)
        if turn is not None:
            if turn.status == 'queued':
                assistant_budget.admit(conversation)
            return turn
    if file_upload_ids:
        raise ValidationError('Attach a document to the step that requested it, separately from photos and selected sources.')
    if conversation.persona == 'chidi' and not keys and not images:
        from .report_answers import for_chat
        result = for_chat(conversation,question)
        if result:
            answer,sources = result
            turn,_ = AssistantTurn.objects.get_or_create(pk=operation_key,defaults=dict(conversation=conversation,
                question=question,status='answered',answer=answer,sources=sources,context_hash=digest(sources),
                finished_at=timezone.now()))
            if turn.conversation_id != conversation.pk or turn.question != question:
                raise ValidationError('This request key has already been used.')
            conversation.save(update_fields=['updated_at'])
            return turn
    if question == TOTALS_QUESTION:
        if conversation.persona != 'zainab':
            raise PermissionDenied('Use the recipient view for your received payroll report.')
        if publication_id is None and not keys:
            prior = conversation.turns.filter(question=TOTALS_QUESTION, status='answered').order_by('-created_at').first()
            if prior:
                publication_id = cited_record(prior, 'payroll_report')
        answer, sources = totals_reply(conversation, publication_id)
        if keys:
            source_focus(payroll_report_sources(conversation, publication_id), keys)
        turn = AssistantTurn.objects.create(pk=operation_key, conversation=conversation, question=question,
            status='answered', answer=answer, sources=sources, context_hash=digest(sources), selected_sources=keys,
            finished_at=timezone.now())
        conversation.save(update_fields=['updated_at'])
        return turn
    if not conversation.case.synthetic and not role_managed(actor) and not assistant_access.model_rule(conversation.case, conversation.persona):
        raise PermissionDenied('This project requires approval before a question can be sent to the model.')
    if not os.getenv('OPENROUTER_MODEL'):
        raise ValidationError('The department assistant needs a configured model.')
    if keys or images:
        sources, _ = message_context(conversation, keys, question=question)
        if images and any(item.get('record', {}).get('field') == 'payroll_report' for item in sources):
            raise PermissionDenied('Attachments are unavailable for received payroll report questions.')
    for upload in images:
        assistant_images.image_data(upload)
    turn, _ = AssistantTurn.objects.get_or_create(pk=operation_key, defaults={
        'conversation': conversation, 'question': question, 'selected_sources': keys, 'image_upload_ids': image_upload_ids,
    })
    if (turn.conversation_id != conversation.pk or turn.question != question
            or (turn.selected_sources or ([turn.focus] if turn.focus else [])) != keys
            or turn.image_upload_ids != image_upload_ids):
        raise ValidationError('This request key has already been used. Reload and try again.')
    assistant_budget.admit(conversation)
    conversation.save(update_fields=['updated_at'])
    return turn


@transaction.atomic
def expire_claims(turns, now):
    expired = turns.filter(status='running', started_at__lt=now - CLAIM_TIMEOUT)
    for turn in expired.select_for_update(skip_locked=True).order_by('started_at')[:100]:
        hold(turn, expired.filter(pk=turn.pk), 'lease_expired')


@transaction.atomic
def claim_turn(turn_id=None, *, operational_only=False):
    turns = AssistantTurn.objects.all()
    if operational_only:
        turns = turns.filter(operation__isnull=False)
    if turn_id is not None:
        turns = turns.filter(pk=turn_id)
    now = timezone.now()
    expire_claims(turns, now)
    queued = turns.filter(status='queued')
    if turn_id is None:
        queued = assistant_budget.fair_queue(queued)
    turn = queued.select_for_update(of=('self',), skip_locked=True).first()
    if turn is not None:
        turn.status = 'running'
        turn.started_at = timezone.now()
        turn.save(update_fields=['status', 'started_at'])
    return turn


def conversation_history(turn, handles, context_hash, *, report_only):
    if report_only:
        return []
    conversation = turn.conversation
    sources = list(handles.values())
    # Filter before taking the window. An unrelated or superseded turn cannot crowd out useful history.
    recent = conversation.turns.filter(status='answered', operation__isnull=True, image_upload_ids=[], created_at__lt=turn.created_at,
            context_hash=context_hash).exclude(sources=[]).order_by('-created_at', '-pk')[:6]
    history = [{'question': entry.question[:1000], 'answer': entry.answer[:1000]}
               for entry in reversed(list(recent)) if all(source in sources for source in entry.sources)]
    if not history:
        # On changed evidence, retain only current references. An old answer may contain private or stale details.
        recent = conversation.turns.filter(status='answered', operation__isnull=True, image_upload_ids=[], created_at__lt=turn.created_at).exclude(
            sources=[]).order_by('-created_at', '-pk')[:12]
        bookmarks = list(dict.fromkeys(handle for entry in recent for handle, source in handles.items()
                                        if source in entry.sources))
        if bookmarks:
            history = [{'current_source_references': bookmarks[:6]}]
    return history


@transaction.atomic
def record_answer(turn, claim, values, *, tool=None, work=None):
    """Commit the fenced answer and its audit receipt together."""
    openrouter.check_deadline()
    changed = claim.update(**values)
    if changed == 0:
        return False
    if changed != 1:
        raise ValidationError('Expected exactly one Assistant turn claim.')
    metadata = {'turn': str(turn.pk), 'answer_sha256': hashlib.sha256(values['answer'].encode()).hexdigest()}
    metadata.update(_execution(turn))
    if tool is not None:
        metadata.update(tool=tool, work=work)
    event(turn.conversation.actor, turn.conversation.case,
          'assistant.operation' if tool is not None else 'assistant.answered', **metadata)
    openrouter.check_deadline()
    return True


def _execution(turn, failure=None):
    start = getattr(turn, '_execution_start', None)
    elapsed = round((monotonic() - start) * 1000) if start is not None else None
    usage = assistant_budget.usage(turn)
    AssistantExecution.objects.create(turn=turn, elapsed_ms=elapsed, failure_category=failure, usage=usage)
    return dict(elapsed_ms=elapsed, failure_category=failure, **usage)


@transaction.atomic
def hold(turn, claim, category):
    if not claim.update(status='held', answer='', finished_at=timezone.now()):
        return False
    event(turn.conversation.actor, turn.conversation.case, 'assistant.held',
          turn=str(turn.pk), **_execution(turn, category))
    return True


def _category(exc):
    for kind, name in ((TimeoutError, 'timeout'), (assistant_budget.BudgetExceeded, 'budget'),
                       (PermissionDenied, 'permission'), (openrouter.IncompleteResponse, 'incomplete_response'),
                       (ValidationError, 'validation'), (OSError, 'transport')):
        if isinstance(exc, kind):
            return name
    return 'internal'


def answer_claim(turn, model):
    if turn.status != 'running' or turn.started_at is None:
        raise ValidationError('A current Assistant claim is required.')
    claim = AssistantTurn.objects.filter(pk=turn.pk, status='running', started_at=turn.started_at)
    if not claim.exists():
        return False
    turn._execution_start = monotonic()
    try:
        with openrouter.execution(turn._execution_start + EXECUTION_SECONDS,
                                  meter=partial(assistant_budget.generation, turn)):
            return _answer(turn, model, claim)
    except Exception as exc:
        import logging

        logging.getLogger(__name__).warning('Assistant turn %s held: %s', turn.pk, type(exc).__name__)
        return hold(turn, claim, _category(exc))


def _answer(turn, model, claim):
    conversation = turn.conversation
    if turn.operation:
        from . import chat_operations
        return chat_operations.execute(turn, claim)
    if role_managed(conversation.actor):
        check(conversation.actor, conversation)
        if model != os.getenv('OPENROUTER_MODEL'):
            raise PermissionDenied('Use the configured assistant model.')
    elif not conversation.case.synthetic:
        rule = assistant_access.model_rule(conversation.case, conversation.persona)
        if not rule or rule.envelope['value']['model'] != model:
            raise PermissionDenied('The current provider and model need project approval.')
    sources, next_work = turn_context(turn)
    report_only = payroll_report_only(conversation) or any(
        source.get('record', {}).get('field') == 'payroll_report' for source in sources)
    if report_only and (turn.question not in PAYROLL_REPORT_QUESTIONS or
                        turn.question not in payroll_questions_for(conversation)):
        raise ValidationError('A received-report conversation uses the listed payroll questions.')
    context_hash = digest(sources)
    if not sources:
        return record_answer(turn, claim, dict(
            status='answered', answer=INSUFFICIENT_EVIDENCE, sources=[], context_hash=context_hash, next_work='',
            finished_at=timezone.now(),
        ))
    handles = {f'S{index}': source for index, source in enumerate(sources, start=1)}
    context = [{'handle': handle, 'label': source['label'], 'fact': source['fact']} for handle, source in handles.items()]
    history = conversation_history(turn, handles, context_hash, report_only=report_only)
    options = {}
    if turn.image_upload_ids:
        uploads = {image.pk: image for image in assistant_images.selected(conversation, turn.image_upload_ids)}
        options['images'] = [(handle, assistant_images.image_data(uploads[item['record']['pk']]))
                             for handle, item in handles.items()
                             if item.get('record', {}).get('field') == assistant_images.IMAGE_SOURCE]
    if conversation.scope == 'department':
        from .department_context import open_project_names

        options['projects'] = open_project_names(conversation)
    if (conversation.persona in ('chidi', 'tola') and role_managed(conversation.actor)
            and not report_only and not turn.image_upload_ids and not turn.selected_sources
            and not turn.focus and not getattr(turn, 'rfp_answer', None)):
        from . import chat_operations
        options['tools'] = chat_operations.catalogue(conversation)
        context = chat_operations.relevant(context, turn.question)
    raw = openrouter.answer(model, PERSONAS[conversation.persona][1], turn.question, context, next_work, history, **options)
    if 'tools' in options and isinstance(raw, dict):
        if chat_operations.model_reply(turn, claim, raw):
            return True
    if (not isinstance(raw, dict) or set(raw) != {'answer', 'citations', 'next_work'}
            or not isinstance(raw['answer'], str) or not raw['answer'].strip()
            or not isinstance(raw['citations'], list) or len(raw['citations']) > len(handles)
            or not all(isinstance(handle, str) and handle in {row['handle'] for row in context}
                       for handle in raw['citations'])
            or raw['next_work'] not in ['', *next_work]):
        raise ValidationError('The assistant reply could not be verified.')
    cited = [handles[handle] for handle in dict.fromkeys(raw['citations'])]
    current, current_next = turn_context(turn)
    if current != sources or (raw['next_work'] and raw['next_work'] not in current_next):
        raise ValidationError('Source access or records changed while the assistant was working.')
    # Without a source, show only a fixed insufficient-evidence message.
    answer = raw['answer'].strip() if cited else INSUFFICIENT_EVIDENCE
    suggestion = raw['next_work'] if cited else ''
    if (not cited and not report_only and len(turn.selected_sources) == 1 and len(current) == 1
            and current[0].get('record', {}).get('field') == 'native_station_receipt'
            and re.search(r'\b(receipt|verified|acknowledged|receiving record)\b', turn.question, re.I)):
        # A user-selected, freshly rechecked receipt can speak for itself.
        cited = current
        answer = current[0]['label'] + '. ' + current[0]['fact']
    return record_answer(turn, claim, dict(
        status='answered', answer=answer, sources=cited, context_hash=context_hash, next_work=suggestion,
        finished_at=timezone.now(),
    ))


def worker_once():
    model = os.getenv('OPENROUTER_MODEL')
    turn = claim_turn(operational_only=not model or not os.getenv('OPENROUTER_API_KEY'))
    return answer_claim(turn, model) if turn is not None else False

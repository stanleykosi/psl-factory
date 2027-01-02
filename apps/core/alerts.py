"""Current alert projection and durable personal read state."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.agents.assistant_models import AssistantTurn
from apps.agents.assistant_presentation import owned_conversations
from apps.core.models import Audit
from apps.documents.contracts import digest
from apps.workflows.factory_views import visible, work_grant_scope
from apps.workflows.models import FactoryProgress

from .alert_models import AlertPreference, AlertRead, WorkTurn
from .presentation import workspace_name
from .work_turns import turn_key
from .workbench import work


def assignment_key(item):
    """Keep historical read receipts valid. These paths are only input to the original digest."""
    names = {
        'assigned_action': 'meetings', 'owned_support': 'support', 'eligible_document_review': 'documents',
        'eligible_summary_review': 'support/summaries', 'assigned_rfp': 'rfp', 'received_department_request': 'approvals',
    }
    kind = item['kind']
    if kind in names or kind == 'payroll_hr_question':
        suffix = (f"finance/payroll/questions/?question={item['record_id']}" if kind == 'payroll_hr_question'
                  else names[kind] + '/')
        snapshot = dict(item, url=f"/cases/{item['case_id']}/{suffix}")
        return digest(['assignment', snapshot])
    return digest(['assignment', item])


# What a person reads for a My work assignment. The row itself keeps its own words: the read mark is made from them.
TITLES = {
    'assigned_action': 'You have been given an action',
    'owned_support': 'A support case is yours to look after',
    'eligible_document_review': 'A document is ready for your review',
    'eligible_summary_review': 'A complaint summary is ready for your review',
    'received_department_request': 'A team has sent you a request',
    'assigned_rfp': 'You are the project manager for a bid',
}


def _sources(assignments):
    """When each assignment reached the person, and for a document review which version it is."""
    from apps.baas.summary_models import ComplaintSummaryVersion
    from apps.baas.support_models import SupportEvent
    from apps.pmo.approval_models import ApprovalRouteReceipt
    from apps.pmo.models import ActionItem
    from apps.pmo.rfp_models import RFPAssignment
    from apps.workflows.models import HumanTask

    sources = {
        'assigned_action': (ActionItem, ('pk', 'current__created_at')),
        'owned_support': (SupportEvent, ('pk', 'created_at')),
        'eligible_document_review': (HumanTask, ('pk', 'created_at', 'version_id', 'version__number')),
        'eligible_summary_review': (ComplaintSummaryVersion, ('pk', 'created_at')),
        'received_department_request': (ApprovalRouteReceipt, ('pk', 'created_at')),
        'assigned_rfp': (RFPAssignment, ('pk', 'created_at')),
    }
    found = {}
    for kind, (model, fields) in sources.items():
        ids = [item['record_id'] for item in assignments if item['kind'] == kind]
        if ids:
            found.update({(kind, row[0]): row[1:] for row in model.objects.filter(pk__in=ids).values_list(*fields)})
    return found


def _review_page(actor, case_id, version_id):
    """The page where this person can open a document waiting for review: ('documents', None), ('work', work), or None.

    The documents page opens plain status reports, closure reports and escalation messages. Any other document is reviewed on the work
    that holds it, and nobody can review on work that was stopped."""
    from apps.core.factory_api import documents
    from apps.documents.models import Version
    from apps.identity.role_factory_decisions import document_handlers
    from apps.pmo.leadership_reporting import binding_access
    from apps.workflows import factory_commercial, factory_rfp
    from apps.workflows.models import FactoryAttempt

    try:
        documents.report(actor, case_id, version_id, review=True)
        return 'documents', None
    except (Http404, PermissionDenied, ValidationError):
        pass
    try:
        binding_access(actor, Version.objects.get(pk=version_id))   # a leadership report also needs its sources to be readable
    except (Http404, PermissionDenied, ValidationError):
        return None
    ids = FactoryAttempt.objects.filter(activity__work__case_id=case_id, phase='observed',
                                        result__document_version=version_id).values_list('activity__work_id', flat=True)
    holders = {**document_handlers()[0], factory_commercial.DEFINITION: factory_commercial.document,
               factory_rfp.DEFINITION: factory_rfp.review_document}
    for found in visible(actor, candidates=list(ids)):
        if found.cancel_requested or found.status in ('cancelled', 'followup_needed'):
            continue
        source = holders.get(found.definition)
        held = source(found) if source else None
        if any(version and version.pk == version_id for version in (held if isinstance(held, list) else [held])):
            return 'work', found
    return None


def _assignment_rows(actor):
    # Incumbent or fixed-charge settlement applies a further domain check.
    assignments = [item for item in work(actor, limit=8)['rows'] if item['kind'] != 'initiated_finance_intent']
    sources = _sources(assignments)
    for item in assignments:
        kind = item['kind']
        # The key comes first, from the row as My work returns it, so an alert already read stays read.
        row = {'key': assignment_key(item), 'label': TITLES.get(kind, item['label']),
               'subject': workspace_name(item), 'detail': '' if kind == 'owned_support' else item['reference'],
               'url': item['url'], 'group': 'action', 'target_kind': kind,
               'api_url': None if item['url'] == '/my-work' else f"/api/v1/projects/{item['case_id']}"}
        source = sources.get((kind, item['record_id']))
        if source:
            row['at'] = source[0]
        if source and kind == 'eligible_document_review':
            _, version_id, number = source
            row['detail'] = f'Version {number}'
            page = _review_page(actor, item['case_id'], version_id)
            if page is None:
                continue   # nothing would open, so the person is not told of it
            place, held_by = page
            if place == 'work':
                row.update(url=f'/work/{held_by.pk}', api_url=f'/api/v1/work/{held_by.pk}')
                if held_by.definition == 'pmo-weekly-report/v1':
                    row.update(label='The weekly report is ready for your review', detail='')
        yield row


def _open_work(actor, work_id):
    """Whether this work is unfinished and the person can still open it."""
    return visible(actor, work_id=work_id).filter(cancel_requested=False).exclude(status__in=['verified', 'cancelled']).exists()


def _payroll_reminders(actor):
    """Finance's payroll review reminders whose work still waits."""
    from apps.workflows.finance_station_records import reminders_for

    return [row for row in reminders_for(actor) if _open_work(actor, int(row['url'].rsplit('/', 1)[1]))]


def _month_reminders(actor):
    """Finance's month reminders whose work still waits. HR's ends when the month's payroll costs are published."""
    from apps.finance import month_hub

    rows = month_hub.alerts(actor)
    if not rows:
        return []
    sent = {digest(['finance_month_reminder', audit.pk]): audit for audit in
            Audit.objects.filter(action=month_hub.REMINDER, data__to=actor.pk).select_related('case').order_by('-pk')[:30]}
    waiting = []
    for row in rows:
        audit = sent[row['key']]
        if audit.data.get('work'):
            still = _open_work(actor, audit.data['work'])
        else:
            payroll = month_hub.work_for(audit.case, audit.data['period'], 'payroll')
            still = actor in month_hub.people(audit.case, 'hr') and (payroll is None or payroll.status != 'verified')
        if still:
            waiting.append(row)
    return waiting


def _turn_rows(actor):
    """This person's saved turns (apps/core/work_turns), with access checked again now.

    A person can open the work, or, where nobody can review, is an admin of the organisation and is sent to Setup."""
    from apps.identity.team_models import StaffMembership

    turns = list(WorkTurn.objects.filter(actor=actor, cleared_at=None, work__cancel_requested=False)
                 .exclude(work__status__in=['cancelled', 'followup_needed']).select_related('work__case'))
    if not turns:
        return []
    opens = set(visible(actor, candidates=[turn.work_id for turn in turns]).values_list('pk', flat=True))
    admin_of = set()
    if any(turn.kind == WorkTurn.Kind.NO_REVIEWER for turn in turns):
        admin_of = set(StaffMembership.objects.filter(user=actor, active=True, role='admin', case__kind='project')
                       .values_list('case__tenant', 'case__synthetic'))
    rows = []
    for turn in turns:
        case = turn.work.case
        if turn.work_id not in opens and not (turn.kind == WorkTurn.Kind.NO_REVIEWER
                                              and (case.tenant, case.synthetic) in admin_of):
            continue
        # Who does the work is named in Setup, so that is where a missing PM or reviewer is put right.
        setup = turn.kind != WorkTurn.Kind.TURN
        rows.append({'key': turn_key(turn.pk), 'label': turn.sentence, 'subject': workspace_name(case), 'detail': '',
                     'url': f'/setup/who-does-what?workspace={case.pk}' if setup else f'/work/{turn.work_id}',
                     'api_url': None if setup else f'/api/v1/work/{turn.work_id}', 'group': 'action',
                     'at': turn.arrived_at, 'target_kind': 'work_turn', 'work_id': turn.work_id, 'quiet': turn.quiet,
                     'turn': not setup})
    return rows


def _opened_since(actor, work_id, at):
    """Did they open this work, on any of its turns, after an alert about it came? Opening reads the turn, not the alert behind it.

    "No PM" and "nobody can review" open Setup, so reading one of those is not opening the work."""
    keys = [turn_key(pk) for pk in WorkTurn.objects.filter(actor=actor, work_id=work_id, kind=WorkTurn.Kind.TURN)
            .values_list('pk', flat=True)]
    return bool(at) and AlertRead.objects.filter(actor=actor, key__in=keys, read_at__gte=at).exists()


def _without_older(actor, rows, turns, seen):
    """Drop the older alert that asks the same person to act on the same work. "Work you asked for has stopped" stays.

    A turn that hides an alert the person has not read yet is not quiet: what was New stays New until they open the work."""
    from apps.workflows.models import FactoryAttempt

    held = {turn['work_id']: turn for turn in turns if turn['turn']}

    def behind(row):
        """The works, among those with a turn, that this older row asks about."""
        if row['group'] != 'action' or row['target_kind'] == 'work':
            return []
        if row['url'].startswith('/work/'):
            named = row['url'].split('/')[2].split('?')[0]
            return [work_id for work_id in held if str(work_id) == named]
        # A review opened on the documents page names the version, not the work that holds it.
        if row['target_kind'] == 'eligible_document_review':
            return list(FactoryAttempt.objects.filter(
                activity__work_id__in=held, phase='observed',
                result__document_version=int(row['url'].rsplit('/', 1)[1])).values_list('activity__work_id', flat=True))
        return []

    kept = []
    for row in rows:
        under = behind(row) if held else []
        if not under:
            kept.append(row)
        elif row['key'] not in seen:
            for work_id in under:
                if held[work_id]['quiet'] and not _opened_since(actor, work_id, row.get('at')):
                    held[work_id]['quiet'] = False
    return kept


def mark_opened(actor, work_id):
    """Opening the work reads its alert, whether they came from the bell or from a link elsewhere."""
    keys = {turn_key(pk) for pk in WorkTurn.objects.filter(actor=actor, work_id=work_id, cleared_at=None)
            .values_list('pk', flat=True)}
    if keys:
        keys -= set(AlertRead.objects.filter(actor=actor, key__in=keys).values_list('key', flat=True))
    if keys:   # the page re-reads while work runs, so nothing is written once it is read
        AlertRead.objects.bulk_create([AlertRead(actor=actor, key=key) for key in keys], ignore_conflicts=True)


def items(actor):
    from apps.core.briefings import scheduled_alerts
    from apps.pmo.rfp_followup import reminders
    from apps.workflows.factory_invoice_review import assigned_alerts
    rows = list(scheduled_alerts(actor))
    rows.extend(reminders(actor))
    rows.extend(assigned_alerts(actor))
    from apps.finance.invoice_state import alerts as invoice_alerts
    rows.extend(invoice_alerts(actor))
    rows.extend(_payroll_reminders(actor))
    from apps.workflows.finance_line_records import request_alerts
    rows.extend(request_alerts(actor))
    rows.extend(_month_reminders(actor))
    from apps.documents.models import PublicationReceipt
    reports = PublicationReceipt.objects.filter(recipient=actor, publication__factory_work__definition='pmo-weekly-report/v1',
        publication__version__audience='client').select_related('publication__factory_work__case','publication__version').order_by('-pk')[:25]
    for receipt in reports:
        publication = receipt.publication
        path = f'/api/v1/work/{publication.factory_work_id}/weekly-report/deck/{publication.version_id}'
        rows.append({'key':digest(['received_weekly_deck',receipt.pk]),'label':'Weekly report ready to download',
                     'subject':publication.factory_work.case.title,'detail':f'Approved PowerPoint, version {publication.version.number}',
                     'url':path,'api_url':path,'target_kind':'weekly_report_deck','group':'update','at':receipt.created_at})
    bids = PublicationReceipt.objects.filter(recipient=actor, publication__version__audience='client',
        publication__version__rfpdocumentbinding__snapshot__route__method='internal_recipient_inbox',
        publication__version__rfpdocumentbinding__rfpsubmissionartifact__isnull=False
    ).select_related('publication__version').order_by('-pk')[:25]
    for receipt in bids:
        path = f'/api/v1/receipts/{receipt.pk}/bid-pdf'
        rows.append({'key': digest(['received_bid_pdf', receipt.pk]), 'label': 'Bid PDF ready to download',
                     'subject': '', 'detail': f'Approved bid, version {receipt.publication.version.number}',
                     'url': path, 'api_url': path, 'target_kind': 'bid_pdf', 'group': 'update', 'at': receipt.created_at})
    rows.extend(_assignment_rows(actor))
    turns = AssistantTurn.objects.filter(conversation__in=owned_conversations(actor), status='answered').select_related(
        'conversation__case',
    ).defer('question', 'answer', 'sources').order_by('-created_at', '-pk')[:20]
    for turn in turns:
        rows.append({'key': digest(['answer', str(turn.pk)]), 'label': 'Assistant reply',
                     'subject': workspace_name(turn.conversation.case), 'detail': turn.conversation.persona.title(),
                     'url': f'/assistant/{turn.conversation_id}', 'group': 'update',
                     'at': turn.finished_at, 'agent': turn.conversation.persona, 'target_kind': 'conversation',
                     'api_url': f'/api/v1/assistant/conversations/{turn.conversation_id}'})
    works = work_grant_scope(actor).exclude(definition__in=['finance-payroll/v1', 'finance-bu/v1'])
    jobs = FactoryProgress.objects.filter(work__in=works, requested_by=actor, status='held').select_related(
        'work__case',
    ).order_by('-updated_at', '-pk')
    candidates = list(jobs[:60])
    visible_ids = set(visible(actor, candidates=[job.work_id for job in candidates]).values_list('pk', flat=True))
    jobs = [job for job in candidates if job.work_id in visible_ids][:20]
    for job in jobs:
        rows.append({'key': digest(['held', job.pk, job.updated_at.isoformat()]), 'label': 'Work you asked for has stopped',
                     'subject': workspace_name(job.work.case), 'detail': '',
                     'url': f'/work/{job.work_id}', 'group': 'action',
                     'at': job.updated_at, 'target_kind': 'work', 'api_url': f'/api/v1/work/{job.work_id}'})
    turns = _turn_rows(actor)
    seen = set(AlertRead.objects.filter(actor=actor, key__in=[row['key'] for row in [*rows, *turns]])
               .values_list('key', flat=True))
    rows = _without_older(actor, rows, turns, seen) + turns
    for row in rows:
        # A turn that followed the person's own step, or was already waiting when this started, is never New.
        row['unread'] = row['key'] not in seen and not row.pop('quiet', False)
    # Newest first. The few with no recorded time keep their order at the end.
    rows.sort(key=lambda row: (row['at'].timestamp() if row.get('at') else float('-inf')), reverse=True)
    return rows


@transaction.atomic
def save_preferences(actor, revision, email, whatsapp):
    prefs, _ = AlertPreference.objects.get_or_create(actor=actor)
    prefs = AlertPreference.objects.select_for_update().get(pk=prefs.pk)
    if prefs.revision != revision:
        raise ValidationError('Preferences changed. Review the current settings before saving.')
    if (prefs.email_requested, prefs.whatsapp_requested) != (email, whatsapp):
        prefs.email_requested, prefs.whatsapp_requested = email, whatsapp
        prefs.revision += 1
        prefs.save(update_fields=['email_requested', 'whatsapp_requested', 'revision'])

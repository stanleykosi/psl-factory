"""Weekly client report authoring with exact sources and independent delivery readback."""

import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from apps.core.evidence_access import forecast_private_query
from apps.core.models import Audit, Evidence
from apps.core.read_observation import read_observation
from apps.core.read_budget import ReadBudget, limit_queries
from apps.agents import weekly_draft_checks, weekly_writer
from apps.core.services import add_evidence
from apps.documents.models import Template
from apps.documents.template_access import visible_templates
from apps.identity.services import require
from apps.workflows.models import FactoryAttempt
from apps.pmo.reporting import client_citation_ids, client_content, client_section_findings
from apps.pmo.activity_feeds import review_sources
from apps.pmo import weekly_client_sources as weekly_sources
from apps.identity.services import active_case_grants
from apps.workflows import factory_reporting as reporting, factory_reporting_drafts as drafts, factory_reporting_sent as sent

from .commands import require_line
from .delivery import PROOF, proof_rows
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj
from .intake import KEY, REF, START_RESULT, progress_result, start_projects
from .intake_sources import positive_id
from .reviews import VERDICT, VERSIONS
from .work import WORK_RESULT, result


PARTS = drafts.DRAFT_VALUES['properties']['parts']
DRAFT = obj({'id': ID, 'values': drafts.DRAFT_VALUES})
WINDOW = {'start_at': DATETIME, 'end_at': DATETIME}
SELECTION = obj({**WINDOW, 'template_id': nullable(ID), 'content_id': nullable(ID)})
SERIAL_DRAFT = obj({'draft_id': ID, 'case_revision': REVISION})
START_FIELDS = {'case_revision': REVISION, 'draft_id': nullable(ID), 'selection': reporting.INPUT,
                'parts': PARTS, 'key': KEY, 'reference': REF, 'background': BOOLEAN}
CORRECTION_FIELDS = {**VERSIONS, 'draft_id': nullable(ID), 'selection': reporting.INPUT, 'parts': PARTS,
                     'reason': {**TEXT, 'maxLength': 2000}}
TEMPLATE = obj({'id': ID, 'name': TEXT, 'version': REVISION})
RECIPIENT = obj({'name': TEXT, 'status': TEXT, 'receipt_id': nullable(ID), 'recorded_at': nullable(DATETIME)})
REVIEW_NOTE = obj({'section': choice(*sorted(reporting.SECTIONS)), 'text': TEXT, 'recorded_at': DATETIME})
REPORT_PREVIEW = obj({'id': ID, 'title': TEXT, 'number': REVISION, 'sections': array(
    obj({'key': choice(*sorted(reporting.SECTIONS)), 'text': {'type': 'string'}}))})
RECORD_GROUPS = ('meetings', 'actions', 'milestones', 'issues', 'changes')
SOURCE_RECORD = obj({'id': ID, 'label': TEXT, 'at': nullable(DATETIME), 'evidence_id': nullable(ID)})
TRACKERS = array(obj({
    'id': ID, 'kind': choice('jira', 'workbook'), 'label': TEXT, 'state': choice('current', 'unavailable', 'stale'),
    'last_checked': nullable(DATETIME), 'last_success': nullable(DATETIME), 'snapshot_id': nullable(ID),
    'count': nullable({'type': 'integer', 'minimum': 0}),
    'items': array(obj({'reference': TEXT, 'description': TEXT, 'status': TEXT}), limit=25),
}))
INVENTORY = obj(dict.fromkeys(RECORD_GROUPS, obj({
    'count': {'type': 'integer', 'minimum': 0}, 'items': array(SOURCE_RECORD, limit=25),
})))


SENDING = obj({'mode': choice('none', 'factory', 'record'), 'can_record_sent': BOOLEAN, 'record_reason': nullable(TEXT),
    'sent': nullable(obj({'to': TEXT, 'how': TEXT, 'where': nullable(TEXT), 'sent_on': TEXT, 'by': TEXT, 'recorded_at': DATETIME})),
    'can_record_answer': BOOLEAN,
    'answers': array(obj({'id': ID, 'text': TEXT, 'answered_on': TEXT, 'by': TEXT, 'recorded_at': DATETIME}))})
DAY = {'type': 'string', 'format': 'date'}
# 10 Dec 2026 (L10 stations): what the week's person changed from Tola's own update, for the Review station
CHANGES = obj({'by': TEXT, 'at': DATETIME, 'reason': {'type': 'string'},
               'items': array(obj({'section': choice(*drafts.THEMES), 'was': {'type': 'string'}, 'now': {'type': 'string'}}), limit=len(drafts.THEMES))})


def name(person):
    return person.get_full_name() or person.username


def sending_state(actor, work, panel):
    """Whether the factory sends the report, or the PM records the send (9 Dec 2026); what is recorded; who may record."""
    out = {'mode': 'none', 'can_record_sent': False, 'record_reason': None, 'sent': None, 'can_record_answer': False, 'answers': []}
    version = panel['document']
    if not version:
        return out
    try:
        require(actor, work.case, 'document.read')
    except PermissionDenied:
        return out
    record = sent.sent_record(work, version)
    reason = sent.why_not_record(actor, work, version) if sent.uses_record(work) or record else None
    out.update(mode='record' if sent.uses_record(work) else 'factory', can_record_sent=sent.uses_record(work) and reason is None,
               record_reason=reason if sent.uses_record(work) else None, answers=sent.client_answers(work, version),
               can_record_answer=bool(record or panel['receipts']) and (work.case_id, 'document.publish') in active_case_grants(actor, [work.case_id])
               and work.status != 'cancelled')
    if record:
        out['sent'] = {'to': record.sent_to, 'how': record.get_how_display(), 'where': record.where or None,
                       'sent_on': record.sent_on.isoformat(), 'by': name(record.actor), 'recorded_at': record.created_at}
    return out


def draft_payload(row):
    return {'id': row.pk, 'values': row.values} if row else None


def complete(actor, case, selection, parts):
    inputs = dict(selection)
    if not inputs['template_id']:
        raise ValidationError('Choose a source-owned weekly client report template.')
    snapshot = reporting.inventory(actor, case, inputs)
    if inputs['content_id']:
        if any(part['text'] or part['evidence_ids'] for part in parts.values()):
            raise ValidationError('Choose an existing narrative or enter a new cited narrative.')
        client_content(case, snapshot, inputs['content_id'])
        return inputs
    allowed = client_citation_ids(case, snapshot)
    sections = {}
    for key, part in parts.items():
        text = part['text'].strip()
        ids = sorted(part['evidence_ids'])
        findings = client_section_findings(text, ids, allowed)
        if findings:
            raise Problem(422, 'invalid_input', 'Check the cited records and text for each section.',
                          fields=[{'name': f'parts.{key}.{name}', 'message': msg} for name, msg in findings.items()])
        sections[key] = {'text': text, 'evidence_ids': ids}
    payload = json.dumps({'protocol': 'pmo-weekly-client-content/v1', 'sections': sections}, sort_keys=True)
    source = 'Human-supplied weekly client narrative'
    evidence = case.evidence.filter(kind='agent_private_report_content', body=payload, created_by=actor,
                                    source=source).order_by('-pk').first()
    if evidence is None:
        evidence = add_evidence(actor, case.pk, 'agent_private_report_content', payload, source)
    inputs['content_id'] = evidence.pk
    return inputs


def inventory_view(snapshot, pins):
    """The week's records by kind: how many there are and the first 25, each with its dated source where it is cited."""
    inventory = {}
    for key in RECORD_GROUPS:
        records = []
        for item in snapshot[key][:25]:
            if key == 'milestones':
                label, at, evidence_id = item.name, item.completed_at, item.evidence_id
            else:
                label, current = item.reference, item.current
                at = (current.occurred_at if key == 'meetings' else getattr(current, 'created_at', None))
                evidence_id = getattr(current, 'evidence_id', None)
            records.append({'id': item.pk, 'label': label, 'at': at, 'evidence_id': evidence_id if evidence_id in pins else None})
        inventory[key] = {'count': len(snapshot[key]), 'items': records}
    return inventory


def content_sections(work, head_id):
    """The words of the update the work's source head pointed at, by section; None where they cannot be read as plain text."""
    head = Evidence.objects.filter(case=work.case, pk=head_id).first()
    try:
        content = Evidence.objects.get(case=work.case, pk=json.loads(head.body)['inputs']['content_id'])
        sections = json.loads(content.body)['sections']
    except (AttributeError, KeyError, TypeError, ValueError, Evidence.DoesNotExist):
        return None
    return {key: sections[key] for key in drafts.THEMES if isinstance(sections.get(key), str)}


def changes_from_tola(work):
    """What was changed in the update since Tola prepared it (the last time Tola prepared it), by whom, when and why; None if nothing."""
    rows = Audit.objects.filter(case=work.case, action='factory.reporting_corrected', data__work=work.pk).select_related('actor').order_by('pk')
    tola = rows.filter(data__reason=reporting.TOLA_PREPARED).last()
    last = rows.last()
    if tola is None or last is None or last.pk == tola.pk:
        return None
    was, now = content_sections(work, tola.data.get('current')), content_sections(work, last.data.get('current'))
    if not was or not now:
        return None
    items = [{'section': key, 'was': was[key], 'now': now[key]} for key in drafts.THEMES if key in was and key in now and was[key] != now[key]]
    return {'by': name(last.actor), 'at': last.created_at, 'reason': str(last.data.get('reason', '')), 'items': items} if items else None


def sources(actor, case, window, before):
    with limit_queries(600):
        picked = Template.objects.filter(case=case, definition__document_type='status_report')
        candidate_ids = list(picked.order_by('-pk').values_list('pk', flat=True)[:25])
        templates = []
        try:
            require(actor, case, 'document.read')
        except PermissionDenied:
            pass
        else:
            visible = visible_templates(actor, case, candidate_ids=candidate_ids, budget=ReadBudget())
            for template in visible.order_by('-pk'):
                definition = template.definition
                if reporting.SECTIONS.issubset(definition['required_fields']) and set(definition['audience_fields'].get('client', [])) == reporting.SECTIONS:
                    templates.append({'id': template.pk, 'name': template.name, 'version': template.version})
        narratives = case.evidence.filter(kind='agent_private_report_content').exclude(forecast_private_query()).only(
            'id', 'version', 'kind').order_by('-pk')[:25]
        proofs, next_before, inventory = [], None, None
        if window:
            snapshot = reporting.inventory(actor, case, {**window, 'template_id': None, 'content_id': None})
            pins = client_citation_ids(case, snapshot)
            selected = case.evidence.filter(pk__in=pins)
            inventory = inventory_view(snapshot, pins)
            if before:
                selected = selected.filter(pk__lt=before)
            ordered = list(selected.only('id', 'version', 'kind').order_by('-pk')[:51])
            proofs = proof_rows(ordered[:50])
            next_before = ordered[49].pk if len(ordered) > 50 else None
        return {'templates': templates, 'narratives': proof_rows(narratives), 'evidence': proofs,
                'next_before': next_before, 'inventory': inventory, 'activity_sources': review_sources(actor, case)}


@endpoint(response=obj({'case_revision': REVISION, 'draft': nullable(DRAFT), 'templates': array(TEMPLATE, limit=25),
    'narratives': array(PROOF, limit=25), 'evidence': array(PROOF, limit=50), 'next_before': nullable(ID),
    'inventory': nullable(INVENTORY), 'activity_sources': TRACKERS}, optional=('activity_sources',)),
    query={**WINDOW, 'before': ID},
    summary='Read the private weekly draft and exact source choices for an elapsed period')
def intake_options(request, case_id):
    actor = request.user
    case = get_object_or_404(start_projects(actor, reporting.DEFINITION), pk=case_id)
    draft = drafts.current(actor, case)
    window = {key: request.GET[key] for key in WINDOW if key in request.GET}
    if window and len(window) != len(WINDOW):
        raise ValidationError('Choose both boundaries of the elapsed reporting period.')
    return {'case_revision': case.revision, 'draft': draft_payload(draft), **sources(actor, case, window, positive_id(request, 'before'))}


@endpoint(method='POST', request=obj({'action': choice('save_draft', 'start'), **START_FIELDS}),
          response={'oneOf': [SERIAL_DRAFT, START_RESULT]}, status=201,
          summary='Save a private weekly draft or submit cited content for native review and delivery')
@transaction.atomic
def intake_command(request, case_id, *, body):
    actor = request.user
    case = get_object_or_404(start_projects(actor, reporting.DEFINITION), pk=case_id)
    case, draft = drafts.lock_intake(actor, case.pk, body['case_revision'], body['draft_id'])
    selection, parts = body['selection'], body['parts']
    if draft and draft.values['key'] != body['key']:
        raise ValidationError('Continue the current draft with its original request key.')
    if body['action'] == 'save_draft':
        values = dict(selection=selection, parts=parts, **{key: body[key] for key in ('key', 'reference', 'background')})
        saved = drafts.record(actor, case, values, draft)
        return {'draft_id': saved.pk, 'case_revision': case.revision}
    inputs = complete(actor, case, selection, parts)
    case.refresh_from_db(fields=['revision'])
    work = reporting.start(actor, case.pk, body['key'], inputs, body['reference'], case.revision)
    drafts.mark_submitted(draft, work)
    return progress_result(actor, work, body['background'])


def review_context(actor, work, panel, return_id):
    version = panel['document']
    if not version:
        return None, None, []
    require(actor, work.case, 'document.read')
    returned = panel['return_review']
    can_inspect = (actor.pk == version.created_by_id or panel['can_correct'] or panel['review_verdicts'] or panel['lead_turn']
                   or returned is not None and actor.pk == returned.actor_id or version.reviews.filter(actor=actor).exists())
    if not can_inspect:
        return None, None, []
    preview = {'id': version.pk, 'title': version.document.title, 'number': version.number,
               'sections': [{'key': part['heading'], 'text': part['text']}
                            for part in version.payload['sections'] if part['heading'] in reporting.SECTIONS]}
    return_note = returned.note if returned and returned.pk == return_id else None
    observation = FactoryAttempt.objects.filter(
        activity__work=work, activity__kind='ACT04', phase='observed', result__head=work.source_head_id,
        result__investigation__selected_inventory_current=True,
    ).order_by('-pk').first()
    if not observation or panel.get('readiness_changed'):
        return preview, return_note, []
    investigation = observation.result['investigation']
    if investigation.get('manifest') != panel['data']['manifest']:
        return preview, return_note, []
    notes = []
    if investigation.get('coverage'):
        notes.append(('executive_summary', investigation['coverage']))
    counts = investigation.get('counts', {})
    if type(counts.get('milestones_in_period')) is int:
        notes.append(('timeline', f"{counts['milestones_in_period']} milestone completions are in the selected evidence."))
    gaps = investigation.get('commitment_gaps', [])
    if gaps:
        notes.append(('next_steps', f'{len(gaps)} recorded commitments are missing an owner or deadline.'))
    unsupported = investigation.get('unsupported_claims', [])
    if unsupported:
        notes.append(('risks', 'Check these unsupported claims before approval. ' + '; '.join(unsupported)))
    return preview, return_note, [{'section': key, 'text': text, 'recorded_at': observation.created_at} for key, text in notes]


@endpoint(response=obj({**VERSIONS, 'selection': SELECTION, 'editable_parts': nullable(PARTS), 'draft': nullable(DRAFT),
    'return_review_id': nullable(ID), 'can_correct': BOOLEAN, 'document_version_id': nullable(ID),
    'return_note': nullable({'type': 'string'}), 'preview': nullable(REPORT_PREVIEW), 'review_notes': array(REVIEW_NOTE),
    'review_verdicts': array(VERDICT), 'recipients': array(RECIPIENT), 'next_action': TEXT,
    'evidence': array(PROOF, limit=50), 'activity_sources': TRACKERS, 'citations': array(TEXT),
    'writing': nullable(obj({'state':choice('queued','writing','ready','failed'), 'message':{'type':'string'}, 'generation':nullable(TEXT)})),
    'source_checks': nullable(obj({'token': nullable(TEXT), 'details': array(TEXT)})),
    'final_checks': array(obj({'state':choice('pending','failed','complete'), 'message':TEXT,
                               'checked_at':nullable(DATETIME), 'generation':nullable(TEXT)})),
    'template_options': array(TEMPLATE), 'deck_url': nullable(TEXT), 'sending': SENDING,
    'sources_changed': BOOLEAN, 'week': nullable(INVENTORY), 'collected_at': DATETIME, 'changes': nullable(CHANGES)},
    optional=('activity_sources','citations','template_options','deck_url','writing','source_checks','final_checks','sending','sources_changed','week','collected_at','changes')),
    summary='Read sources, returned drafts, review and exact weekly report receipts')
@read_observation
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, reporting.DEFINITION)
    with limit_queries(900):
        panel = reporting.projection(actor, work)
        inputs = panel['data']['inputs']
        return_id = drafts.return_review_id(work)
        draft, sections, proofs, snapshot = None, None, [], None
        can_correct = panel['can_correct']
        if can_correct:
            try:
                snapshot = reporting.inventory(actor, work.case, {**inputs, 'content_id': None})
                selected = work.case.evidence.filter(pk__in=client_citation_ids(work.case, snapshot)).only('id', 'kind', 'version')
                proofs = proof_rows(selected.order_by('-pk')[:50])
                if inputs['content_id']:
                    _, current_sections = client_content(work.case, snapshot, inputs['content_id'])
                    sections = {key:current_sections[key] for key in drafts.THEMES}
            except (PermissionDenied, ValidationError):
                pass
            draft = drafts.current(actor, work.case, work, return_id)
        try:
            preview, return_note, notes = review_context(actor, work, panel, return_id)
        except PermissionDenied:
            preview, return_note, notes = None, None, []
        week = None
        if can_correct or preview:
            try:
                snapshot = snapshot or reporting.inventory(actor, work.case, {**inputs, 'content_id': None})
                week = inventory_view(snapshot, client_citation_ids(work.case, snapshot))
            except (PermissionDenied, ValidationError):
                pass
    checks = weekly_draft_checks.for_review(work, panel['document'], actor) if preview and panel['review_verdicts'] else None
    content = work.case.evidence.filter(pk=inputs['content_id']).first() if preview or can_correct else None
    templates = sources(actor, work.case, None, None)['templates'] if can_correct and (not panel['document'] or return_id) else []
    return {'expected_revision': work.revision, 'case_revision': work.case.revision, 'selection': inputs,
            'writing': weekly_writer.status(work) if can_correct or preview else None,
            'citations': weekly_sources.citations(actor, work.case, content), 'template_options': templates,
            'deck_url': approved_deck_url(work, panel['document']) if preview else None,
            'editable_parts': sections, 'draft': draft_payload(draft), 'return_review_id': return_id,
            'can_correct': can_correct, 'document_version_id': panel['document'].pk if panel['document'] else None,
            'preview': preview, 'return_note': return_note, 'review_notes': notes,
            'source_checks': {key: checks[key] for key in ('token', 'details')} if checks else None,
            'final_checks': weekly_draft_checks.final_checks(work, inputs['content_id']) if preview else [],
            'activity_sources': review_sources(actor, work.case) if preview or can_correct else [],
            'sending': sending_state(actor, work, panel), 'sources_changed': panel['sources_changed'], 'week': week,
            'collected_at': panel['data']['captured_at'], 'changes': changes_from_tola(work) if preview else None,
            'review_verdicts': panel['review_verdicts'], 'next_action': panel['next_action'], 'evidence': proofs,
            'recipients': [{'name': item['recipient'], 'status': item['status'], 'recorded_at': item['at'],
                            'receipt_id': item['receipt'].pk if item['receipt'] else None} for item in panel['delivery']]}


@endpoint(method='POST', request=obj({'action': choice('save_draft', 'correct'), **CORRECTION_FIELDS}),
          response={'oneOf': [SERIAL_DRAFT, WORK_RESULT]}, status=201,
          summary='Save a private correction draft or replace the report narrative for fresh review')
@transaction.atomic
def correction(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, reporting.DEFINITION)
    revision = body['expected_revision']
    case, work, returned, draft = drafts.lock_correction(actor, work.pk, revision, body['case_revision'], body['draft_id'])
    selection, parts = body['selection'], body['parts']
    if body['action'] == 'save_draft':
        saved = drafts.record(actor, case, {'selection': selection, 'parts': parts, 'reason': body['reason']}, draft,
                              work=work, return_id=returned)
        return {'draft_id': saved.pk, 'case_revision': case.revision}
    former = case.evidence.filter(pk=reporting.source(work,actor,False)['inputs']['content_id'], source=weekly_sources.SOURCE).first()
    if former and selection['content_id'] in (None,former.pk) and all(part['evidence_ids'] == [former.pk] for part in parts.values()):
        old = json.loads(former.body)
        weekly_sources.verified(case, former, old)
        sections = {**old['sections'], **{key:part['text'].strip() for key,part in parts.items()}}
        inputs = dict(selection, content_id=weekly_sources.save(actor, case, old['sources'], sections).pk)
    else:
        inputs = complete(actor, case, selection, parts)
    case.refresh_from_db(fields=['revision'])
    corrected = reporting.correct(actor, work.pk, revision, case.revision, inputs, body['reason'])
    drafts.mark_submitted(draft, corrected)
    return result(corrected)


@endpoint(method='POST', request=obj({**VERSIONS, 'template_id': ID, 'objective': {'type':'string','maxLength':2000},
    'dependencies': {'type':'string','maxLength':2000}, 'notes':obj({k:{'type':'string','maxLength':4000} for k in drafts.THEMES}, optional=drafts.THEMES)}, optional=('notes',)), response=WORK_RESULT,
    summary='Prepare the weekly client report from dated project facts for independent review')
@transaction.atomic
def prepare(request, work_id, *, body):
    from apps.core.services import lock_case
    from apps.workflows.models import FactoryWork
    actor = request.user
    require_line(actor, work_id, reporting.DEFINITION)
    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case','source_head').get(pk=work_id)
    case = lock_case(actor, work.case_id, 'factory.manage', body['case_revision'])
    reporting.require_correctable(work, body['expected_revision'])
    if work.status == 'verified' or work.cancel_requested or reporting.document(work) and not drafts.return_review_id(work):
        raise ValidationError('Use the current review or request a correction first.')
    if body['template_id'] not in [t['id'] for t in sources(actor, case, None, None)['templates']]:
        raise ValidationError('Choose an available client weekly report template.')
    weekly_writer.reserve(actor, work, body)
    return result(work)


def approved_deck_url(work, version):
    from apps.documents.controlled import validate_review
    if not version or version.document.current_id != version.pk:
        return None
    try:
        if validate_review(work.case, version):
            return f'/api/v1/work/{work.pk}/weekly-report/deck/{version.pk}'
    except (PermissionDenied, ValidationError):
        pass
    return None


@endpoint(response={'type':'string','format':'binary'},
    media_type='application/vnd.openxmlformats-officedocument.presentationml.presentation',
    summary='Download the exact approved weekly report as a client PowerPoint')
def deck(request, work_id, version_id):
    from django.http import Http404, HttpResponse
    from apps.documents.models import PublicationReceipt
    from apps.pmo.models import MinutesReportBinding
    from apps.pmo.weekly_deck import MIME, render
    receipt = (PublicationReceipt.objects.select_related('publication__version__document__case')
        .filter(publication__factory_work_id=work_id, publication__version_id=version_id,
                publication__factory_work__definition=reporting.DEFINITION, recipient=request.user).first())
    if receipt:
        version = receipt.publication.version
        require(request.user, version.document.case, 'document.receive:' + version.audience)
        if receipt.payload_sha256 != version.payload_sha256:
            raise Http404
    else:
        work = require_line(request.user, work_id, reporting.DEFINITION)
        require(request.user, work.case,'document.read')
        _, version, _ = reporting.bound_document(work, request.user)
        if version.pk != version_id or not approved_deck_url(work, version):
            raise Http404
    binding = get_object_or_404(MinutesReportBinding.objects.select_related('version','report'),
        version_id=version_id, report__kind='weekly_client', version__audience='client')
    return HttpResponse(render(binding.version, binding.report), content_type=MIME,
        headers={'Content-Disposition': f'attachment; filename="weekly-report-{version_id}.pptx"', 'Cache-Control':'private, no-store'})


@endpoint(method='POST', request=obj({**VERSIONS, 'sent_to': {**TEXT, 'maxLength': 160},
    'how': choice(*[key for key, _ in sent.WeeklySentRecord.HOW]), 'where': {**TEXT, 'maxLength': 300}, 'sent_on': DAY, 'operation_key': UUID},
    optional=('where',)), response=WORK_RESULT,
    summary='Record that the approved weekly report was sent to the client (sending is not set up)')
def record_sent(request, work_id, *, body):
    from django.utils.dateparse import parse_date
    work = require_line(request.user, work_id, reporting.DEFINITION)
    sent.record_sent(request.user, work.pk, body['expected_revision'], body['case_revision'], body['sent_to'], body['how'],
                     body.get('where', ''), parse_date(body['sent_on']), body['operation_key'])
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)


@endpoint(method='POST', request=obj({**VERSIONS, 'answer': {**TEXT, 'maxLength': 2000}, 'answered_on': DAY}), response=WORK_RESULT,
    summary='Record the client’s answer to the weekly report (optional)')
def record_answer(request, work_id, *, body):
    from django.utils.dateparse import parse_date
    work = require_line(request.user, work_id, reporting.DEFINITION)
    sent.record_client_answer(request.user, work.pk, body['expected_revision'], body['case_revision'], body['answer'],
                              parse_date(body['answered_on']))
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)

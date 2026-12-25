"""P43: cited suggestions, human commitments, current native minutes and optional P53 delivery.

No internal approval chain is invented. Capturing minutes neither completes actions
nor approves a baseline change. Operational extraction has no synthetic fallback.
"""
import hashlib,json,re
from copy import deepcopy
from datetime import timedelta
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from apps.core.models import Audit,Evidence
from apps.core.read_observation import is_observing, observed_fact, observed_value, read_observation
from apps.core.evidence_access import restricted
from apps.core.services import lock_case,add_evidence,event
from apps.identity.services import require
from apps.documents.contracts import digest,validate
from apps.documents.models import Template,Publication,PublicationJob,PublicationReceipt
from apps.pmo import meetings,reporting
from apps.pmo.models import Meeting,MeetingVersion,ActionItem,MinutesReportBinding,MinutesSentRecord
from apps.pmo.services import subject
from apps.agents.models import AgentRun, CaseUpload
from .models import FactoryWork as Work,FactoryActivity as Activity,FactoryAttempt as Attempt
from .models import HumanTask
from .factory_delivery import investigation_key
from .factory_handover import pending_job

DEFINITION='pmo-minutes/v1'
TOLA_READING='tola_notes_v1'  # the minutes setting's `extraction_provider` once PSL allows Tola to read notes (D-250)
KIND='agent_private_minutes_intake'
PROTOCOL='factory-minutes-intake/v1'
UPLOADED_NOTES='psl:minutes-notes-upload:'
UPLOADED_NOTES_AUDIT='factory.minutes_upload_admitted'
ID={'type':'integer','minimum':1}
NULLID={'anyOf':[ID,{'type':'null'}]}
def obj(properties):return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}
def text(limit):return {'type':'string','minLength':1,'maxLength':limit}
SELECTION=obj({'protocol':{'const':PROTOCOL},'meeting_version_id':NULLID,'evidence_id':ID,'template_id':ID,'audience':{'enum':['internal','client']},'publish':{'type':'boolean'}})
UPLOAD_SELECTION = obj({**SELECTION['properties'], 'evidence_id': {'type': 'null'}})
def obj_optional(properties,optional):
    return {'type':'object','properties':properties,'required':[k for k in properties if k not in optional],'additionalProperties':False}
FIELDS=obj_optional({'kind':{'enum':meetings.MEETING_KINDS},'occurred_at':text(80),'purpose':text(240),'summary':text(16000),'participant_ids':{'type':'array','maxItems':50,'uniqueItems':True,'items':ID},
 'decisions':{'type':'array','maxItems':50,'items':obj({'text':text(2000),'evidence_id':ID,'change_evidence_id':NULLID})},
 'actions':{'type':'array','maxItems':50,'items':obj_optional({'reference':text(160),'description':text(1000),'owner_id':NULLID,'client_owner':text(160),'due_at':{'anyOf':[text(80),{'type':'null'}]},'evidence_id':ID,'change_evidence_id':NULLID,'reason':text(4000)},('reference','reason','change_evidence_id','client_owner'))},
 'client_attendee_keys':{'type':'array','maxItems':50,'uniqueItems':True,'items':text(80)},
 'existing_action_ids':{'type':'array','maxItems':50,'uniqueItems':True,'items':ID},'note':text(2000)},('note','existing_action_ids','client_attendee_keys'))
DEFAULT_REASON='Recorded by the project manager from the meeting.'
DEFAULT_NOTE='Confirmed by the project manager against the meeting notes.'

def with_defaults(case,fields):
    """9 Dec 2026: the action reference is automatic (ACT-001 ...), the reason and the check note are optional."""
    fields=dict(fields);fields.setdefault('existing_action_ids',[]);fields.setdefault('client_attendee_keys',[]);fields['note']=(fields.get('note') or '').strip() or DEFAULT_NOTE
    taken=set(ActionItem.objects.filter(case=case).values_list('reference',flat=True));number=len(taken);rows=[]
    for item in fields.get('actions',[]):
        item=dict(item)
        if not (item.get('reference') or '').strip():
            number+=1
            while f'ACT-{number:03d}' in taken:number+=1
            item['reference']=f'ACT-{number:03d}';taken.add(item['reference'])
        item['reason']=(item.get('reason') or '').strip() or DEFAULT_REASON
        item.setdefault('change_evidence_id',None);item['client_owner']=' '.join((item.get('client_owner') or '').split());rows.append(item)
    if 'actions' in fields:fields['actions']=rows
    return fields

PLAIN={'A PMO Lead approval of this exact outward projection is required':'The PMO Lead has not approved these minutes yet.'}
def finding(exc):
    text='; '.join(exc.messages) if isinstance(exc,ValidationError) else str(exc)
    return PLAIN.get(text,text)
def readable(actor,case):
    from apps.core.workbench import active
    active(actor)
    for action in ['case.read','meeting.read']:require(actor,case,action)

def _selected_note(case, evidence_id):
    e=subject(case,evidence_id,'meeting_notes')
    if restricted(e) or not e.body.strip() or len(e.body)>16000:raise ValidationError('Bounded authorized meeting notes required')
    if e.source.startswith(UPLOADED_NOTES):
        pin = Audit.objects.filter(case=case, actor_id=e.created_by_id, action=UPLOADED_NOTES_AUDIT,
                                   data__evidence=e.pk, data__notes_sha256=e.sha256).first()
        upload_id = pin.data.get('upload') if pin else None
        upload = CaseUpload.objects.filter(case=case, actor_id=e.created_by_id, pk=upload_id).first() if type(upload_id) is int else None
        if not upload or e.source != UPLOADED_NOTES + str(upload.pk) or upload.sha256 != pin.data.get('file_sha256'):
            raise ValidationError('The exact uploaded notes and their source proof are required')
    return e

def _selected_template(case, data):
    t=Template.objects.filter(case=case,pk=data['template_id'],definition__document_type='minutes').first()
    if not t or data['audience'] not in t.definition['audience_fields']:raise ValidationError('Same-project minutes template and supported audience required')
    if data['meeting_version_id'] is not None and not MeetingVersion.objects.filter(pk=data['meeting_version_id'],meeting__case=case).exists():raise ValidationError('Select an existing meeting version from this project')
    return t

def _selection_fact(case, key, read):
    # Commands always read fresh. A caller may modify the returned models, so
    # keep a private copy within this one read-only observation.
    if not is_observing():
        return read()
    return deepcopy(observed_value(('minutes.selection', case._state.db, case.pk, case.revision, key), read))

def selection(actor,case,data):
    readable(actor,case);validate(SELECTION,data)
    if case.kind!='project' or data['publish']!=(data['audience']=='client'):raise ValidationError('Choose internal repository minutes or explicitly requested client publication')
    # Reader and uploader authority still depend on the current subject scope.
    e = _selection_fact(case, ('note', data['evidence_id']), lambda: _selected_note(case, data['evidence_id']))
    if e.source.startswith(UPLOADED_NOTES):
        readable(e.created_by, case)
        require(e.created_by, case, 'evidence.add')
    key = ('template', data['template_id'], data['audience'], data['meeting_version_id'])
    return e, _selection_fact(case, key, lambda: _selected_template(case, data))

def meeting_intent(case,reference,data):
    m=Meeting.objects.select_related('current').filter(case=case,reference=reference).first()
    selected=data['meeting_version_id']
    if m:
        if selected is None:raise ValidationError('Meeting reference already exists; explicitly select its current version before revising it')
        if m.current_id!=selected:raise ValidationError('STALE_VERSION: select the exact current version of this meeting reference')
    elif selected is not None:raise ValidationError('Selected meeting version does not match the requested meeting reference')
    return m

@observed_fact
def _intake_action(e, author_id, sha256):
    a=Audit.objects.filter(case_id=e.case_id,actor_id=author_id,action__in=['factory.minutes_intake','factory.minutes_source'],data={'evidence_id':e.pk,'sha256':sha256}).first()
    if not a:raise ValidationError('Exact minutes intake provenance required')
    return a.action

def source(work,actor=None,current=True):
    actor=actor or work.actor;e=work.source_head
    if not e or e.case_id!=work.case_id or e.kind!=KIND or e.sha256!=hashlib.sha256(e.body.encode()).hexdigest():raise ValidationError('Exact immutable minutes intake required')
    try:data=json.loads(e.body)
    except (TypeError,ValueError):raise ValidationError('Typed minutes source required') from None
    note,template=selection(actor,work.case,data)
    action = _intake_action(e, e.created_by_id, e.sha256)
    if current:
        readable(e.created_by,work.case)
        require(e.created_by,work.case,'factory.start' if action=='factory.minutes_intake' else 'factory.manage')
    return data,note,template

def capture(actor,case,data,action):
    e=add_evidence(actor,case.pk,KIND,json.dumps(data,sort_keys=True),'psl:'+PROTOCOL)
    event(actor,case,action,evidence_id=e.pk,sha256=e.sha256);return e

@transaction.atomic
def start(actor,case_id,key,reference,data,expected):
    from .factory import access
    c=lock_case(actor,case_id,'factory.start');access(actor,c,'factory.start',DEFINITION);require(actor,c,'evidence.add');selection(actor,c,data)
    if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',key) or not isinstance(reference,str) or not reference.strip() or len(reference)>160:raise ValidationError('Bounded key and meeting reference required')
    request={'reference':reference};sha=digest(request);business=digest([str(c.pk),DEFINITION,reference])
    old=Work.objects.filter(case=c).filter(Q(key=key)|Q(definition=DEFINITION,business_key=business)).first()
    if old:
        if old.actor_id!=actor.pk or old.definition!=DEFINITION or old.request_hash!=sha or source(old,actor)[0]!=data:raise ValidationError('IDEMPOTENCY_CONFLICT: correct existing minutes work')
        return old
    if type(expected) is not int or expected!=c.revision:raise ValidationError('STALE_VERSION: refresh project before intake')
    meeting_intent(c,reference,data)
    w=Work.objects.create(case=c,actor=actor,key=key,definition=DEFINITION,request=request,request_hash=sha,business_key=business,source_head=capture(actor,c,data,'factory.minutes_intake'))
    event(actor,c,'factory.started',work=w.pk,definition=DEFINITION);return w


@transaction.atomic
def start_uploaded(actor, case_id, key, reference, data, expected, file):
    from pathlib import PurePath
    from xml.etree.ElementTree import ParseError
    from zipfile import BadZipFile
    from pypdf.errors import PdfReadError
    from adapters import case_uploads, upload_text
    from apps.agents.upload_views import upload_file
    from .factory import access

    case = lock_case(actor, case_id, 'factory.start')
    access(actor, case, 'factory.start', DEFINITION)
    require(actor, case, 'evidence.add')
    if file is None or not 0 < file.size <= case_uploads.LIMIT or PurePath(file.name).suffix.lower() not in ('.txt', '.docx', '.pdf', '.xlsx'):
        raise ValidationError('Choose a readable text, Word, Excel or PDF file up to 5 MiB.')
    if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', key)
            or not isinstance(reference, str) or not reference.strip() or len(reference) > 160):
        raise ValidationError('Provide a valid meeting reference.')
    validate(UPLOAD_SELECTION, data)
    template = Template.objects.filter(case=case, pk=data['template_id'], definition__document_type='minutes').first()
    if not template or data['audience'] not in template.definition['audience_fields'] or data['publish'] != (data['audience'] == 'client'):
        raise ValidationError('Choose a current minutes template for the intended audience.')
    file_bytes = file.read(case_uploads.LIMIT + 1)
    file.seek(0)
    if len(file_bytes) != file.size:
        raise ValidationError('The file changed while it was read. Choose it again.')
    fingerprint = hashlib.sha256(file_bytes).hexdigest()
    upload = CaseUpload.objects.filter(case=case, actor=actor, sha256=fingerprint).order_by('pk').first()
    note = (Evidence.objects.filter(case=case, created_by=actor, kind='meeting_notes',
                                    source=UPLOADED_NOTES + str(upload.pk)).first() if upload else None)
    if note:
        return start(actor, case.pk, key, reference, {**data, 'evidence_id': note.pk}, expected)
    if case.revision != expected:
        raise ValidationError('Stale revision; refresh before retrying')
    meeting_intent(case, reference, data)
    try:
        text = upload_text.extract(file.name, file_bytes)
    except (BadZipFile, ParseError, PdfReadError, ValueError, IndexError) as exc:
        raise ValidationError('The file could not be read as meeting notes. Choose another copy.') from exc
    try:
        upload = upload_file(actor, case, file)
    except OSError as exc:
        raise ValidationError('Private storage is unavailable. Try again later.') from exc
    if upload.sha256 != fingerprint:
        raise ValidationError('The file changed during upload. Choose it again.')
    note = add_evidence(actor, case.pk, 'meeting_notes', text, UPLOADED_NOTES + str(upload.pk))
    event(actor, case, UPLOADED_NOTES_AUDIT, evidence=note.pk, notes_sha256=note.sha256,
          upload=upload.pk, file_sha256=upload.sha256)
    case.refresh_from_db(fields=['revision'])
    return start(actor, case.pk, key, reference, {**data, 'evidence_id': note.pk}, case.revision)

def observed(work,field):
    return Attempt.objects.filter(activity__work=work,phase='observed',result__head=work.source_head_id,**{'result__has_key':field}).order_by('-pk').values_list('result__'+field,flat=True).first()

def extraction(work):
    return AgentRun.objects.filter(pk=observed(work,'extraction'),case=work.case,process_id='P43').first()

def confirmation(work):
    return _confirmation(work, work.source_head_id)

@observed_fact
def _confirmation(work, head_id):
    return Audit.objects.filter(case=work.case,action='factory.minutes_confirmed',data__work=work.pk,data__head=head_id).order_by('-pk').first()

def confirmed_meeting(work,actor=None):
    data,_,_=source(work,actor);a=confirmation(work)
    if not a:raise ValidationError('Human confirmation of actual decisions, attribution and commitments required')
    readable(a.actor,work.case);require(a.actor,work.case,'meeting.record')
    m=Meeting.objects.select_related('current').filter(case=work.case,reference=work.request['reference'],current_id=a.data['meeting_version']).first()
    if not m or m.current.created_by_id!=a.actor_id:raise ValidationError('Meeting was corrected; confirm the current source and attribution')
    predecessor=data['meeting_version_id']
    if predecessor is None and m.current.number!=1 or predecessor is not None and not MeetingVersion.objects.filter(pk=predecessor,meeting=m,number=m.current.number-1).exists():raise ValidationError('Confirmed minutes must retain the exact selected native predecessor')
    return m

def document(work):
    return _document(work, work.source_head_id)

@observed_fact
def _document(work, _head_id):
    # Include the exact source head in the fact key used by observed().
    return MinutesReportBinding.objects.select_related('version__document','version__template','meeting__current').filter(version_id=observed(work,'document_version'),meeting__case=work.case).first()

def settled(work):
    from apps.agents.factory_coordinator import pending,has_receipt
    if work.lease_until and work.lease_until>timezone.now():raise ValidationError('CONFLICT: current worker owns this work')
    p=pending(work)
    if p and not has_receipt(p):raise ValidationError('Reconcile original planning response first')
    if PublicationJob.objects.filter(publication__factory_work=work,status__in=['pending','unknown','leased','held']).exists():raise ValidationError('Resolve original publication before replacing sources')

def human_work(actor,work_id,expected,case_expected,exact=True):
    from .factory import access
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);w.case=lock_case(actor,w.case_id,'meeting.read',case_expected if exact else None)
    if type(expected) is not int or exact and w.revision!=expected or w.cancel_requested or w.status in ['cancelled','followup_needed']:raise ValidationError('Refresh active minutes work')
    settled(w);return w

@transaction.atomic
def confirm(actor,work_id,expected,case_expected,fields,extraction_id):
    w=human_work(actor,work_id,expected,case_expected);data,note,_=source(w,actor);validate(FIELDS,fields);fields=with_defaults(w.case,fields)
    prior=confirmation(w)
    if prior:raise ValidationError('This source already has a confirmation; record a source correction first')
    r=extraction(w)
    if extraction_id is not None and (type(extraction_id) is not int or extraction_id<1) or extraction_id!=(r.pk if r else None):raise ValidationError('Inspect the exact latest extraction before confirming attribution')
    if not fields['note'].strip():raise ValidationError('Explain the human attribution and commitment check')
    # Human authors every decision and assignment. Suggestions never supply authority.
    for d in fields['decisions']:
        if d['evidence_id']!=note.pk:raise ValidationError('Confirmed decisions must cite selected meeting notes')
    for a in fields['actions']:
        if a['evidence_id']!=note.pk:raise ValidationError('Confirmed actions must cite selected meeting notes')
        if a['owner_id'] is not None and a['client_owner']:raise ValidationError('An action has either a PSL owner or a client owner, not both.')
    from apps.core import client_project_people
    attendees=client_project_people.chosen_attendees(actor,w.case,fields['client_attendee_keys']) if fields['client_attendee_keys'] else []
    m=meeting_intent(w.case,w.request['reference'],data)
    duplicate=ActionItem.objects.filter(case=w.case,reference__in=[a['reference'] for a in fields['actions']]).order_by('pk').first()
    if duplicate:raise ValidationError('Action reference '+duplicate.reference+' already exists. Retain existing action ID '+str(duplicate.pk)+'; use native action management for owner or deadline changes.')
    v=meetings.record_meeting(actor,w.case_id,w.request['reference'],fields['kind'],fields['occurred_at'],fields['purpose'],fields['summary'],fields['participant_ids'],fields['decisions'],note.pk,w.case.revision,m.pk if m else None,client_attendees=attendees)
    for item in fields['actions']:
        w.case.refresh_from_db();meetings.create_action(actor,w.case_id,item['reference'],item['description'],item['owner_id'],item['due_at'],note.pk,item['reason'],w.case.revision,v.meeting_id,change_evidence_id=item['change_evidence_id'],client_owner=item['client_owner'])
    linked=set(meetings.meeting_actions(v.meeting).values_list('pk',flat=True))
    for pk in fields['existing_action_ids']:
        if not ActionItem.objects.filter(pk=pk,case=w.case).exists():raise ValidationError('Same-project existing action required')
        if pk not in linked:
            w.case.refresh_from_db();meetings.link_action(actor,w.case_id,v.meeting_id,pk,note.pk,w.case.revision)
    a=event(actor,w.case,'factory.minutes_confirmed',work=w.pk,head=w.source_head_id,meeting_version=v.pk,extraction=extraction_id,fields=fields,scope_changed=False,actions_completed=False)
    w.status='ready';w.finding='';w.revision+=1;w.save()
    from .factory_progress import wake_waiting
    wake_waiting(w.pk)
    return a

def by_record(case):
    """True when the factory's own sending is not set up for the project: the PM records that client minutes were sent (D-233)."""
    from apps.pmo import sow_sent
    return not sow_sent.sending_set_up(case)

def sent_record(work,b=None):
    b=b or document(work)
    return MinutesSentRecord.objects.filter(version=b.version,source_head=work.source_head,case=work.case).first() if b else None

def client_answers(work,b=None):
    b=b or document(work)
    if not b:return []
    return [{'id':a.pk,'text':a.data['text'],'answered_on':a.data['answered_on'],'by':a.actor.get_full_name() or a.actor.username,'recorded_at':a.created_at}
            for a in Audit.objects.filter(case=work.case,action='factory.minutes_client_answer',data__work=work.pk,data__version=b.version_id).select_related('actor').order_by('pk')]

def why_not_record(actor,work,data=None,b=None):
    """Why this reader cannot record the send now, in plain words, or None."""
    from apps.documents.controlled import validate_review
    if work.cancel_requested or work.status in ['cancelled','followup_needed']:return 'This work is stopped.'
    data=data or source(work,actor,False)[0]
    if not data['publish']:return 'Internal minutes are not sent to the client.'
    try:
        b=b or current_document(work,actor);validate_review(work.case,b.version)
    except (ValidationError,PermissionDenied):return 'The minutes must be reviewed before they are sent.'
    if sent_record(work,b):return 'The send of these minutes is already recorded.'
    try:require(actor,work.case,'document.publish')
    except PermissionDenied:return 'Only the project’s PM records that the minutes were sent.'
    return None

@transaction.atomic
def record_sent(actor,work_id,expected,case_expected,sent_to,how,where,sent_on,operation_key):
    from apps.pmo import sow_sent
    from apps.core.services import bump
    from .factory_progress import wake_waiting
    w=human_work(actor,work_id,expected,case_expected)
    reason=why_not_record(actor,w)
    if reason:raise ValidationError(reason)
    sent_to=sow_sent.clean(sent_to,'Who it was sent to',160);where=sow_sent.clean(where,'Where it was sent',300,required=False)
    if how not in dict(MinutesSentRecord.HOW):raise ValidationError('Choose how the minutes were sent.')
    if sent_on>timezone.localdate():raise ValidationError('The date sent cannot be in the future.')
    b=current_document(w,actor)
    row=MinutesSentRecord.objects.create(case=w.case,version=b.version,source_head=w.source_head,sent_to=sent_to,how=how,where=where,sent_on=sent_on,operation_key=operation_key,actor=actor)
    event(actor,w.case,'factory.minutes_sent_recorded',work=w.pk,record=row.pk,version=b.version_id,how=how)
    bump(w.case)
    if by_record(w.case):w.status='ready';w.finding=''  # where the factory only filed the minutes, the PM's record is added to a finished line (10 Dec 2026)
    w.revision+=1;w.save();wake_waiting(w.pk);return row

@transaction.atomic
def record_client_answer(actor,work_id,expected,case_expected,text_value,answered_on):
    from apps.core.services import bump
    w=human_work(actor,work_id,expected,case_expected);require(actor,w.case,'document.publish')
    b=current_document(w,actor)
    if not (sent_record(w) or PublicationJob.objects.filter(publication__factory_work=w,publication__version=b.version,status='confirmed').exists()):
        raise ValidationError('Record that the minutes were sent first.')
    if not isinstance(text_value,str) or not text_value.strip() or len(text_value)>2000:raise ValidationError('Write the client’s answer (up to 2000 characters).')
    if answered_on>timezone.localdate():raise ValidationError('The date of the answer cannot be in the future.')
    a=event(actor,w.case,'factory.minutes_client_answer',work=w.pk,version=b.version_id,text=text_value.strip(),answered_on=answered_on.isoformat())
    bump(w.case);w.revision+=1;w.save(update_fields=['revision','updated_at']);return a

def publisher(work,value):
    from django.contrib.auth import get_user_model
    u=get_user_model().objects.filter(pk=value['executor_id'],is_active=True).first()
    if not u:raise ValidationError('owner_needed: configure the separately authorized minutes publisher')
    for action in ['case.read','meeting.read','factory.execute','document.publish']:require(u,work.case,action)
    return u

def current_document(work,actor=None):
    from apps.documents.controlled import current_version
    data,_,_=source(work,actor);m=confirmed_meeting(work,actor);b=document(work)
    if not b or b.meeting_id!=m.pk or b.version.template_id!=data['template_id'] or b.version.audience!=data['audience']:raise ValidationError('Prepare exact selected native minutes')
    current_version(work.case,b.version_id)
    if b.version.document.current_id!=b.version_id:raise ValidationError('Minutes document was replaced; use a current native version')
    if b.manifest!=reporting.meeting_manifest(m):raise ValidationError('Meeting or action state changed; rebuild current minutes')
    return b

def exact_outward_draft(work, actor, version_id):
    """Resolve the current draft whose client audience requires publication intent."""
    if type(version_id) is not int or version_id < 1 or work.status == 'verified':
        raise ValidationError('Select the exact current client minutes draft.')
    draft = current_document(work, actor)
    if draft.version.audience != 'client' or draft.version_id != version_id:
        raise ValidationError('Select the exact current client minutes draft.')
    return draft


@transaction.atomic
def request_outward_review(actor, work_id, expected, case_expected, version_id):
    from apps.documents.controlled import request_review
    from .factory_progress import wake_waiting

    # 10 Dec 2026: the exact draft is named by version_id and checked below; the factory's own bookkeeping after Tola drafts moves the
    # work and project versions, so a page that read just before it must not be refused for that alone
    work = human_work(actor, work_id, expected, case_expected, exact=False)
    draft = exact_outward_draft(work, actor, version_id)
    task = request_review(actor, work.case_id, draft.version_id, None)
    wake_waiting(work.pk)
    return task


@transaction.atomic
def review_outward_draft(actor, work_id, expected, case_expected, version_id, verdict, note):
    from apps.documents.controlled import review_version
    from .factory_progress import wake_waiting

    work = human_work(actor, work_id, expected, case_expected)
    draft = exact_outward_draft(work, actor, version_id)
    review = review_version(actor, work.case_id, draft.version_id, verdict, note, case_expected)
    if verdict == 'return':
        return_to_confirmation(actor, work, review)
    wake_waiting(work.pk)
    return review


def return_to_confirmation(reviewer, work, review):
    """A returned draft goes back to the PM to confirm again (9 Dec 2026, the SOW's D-230 pattern).

    The source is re-captured naming the meeting's current version as predecessor, so the PM confirms the corrections as a new
    version of the same meeting and Tola drafts a new version of the same document; every earlier version and review stays.
    """
    meeting = confirmed_meeting(work, work.actor)
    data = {**source(work, work.actor)[0], 'meeting_version_id': meeting.current_id}
    before = work.source_head_id
    work.source_head = capture(work.actor, work.case, data, 'factory.minutes_source')
    work.status = 'ready'
    work.finding = ''
    work.revision += 1
    work.save()
    event(reviewer, work.case, 'factory.minutes_returned', work=work.pk, previous=before, current=work.source_head_id,
          review=review.pk, note=review.note)


def verify(work,actor=None):
    from .factory import profile
    from apps.documents.controlled import validate_review,publication_requirements
    data,_,_=source(work,actor);b=current_document(work,actor);result={'verified':True,'head':work.source_head_id,'meeting_version':b.meeting.current_id,'document_version':b.version_id,'manifest':b.manifest,'actions_completed':False,'scope_changed':False,'publication':None,'receipt_ids':[]}
    if not data['publish']:return result
    review=validate_review(work.case,b.version)
    if by_record(work.case):
        sent=MinutesSentRecord.objects.filter(version=b.version,source_head=work.source_head,case=work.case).first()
        if not sent:raise ValidationError('Record that the minutes were sent to the client.')
        result.update(publication=None,receipt_ids=[],sent_record=sent.pk);return result
    policies,recipients,retention=publication_requirements(work.case,b.version)
    config,value=profile(work,recovery=True);u=publisher(work,value)
    p=Publication.objects.filter(version=b.version,factory_work=work,factory_source=work.source_head,factory_policy=config,actor=u).first()
    if not p or p.review_id!=review.pk or p.policies!=policies or p.recipient_ids!=recipients or p.retention_days!=retention:raise ValidationError('Await exact reviewed outward minutes publication')
    receipts=list(PublicationReceipt.objects.filter(publication=p).order_by('pk'))
    if not receipts or {r.recipient_id for r in receipts}!=set(recipients) or any(
            r.payload!=b.version.payload or r.payload_sha256!=b.version.payload_sha256 or
            r.operation_key!=f'{p.operation_key}:user:{r.recipient_id}' for r in receipts):
        raise ValidationError('Every exact outward minutes recipient receipt required')
    result.update(publication=p.pk,receipt_ids=[r.pk for r in receipts]);return result

def report(work,actor):
    result={'stage':'confirmation','finding':'','review_request_needed':False}
    try:
        confirmed_meeting(work,actor);result['stage']='draft'
        if not document(work):return result
        result['stage']='rework';draft=current_document(work,actor);result['stage']='publication'
        if draft.version.audience == 'client' and not HumanTask.objects.filter(case=work.case, version=draft.version).exists():
            result['review_request_needed'] = True
            result['finding'] = 'Send the exact client minutes draft for review.'
            return result
        verify(work,actor);result['stage']='complete'
    except (ValidationError,PermissionDenied) as exc:result['finding']=finding(exc)
    return result

def snapshot(work,value,reader=None):
    actor=reader or work.execution_actor;data,note,_=source(work,actor);n=report(work,actor);a=confirmation(work);b=document(work)
    jobs=list(PublicationJob.objects.filter(publication__factory_work=work).order_by('pk'))
    latest={KIND:work.source_head,'meeting_notes':note};missing=[k for k in value['required_evidence_kinds'] if k not in latest]
    stale=[k for k in value['required_evidence_kinds'] if k in latest and latest[k].created_at<timezone.now()-timedelta(seconds=value['max_age_seconds'])]
    state={'case_revision':work.case.revision,'profile':work.policy_id,'sources':[(e.pk,e.sha256) for e in latest.values()],'native':n,'checks':{'confirmation':a.pk if a else None,'manifest':reporting.meeting_manifest(b.meeting) if b else None,'document':b.version_id if b else None},'jobs':[(j.pk,j.status) for j in jobs]}
    state['hash']=digest(state);state['work_revision']=work.revision;return state,latest,missing,stale,[],jobs

def eligible(work,value,state,latest,missing,stale,tasks,jobs):
    j=pending_job(jobs)
    if j:return ['ACT11' if j.status=='pending' else 'ACT12'],'Deliver or reconcile the original exact minutes publication'
    if any(j.status in ['held','leased'] for j in jobs):return [],'Resolve original publication before continuing'
    if missing or stale:return [],'Current configured notes required'
    if not Activity.objects.filter(work=work,key=investigation_key(work,state),status='succeeded').exists():return ['ACT04'],'Extract cited proposals and inspect current commitments'
    stage=state['native']['stage']
    if stage=='confirmation':return [],state['native']['finding']
    if stage=='draft':return ['ACT09'],'Prepare current native minutes without completing actions'
    if stage=='complete':return ['ACT13'],'Verify current repository minutes and selected outward receipts'
    if stage=='publication':
        if state['native']['review_request_needed']:
            return [],state['native']['finding']
        try:
            from apps.documents.controlled import validate_review
            validate_review(work.case,document(work).version)
            if by_record(work.case):return [],'Record that the minutes were sent to the client.'
            publisher(work,value)
        except (ValidationError,PermissionDenied) as exc:return [],finding(exc)
        return ['ACT11'],'Reserve separately authorized reviewed outward minutes'
    return [],state['native']['finding']

def act(work,choice,value,latest,missing,tasks,jobs):
    from .factory import access
    c=lock_case(work.execution_actor,work.case_id,'factory.execute');access(work.execution_actor,c,'factory.execute',DEFINITION)
    from apps.identity.models import Grant
    list(Grant.objects.select_for_update().filter(case=c).order_by('pk'))
    if c.revision!=work.case.revision:raise ValidationError('STALE_VERSION: minutes context changed')
    data,note,_=source(work,work.execution_actor);kind=choice['activity']
    if kind=='ACT04':
        r=extraction(work)
        if not r and not confirmation(work):
            if value['extraction_provider'] is None:return {'head':work.source_head_id,'extraction':None,'finding':'Tola is not set up to read notes for this project yet. Type the summary, decisions and actions from the notes.','human_confirmation_required':True}
            if value['extraction_provider']==TOLA_READING:
                from apps.agents import meeting_writer
                try:r=meeting_writer.suggest(work.execution_actor,c.pk,note.pk,c.revision)
                except ValidationError as exc:return {'head':work.source_head_id,'extraction':None,'finding':finding(exc),'human_confirmation_required':True}
            else:
                if value['extraction_provider']!='synthetic_meeting_v1' or not c.synthetic:raise ValidationError('Operational meeting interpretation requires an approved provider; human capture remains available')
                from apps.agents.meetings import suggest_commitments
                r=suggest_commitments(work.execution_actor,c.pk,note.pk,c.revision)
        return {'head':work.source_head_id,'extraction':r.pk if r else None,'human_confirmation_required':True,'scope_changed':False,'commitments_assigned':False}
    if kind=='ACT09':
        m=confirmed_meeting(work,work.execution_actor);b=reporting.draft_minutes(work.execution_actor,c.pk,m.pk,data['template_id'],data['audience'],c.revision)
        return {'head':work.source_head_id,'document_version':b.version_id,'meeting_version':m.current_id}
    if kind in ['ACT11','ACT12']:
        j=pending_job(jobs)
        if j:return {'head':work.source_head_id,'publication_job':j.pk,'publication_lookup_only':kind=='ACT12'}
        if kind=='ACT12':raise ValidationError('No original uncertain publication')
        from apps.documents.controlled import reserve_publication
        b=current_document(work,work.execution_actor);p=reserve_publication(publisher(work,value),c.pk,b.version_id,c.revision,factory_work_id=work.pk)
        return {'head':work.source_head_id,'publication':p.pk}
    if kind=='ACT13':
        result=verify(work,work.execution_actor);work.status='verified';return result
    raise ValidationError('Human attribution, commitment and owner changes are not agent tools')

def publication_scope(actor,case,version,work_id):
    from .factory import access,profile
    w=Work.objects.select_related('case','source_head','actor').get(pk=work_id,case=case,definition=DEFINITION);access(actor,case,'factory.execute',DEFINITION)
    c,v=profile(w);data,_,_=source(w,actor);b=current_document(w,actor)
    if not data['publish'] or w.policy_id!=c.pk or publisher(w,v).pk!=actor.pk or b.version_id!=version.pk or w.cancel_requested or w.status in ['verified','cancelled','followup_needed']:raise ValidationError('Exact active outward minutes instruction, publisher and version required')
    return {'factory_work_id':w.pk,'factory_policy_id':c.pk,'factory_source_id':w.source_head_id}

@transaction.atomic
def correct(actor,work_id,expected,case_expected,data,reason):
    w=human_work(actor,work_id,expected,case_expected);require(actor,w.case,'factory.manage');selection(actor,w.case,data);meeting_intent(w.case,w.request['reference'],data)
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValidationError('Explain the source-owned correction')
    old=source(w,actor,False)[0]
    if old==data:
        try:current_document(w,actor)
        except (ValidationError,PermissionDenied):pass
        else:
            b=document(w);r=b.version.reviews.order_by('-pk').first()
            stopped=PublicationJob.objects.filter(publication__version=b.version,status='cancelled').exists()
            if not stopped and (not r or r.verdict=='approve'):raise ValidationError('Current minutes await review or are complete; no identical replacement')
    before=w.source_head_id;w.source_head=capture(actor,w.case,data,'factory.minutes_source');w.status='ready';w.finding='';w.revision+=1;w.save()
    event(actor,w.case,'factory.minutes_corrected',work=w.pk,previous=before,current=w.source_head_id,reason=reason);return w

def notes_too_old(work,note):
    """True when the meeting notes are older than the line's limit (a PSL setting, 31 days by default), so Tola cannot draft from them."""
    from .factory import profile
    try:_,v=profile(work,recovery=True)
    except (ValidationError,PermissionDenied):return False
    return note.created_at<timezone.now()-timedelta(seconds=v['max_age_seconds'])

@transaction.atomic
def renew_notes(actor,work_id,expected,case_expected,file):
    """13 Dec 2026 (finding 67): the PM adds the meeting notes again when the ones on file are too old to draft from.

    The new file is stored as new notes (the same file again included, so its age starts now) and becomes the work's source. When the
    minutes were already confirmed the meeting stands as the earlier version and the PM confirms the decisions and actions again,
    as after a returned draft; nothing already recorded is changed."""
    from pathlib import PurePath
    from xml.etree.ElementTree import ParseError
    from zipfile import BadZipFile
    from pypdf.errors import PdfReadError
    from adapters import case_uploads,upload_text
    from apps.agents.upload_views import upload_file
    from .factory_progress import wake_waiting
    w=human_work(actor,work_id,expected,case_expected);require(actor,w.case,'factory.manage');require(actor,w.case,'evidence.add')
    if w.status=='verified':raise ValidationError('These minutes are complete; there is nothing to replace.')
    data,old,_=source(w,actor,False)
    if not notes_too_old(w,old):raise ValidationError('These notes are still current; there is nothing to replace.')
    if file is None or not 0<file.size<=case_uploads.LIMIT or PurePath(file.name).suffix.lower() not in ('.txt','.docx','.pdf','.xlsx'):
        raise ValidationError('Choose a readable text, Word, Excel or PDF file up to 5 MiB.')
    file_bytes=file.read(case_uploads.LIMIT+1);file.seek(0)
    if len(file_bytes)!=file.size:raise ValidationError('The file changed while it was read. Choose it again.')
    try:text=upload_text.extract(file.name,file_bytes)
    except (BadZipFile,ParseError,PdfReadError,ValueError,IndexError) as exc:raise ValidationError('The file could not be read as meeting notes. Choose another copy.') from exc
    try:upload=upload_file(actor,w.case,file)
    except OSError as exc:raise ValidationError('Private storage is unavailable. Try again later.') from exc
    if upload.sha256!=hashlib.sha256(file_bytes).hexdigest():raise ValidationError('The file changed during upload. Choose it again.')
    note=add_evidence(actor,w.case.pk,'meeting_notes',text,UPLOADED_NOTES+str(upload.pk))
    event(actor,w.case,UPLOADED_NOTES_AUDIT,evidence=note.pk,notes_sha256=note.sha256,upload=upload.pk,file_sha256=upload.sha256)
    meeting=Meeting.objects.filter(case=w.case,reference=w.request['reference']).first()
    new={**data,'evidence_id':note.pk,'meeting_version_id':meeting.current_id if meeting else None}
    selection(actor,w.case,new);meeting_intent(w.case,w.request['reference'],new)
    before=w.source_head_id;w.source_head=capture(actor,w.case,new,'factory.minutes_source');w.status='ready';w.finding='';w.revision+=1;w.save()
    event(actor,w.case,'factory.minutes_corrected',work=w.pk,previous=before,current=w.source_head_id,reason='The meeting notes were added again because the earlier copy was too old to draft from.')
    wake_waiting(w.pk);return w

@transaction.atomic
def restart(actor,work_id,expected,case_expected,reason):
    from .factory import access
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.manage',DEFINITION);w.case=lock_case(actor,w.case_id,'factory.manage',case_expected);settled(w)
    if type(expected) is not int or w.revision!=expected or w.status!='cancelled' or not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValidationError('Refresh settled cancelled work and explain fresh instruction')
    source(w,actor,False);w.status='ready';w.cancel_requested=False;w.finding='';w.revision+=1;w.save();event(actor,w.case,'factory.minutes_restarted',work=w.pk,reason=reason);return w

@read_observation
def projection(actor,work):
    from .factory import profile
    source(work,actor,False);n=None;changed=False
    try:
        _,v=profile(work,recovery=True);s,latest,missing,stale,tasks,jobs=snapshot(work,v,reader=actor)
        n=s['native']
        options,message=eligible(work,v,s,latest,missing,stale,tasks,jobs)
        if work.status=='verified':verify(work,actor)
    except (ValidationError,PermissionDenied) as exc:
        if n is None:n=report(work,actor)
        message=finding(exc);changed=work.status=='verified';options=[]
    review_verdicts = []
    reviewers=[];binding=document(work)
    can_request_review = False
    if n['review_request_needed'] and not work.cancel_requested:
        try:
            require(actor, work.case, 'document.request_review')
        except PermissionDenied:
            pass
        else:
            can_request_review = True
    if (n['stage']=='publication' and not n['review_request_needed'] and not work.cancel_requested and binding
            and HumanTask.objects.filter(case=work.case,version=binding.version,status='open').exists()):
        from django.contrib.auth import get_user_model
        from apps.policy.services import decision_authority
        for u in get_user_model().objects.filter(is_active=True,grant__case=work.case,grant__active=True,grant__action='document.review_controlled').distinct():
            available = []
            for verdict in ('approve', 'return'):
                try:
                    decision_authority(u, work.case, 'PMO Lead', verdict)
                except (ValidationError, PermissionDenied):
                    continue
                available.append(verdict)
                if actor.pk != u.pk:
                    break
            if available:
                reviewers.append(u.get_full_name() or u.username)
            if actor.pk == u.pk:
                review_verdicts = available
    m=Meeting.objects.filter(case=work.case,reference=work.request['reference']).first()
    return {'can_review':bool(review_verdicts),'can_request_review':can_request_review,'review_verdicts':review_verdicts,'reviewer_names':reviewers,'jobs':list(PublicationJob.objects.filter(publication__factory_work=work).select_related('publication').order_by('pk')),'document':binding,'extraction':extraction(work),'confirmation':confirmation(work),'actions':list(meetings.meeting_actions(m)) if m else [],'native':n,'next_options':options,'next_action':message,'finding':message if not options else '', 'readiness_changed':changed,
            'record_mode':bool(binding and binding.version.audience=='client' and by_record(work.case)),
            'can_record_sent':bool(binding and binding.version.audience=='client' and n['stage']=='publication' and by_record(work.case) and why_not_record(actor,work,None,binding) is None)}


def delivery_readback(work, actor):
    from apps.documents.delivery_readback import recipient_rows

    try:
        require(actor, work.case, 'document.read')
        binding = current_document(work, actor)
    except (PermissionDenied, ValidationError):
        return []
    job = PublicationJob.objects.filter(publication__factory_work=work, publication__factory_source=work.source_head,
                                        publication__version=binding.version).select_related('publication').first()
    if not job:
        return []
    receipts = PublicationReceipt.objects.filter(publication=job.publication).order_by('pk')
    return recipient_rows(job, binding.version, receipts)


def confirmed_waiting_job(work, jobs):
    if work.status != 'waiting_effect' or work.cancel_requested or any(
            job.status in ('pending', 'leased', 'unknown', 'held') for job in jobs):
        return None
    from apps.agents.factory_coordinator import pending

    if pending(work) is not None:
        return None
    version_id = observed(work, 'document_version')
    return next((job for job in jobs if job.status == 'confirmed'
                 and job.publication.version_id == version_id
                 and job.publication.factory_source_id == work.source_head_id
                 and job.publication.factory_policy_id == work.policy_id), None)


def acknowledge_original_receipt(work, actor, job):
    if job.status != 'confirmed' or PublicationJob.objects.filter(publication__factory_work=work,
            status__in=('pending', 'leased', 'unknown', 'held')).exists():
        raise ValidationError('Resolve the original minutes delivery before continuing.')
    proof = verify(work, actor)
    if not proof['receipt_ids'] or proof['publication'] != job.publication_id:
        raise ValidationError('Check the original exact minutes receipts before continuing.')
    work.status = 'ready'
    work.finding = ''
    work.observation_hash = ''
    work.revision += 1
    work.save(update_fields=['status', 'finding', 'observation_hash', 'revision', 'updated_at'])
    event(actor, work.case, 'factory.minutes_receipt_checked', work=work.pk, publication_job=job.pk,
          receipts=proof['receipt_ids'])
    return work


def reconcile(actor,work_id,expected,adapter=None):
    from .factory import access,cancellation_status
    from .factory_execution import require_control
    from apps.documents.delivery import run_publication_once
    from apps.identity.models import Grant

    with transaction.atomic():
        w=Work.objects.select_for_update(of=('self',)).select_related('case').get(pk=work_id,definition=DEFINITION)
        access(actor,w.case,'factory.execute',DEFINITION);require_control(actor,w)
        if type(expected) is not int or w.revision!=expected or w.lease_until and w.lease_until>timezone.now():raise ValidationError('Refresh exact original minutes delivery')
        w.case = lock_case(actor, w.case_id, 'factory.execute')
        list(Grant.objects.select_for_update().filter(case=w.case).order_by('pk'))
        require_control(actor, w)
        jobs = list(PublicationJob.objects.select_for_update(of=('self',)).filter(publication__factory_work=w)
                    .select_related('publication').order_by('pk'))
        now = timezone.now()
        job = next((item for item in jobs if item.status == 'unknown' or
                    (item.status == 'leased' and item.lease_until and item.lease_until <= now)), None)
        if not job:
            original = confirmed_waiting_job(w, jobs)
            if original:
                return acknowledge_original_receipt(w, actor, original)
            raise ValidationError('No original uncertain minutes delivery')
        event(actor,w.case,'factory.reconciliation_requested',work=w.pk,publication_job=job.pk)
    # Receipt lookup only: even authoritative absence cannot silently resend.
    run_publication_once(adapter,case_id=w.case_id,job_id=job.pk,lookup_only=True, reconcile_internal=True)
    from .factory import RECONCILIATION_PINS
    original = w
    with transaction.atomic():
        w=Work.objects.select_for_update(of=('self',)).select_related('case').get(pk=work_id)
        if (any(getattr(w, key) != getattr(original, key) for key in RECONCILIATION_PINS)
                or w.lease_until and w.lease_until > timezone.now()):
            return w
        w.case = lock_case(actor, w.case_id, 'factory.execute')
        list(Grant.objects.select_for_update().filter(case=w.case).order_by('pk'))
        require_control(actor, w)
        job = PublicationJob.objects.select_for_update(of=('self',)).get(pk=job.pk)
        if job.status == 'leased':
            return w
        if job.status == 'confirmed' and not w.cancel_requested:
            return acknowledge_original_receipt(w, actor, job)
        w.status=cancellation_status(w) if w.cancel_requested else 'waiting_effect' if job.status=='unknown' else 'blocked'
        w.finding=job.error if job.status in ['held','unknown'] else '';w.observation_hash='';w.revision+=1;w.save()
    return w

@transaction.atomic
def operate(actor,work_id,expected,case_expected,job_id,action,reason):
    from .factory import access,cancellation_status
    from apps.documents.delivery import operate_publication
    w=Work.objects.select_for_update(of=('self',)).select_related('case').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);require(actor,w.case,'document.operate')
    if any(type(pk) is not int or pk<1 for pk in [expected,case_expected,job_id]) or w.revision!=expected:raise ValidationError('Refresh exact minutes and project revisions')
    if w.lease_until and w.lease_until>timezone.now():raise ValidationError('Wait for current worker before operating publication')
    if not PublicationJob.objects.filter(pk=job_id,publication__factory_work=w).exists() or action not in ['cancel','retry']:raise ValidationError('Choose the original native delivery and explicit recovery operation')
    operate_publication(actor,w.case_id,job_id,action,reason,case_expected)
    w.status=cancellation_status(w) if w.cancel_requested else 'ready';w.finding='';w.revision+=1;w.save();return w

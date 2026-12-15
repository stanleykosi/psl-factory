from datetime import timedelta
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.read_observation import observed_fact, read_observation
from apps.core.services import lock_case,bump,event
from apps.identity.services import require
from apps.policy.services import active_component,reference_values,decision_authority
from apps.documents.models import PublicationReceipt
from .delivery import dossier_for,ensure_open,latest,record,verified_source,valid_release
from .models import DeliveryRecord,DeliveryDocumentBinding,MeetingVersion,Milestone
from .services import subject
from .commercial import note_required
from .clocks import aware


FINANCE_CONFIRMATION_MISSING = 'finance_confirmation_missing'


@observed_fact
def go_live_inputs(d,data):
    outcome=valid_release(d)
    kinds={'checklist':'deployment_checklist','incident_reporting':'incident_reporting','rollback':'rollback_plan'}
    if set(data)!=set(kinds):raise ValidationError('Exact deployment checklist, incident reporting and rollback source evidence required')
    result={'outcome_id':outcome.pk,'readiness_id':outcome.parent_id,
        'evidence':{k:subject(d.case,data[k],kind).pk for k,kind in kinds.items()}}
    from .go_live_replies import effect
    replies=effect(d,data)
    if replies is not None:result['client_responses']=replies
    return result

def go_live_requirements(d,data=None,template_id=None):
    """Independent native facts for useful preparation; no signature or acceptance inference."""
    from django.core.exceptions import PermissionDenied
    from django.utils import timezone
    from apps.documents.models import Template
    kinds={'checklist':'deployment_checklist','incident_reporting':'incident_reporting','rollback':'rollback_plan'}
    data=data if data is not None else {k:None for k in kinds}
    if not isinstance(data,dict) or set(data)!=set(kinds) or any(v is not None and (type(v) is not int or not 1<=v<=9223372036854775807) for v in [*data.values(),template_id]):
        raise ValidationError('Exact integer go-live source/template references or unprovided values required')
    checks=[]
    def check(key,title,fn,next_action,unknown=False):
        if unknown:checks.append({'key':key,'title':title,'status':'unknown','summary':next_action,'references':[]});return
        try:row=fn();checks.append({'key':key,'title':title,'status':'current','summary':'Current recorded evidence is available','references':[row.pk]})
        except (ValidationError,PermissionDenied) as exc:
            finding=str(exc)
            if key=='client_response' and 'D11.adapter_configuration_refs' in finding:
                finding='Review the client response handling rules before continuing.'
            checks.append({'key':key,'title':title,'status':'held','summary':next_action,'references':[],'finding':finding})
    def context():dossier_for(d.case,d.pk);return d
    check('context','Project scope',context,'Review the current project scope and any recorded closure')
    closed=latest(d,'closure',False)
    if closed and checks[0]['status']=='current':checks[0].update(status='closed',summary='Closure is recorded; preparation cannot reopen this delivery.',references=[d.pk,closed.pk])
    check('release','Actual release',lambda:valid_release(d),'Record the actual Infrastructure release against current readiness')
    def template():
        t=Template.objects.filter(case=d.case,pk=template_id,definition__document_type='project_artifact').first()
        if not t or not {'scope','risks','next_steps'}.issubset(t.definition['audience_fields'].get('client',[])):
            raise ValidationError('Client template must include checklist, incident reporting and rollback sections')
        return t
    check('template','Client report template',template,'Choose the controlled client report template',template_id is None)
    for key,title in [('checklist','Deployment checklist'),('incident_reporting','Incident reporting'),('rollback','Rollback plan')]:
        check(key,title,lambda key=key:subject(d.case,data[key],kinds[key]),'Provide the actual '+title.lower()+' evidence',data[key] is None)
    if d.client_replies.exists():
        from .go_live_replies import effect
        def replies():
            effect(d,data)
            return d
        check('client_response','Client response and revised sources',replies,'Review client changes, declines or recorded corrections')
    return {'as_of':timezone.now().isoformat(),'checks':checks,'ready_to_prepare':all(c['status']=='current' for c in checks),
        'selected':data,'template_id':template_id,'sign_off_inferred':False,'deployment_authorized':False,'financial_release_granted':False}


@observed_fact
def accepted_go_live(d):
    accepted=latest_go_live(d)
    if not isinstance(accepted.data.get('attestation'),dict) or accepted.data['attestation'].get('protocol')!='go-live-attestation/v1':
        raise ValidationError('Historical go-live is legacy_unbound; preserve history and bind actual missing signature facts explicitly')
    require(accepted.actor,d.case,'delivery.manage')
    authority=decision_authority(accepted.actor,d.case,'PM','reaffirm_go_live' if accepted.kind=='go_live_reaffirmation' else 'approve')
    if accepted.data.get('authority')!=authority:raise ValidationError('Go-live evidence reaffirmation authority changed; obtain a current exact human attestation')
    from apps.documents.controlled import current_version
    sent_record_id = accepted.data.get('sent_record_id')
    if sent_record_id is not None:
        from .delivery_models import GoLiveSentRecord
        sr = GoLiveSentRecord.objects.select_related('version').get(pk=sent_record_id, dossier=d)
        current_version(d.case, sr.version_id)
        binding = DeliveryDocumentBinding.objects.get(version=sr.version)
    else:
        receipt = PublicationReceipt.objects.get(pk=accepted.data['receipt_id'])
        current_version(d.case, receipt.publication.version_id)
        binding = DeliveryDocumentBinding.objects.get(version=receipt.publication.version)
    if binding.purpose!='go_live' or binding.snapshot!=go_live_inputs(d,binding.data) or accepted.snapshot!=binding.snapshot:
        raise ValidationError('Go-live acceptance source changed; preserve history and reconcile explicitly')
    go_live_evidence(d.case,d,accepted.data.get('receipt_id'),accepted.data['pm_signature_id'],accepted.data['client_signature_id'],
        accepted.data.get('attestation'),accepted.actor_id,previous=accepted.parent if accepted.kind=='go_live_reaffirmation' else None,
        mode=accepted.data.get('mode','fresh_signatures'),current=accepted,sent_record_id=sent_record_id)
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute('SELECT psl_gl_attestation(r) FROM pmo_deliveryrecord r WHERE id=%s',[accepted.pk])
        if cursor.fetchone()!=(True,):raise ValidationError('Current typed go-live subject/signature/authority SQL proof required')
    return accepted

def latest_go_live(d,required=True):
    from .delivery_models import GO_LIVE_KINDS
    current=d.records.filter(kind__in=GO_LIVE_KINDS).order_by('-pk').first()
    if required and not current:raise ValidationError('Missing actual go-live sign-off evidence')
    return current

def go_live_evidence(case,d,receipt_id,pm_signature_id,client_signature_id,attestation,actor_id,previous=None,mode="fresh_signatures",current=None,*,sent_record_id=None):
    if any(type(pk) is not int or pk<1 for pk in [pm_signature_id,client_signature_id]):raise ValidationError('Exact actual receipt and signature references required')
    from apps.documents.controlled import current_version
    from .services import GO_LIVE_PDF
    receipt = None
    sent_record = None
    if sent_record_id is not None:
        if type(sent_record_id) is not int or sent_record_id < 1:
            raise ValidationError('Exact go-live send record reference required')
        from .delivery_models import GoLiveSentRecord
        sent_record = GoLiveSentRecord.objects.select_related('version').filter(
            pk=sent_record_id, dossier=d, version__deliverydocumentbinding__dossier=d,
            version__deliverydocumentbinding__purpose='go_live', version__audience='client'
        ).first()
        if not sent_record:
            raise ValidationError('Select the exact sent client go-live document')
        current_version(case, sent_record.version_id)
        proof_scope = f'{GO_LIVE_PDF}{d.pk}:sent:{sent_record.pk}:'
        binding = DeliveryDocumentBinding.objects.get(version=sent_record.version)
    else:
        if type(receipt_id) is not int or receipt_id < 1:
            raise ValidationError('Exact actual receipt and signature references required')
        receipt=PublicationReceipt.objects.filter(pk=receipt_id,publication__version__deliverydocumentbinding__dossier=d,
            publication__version__deliverydocumentbinding__purpose='go_live',publication__version__audience='client').first()
        if not receipt:raise ValidationError('Select the exact delivered client go-live document')
        current_version(case,receipt.publication.version_id)
        proof_scope=f'{GO_LIVE_PDF}{d.pk}:{receipt.pk}:'
        binding=DeliveryDocumentBinding.objects.get(version=receipt.publication.version)
    pm=subject(case,pm_signature_id,'signature',proof_scope=proof_scope+'PM')
    client=subject(case,client_signature_id,'signature',proof_scope=proof_scope+'Client')
    if pm.pk==client.pk:raise ValidationError('PM and Client require distinct exact signature evidence')
    if binding.snapshot!=go_live_inputs(d,binding.data):raise ValidationError('Go-live evidence changed; prepare a current exact report')
    from .go_live_attestations import validate_current_attestation
    validate_current_attestation(d,receipt,pm,client,binding,valid_release(d),attestation,actor_id,previous,mode,current,sent_record=sent_record)
    return (sent_record or receipt),pm,client,binding


@transaction.atomic
def accept_go_live(actor,case_id,dossier_id,receipt_id,pm_signature_id,client_signature_id,note,expected,*,attestation=None,sent_record_id=None):
    case=lock_case(actor,case_id,'delivery.manage',expected);d=dossier_for(case,dossier_id);ensure_open(d);authority=decision_authority(actor,case,'PM');note_required(note)
    if latest_go_live(d,False):raise ValidationError('Go-live is already recorded; reviewed evidence changes need explicitly configured reaffirmation authority')
    delivery_obj,pm,client,binding=go_live_evidence(case,d,receipt_id,pm_signature_id,client_signature_id,attestation,actor.pk,sent_record_id=sent_record_id)
    delivery_key = {'sent_record_id': delivery_obj.pk} if sent_record_id is not None else {'receipt_id': delivery_obj.pk}
    return record(actor,case,d,'go_live',pm,{**delivery_key,'pm_signature_id':pm.pk,'client_signature_id':client.pk,'note':note,'authority':authority,'attestation':attestation},binding.snapshot,valid_release(d))

@transaction.atomic
def reaffirm_go_live(actor,case_id,dossier_id,previous_acceptance_id,receipt_id,pm_signature_id,client_signature_id,note,expected,*,attestation=None,mode="fresh_signatures",sent_record_id=None):
    """Explicitly authorised human evidence successor; never a second go-live event."""
    case=lock_case(actor,case_id,'delivery.manage',expected);d=dossier_for(case,dossier_id);ensure_open(d);note_required(note)
    authority=decision_authority(actor,case,'PM','reaffirm_go_live')
    previous=latest_go_live(d)
    if type(previous_acceptance_id) is not int or previous.pk!=previous_acceptance_id:raise ValidationError('STALE_VERSION: review the exact current go-live evidence head')
    delivery_obj,pm,client,binding=go_live_evidence(case,d,receipt_id,pm_signature_id,client_signature_id,attestation,actor.pk,previous,mode,sent_record_id=sent_record_id)
    delivery_key = {'sent_record_id': delivery_obj.pk} if sent_record_id is not None else {'receipt_id': delivery_obj.pk}
    return record(actor,case,d,'go_live_reaffirmation',pm,{**delivery_key,'pm_signature_id':pm.pk,'client_signature_id':client.pk,
        'previous_acceptance_id':previous.pk,'authority':authority,'note':note,'attestation':attestation,'mode':mode},binding.snapshot,previous)


@observed_fact
def hypercare_inputs(d, *, detailed=False):
    outcome=valid_release(d);accepted=accepted_go_live(d)
    config=active_component('D11.hypercare_criteria_ref',d.case);criteria=reference_values(config)[0]
    due=aware(outcome.data['released_at'])+timedelta(hours=criteria['minimum_hours'])
    sources={};findings=[];unknown=False
    checks = []

    def check(owner, key, status):
        checks.append({'owner': owner, 'key': key, 'status': status})

    for owner in criteria['confirmation_owners']:
        kind='hypercare_'+owner.lower()
        metrics = [metric for metric in criteria['metrics'] if metric['owner'] == owner]
        try:s,v=verified_source(d,kind)
        except ValidationError as exc:
            findings += exc.messages
            unknown = True
            check(owner, 'confirmation', 'unknown')
            check(owner, 'elapsed_hours', 'unknown')
            for metric in metrics:
                check(owner, f"metric:{metric['key']}", 'unknown')
            continue
        p=s.payload;sources[owner]=[s.pk,v.pk]
        check(owner, 'confirmation', 'unknown' if p['confirmed'] is None else 'met' if p['confirmed'] else 'not_met')
        if p['confirmed'] is not True:
            findings.append(owner+' stability confirmation is '+('unknown' if p['confirmed'] is None else 'negative'));unknown|=p['confirmed'] is None
        time_ok = aware(p['observed_at']) >= due
        check(owner, 'elapsed_hours', 'met' if time_ok else 'not_met')
        if not time_ok:
            findings.append(owner+' observation precedes the configured elapsed hypercare period')
        for metric in metrics:
            actual=p['metrics'].get(metric['key'])
            key = f"metric:{metric['key']}"
            if not actual or actual['value'] is None:
                findings.append(owner+'/'+metric['key']+' remains unknown')
                unknown = True
                check(owner, key, 'unknown')
                continue
            if actual['unit'] != metric['unit']:
                findings.append(owner+'/'+metric['key']+' unit differs')
                check(owner, key, 'not_met')
                continue
            x,y=actual['value'],metric['threshold']
            ok={'lte':lambda:x<=y,'gte':lambda:x>=y,'eq':lambda:x==y}[metric['operator']]()
            check(owner, key, 'met' if ok else 'not_met')
            if not ok:findings.append(owner+'/'+metric['key']+' fails the configured criterion')
    result = {'outcome_id':outcome.pk,'acceptance_id':accepted.pk,'policy_id':config.pk,'sources':sources,
              'due_at':due.isoformat(),'findings':findings}
    if 'issue_clearance' in criteria:
        from .hypercare_issues import issue_clearance
        register, _ = issue_clearance(d, criteria['issue_clearance'])
        result['issue_clearance'] = register
        check(None, 'issue_clearance', register['status'])
        if register['status'] == 'unknown':
            findings.append('Current project issue evidence needs review before checking stability.')
            unknown = True
        elif register['status'] == 'not_met':
            findings.append('Current project issues fail the configured stability criterion.')
    result['qualified'] = None if unknown else not findings
    return (result, checks) if detailed else result


def guard_evaluate_hypercare(actor,case,dossier_id):
    require(actor,case,'delivery.manage')
    d=dossier_for(case,dossier_id);ensure_open(d)
    return d,hypercare_inputs(d)


@transaction.atomic
def evaluate_hypercare(actor,case_id,dossier_id,evidence_id,note,expected):
    case=lock_case(actor,case_id,'delivery.manage',expected);note_required(note)
    d,snapshot=guard_evaluate_hypercare(actor,case,dossier_id)
    return record(actor,case,d,'hypercare',subject(case,evidence_id),{'note':note},snapshot,valid_release(d))


@observed_fact
def archive_inputs(d,inventory):
    outcome=valid_release(d);accepted=accepted_go_live(d)
    config=active_component('D11.template_storage_retention_rules',d.case);rules=reference_values(config)[0]
    if 'closure_inventory' not in rules:raise ValidationError('Archive rules need setup: add required archive document types in Setup before creating the archive index.')
    required=rules['closure_inventory']['required_kinds']
    if not isinstance(inventory,dict) or set(inventory)!=set(required):raise ValidationError('Supply each exact configured closure inventory kind, without unknown additions')
    refs={}
    for kind,pk in inventory.items():
        e=subject(d.case,pk,kind);refs[kind]={'id':e.pk,'version':e.version,'sha256':e.sha256}
    s,v=verified_source(d,'technical_finalization')
    if s.evidence_id!=refs['technical_document']['id']:raise ValidationError('Engineering finalization must bind the exact archived technical document')
    return {'outcome_id':outcome.pk,'acceptance_id':accepted.pk,'policy_id':config.pk,'sources':[s.pk,v.pk],
        'inventory':refs,'repository':'internal-versioned','retention_days':rules['retention_days'],'physical_purge_performed':False}


@transaction.atomic
def archive_artifacts(actor,case_id,dossier_id,inventory,evidence_id,note,expected):
    case=lock_case(actor,case_id,'delivery.manage',expected);d=dossier_for(case,dossier_id);ensure_open(d);note_required(note)
    return record(actor,case,d,'archive',subject(case,evidence_id),{'inventory':inventory,'note':note},archive_inputs(d,inventory),valid_release(d))


@observed_fact
def archive_index(d):
    r=latest(d,'archive');require(r.actor,d.case,'delivery.manage')
    if r.snapshot!=archive_inputs(d,r.data['inventory']):raise ValidationError('Archive source/policy changed; append a fresh inventory')
    return r


def current_archive(d):
    r = archive_index(d)
    from .models import ArchiveCopyPlan
    plan = ArchiveCopyPlan.objects.filter(archive__dossier=d).select_related('work__case', 'actor').order_by('-pk').first()
    if plan:
        from .archive_transfer import projection
        if plan.archive_id != r.pk or not projection(plan.actor, plan.work)['verified']:
            raise ValidationError('Confirm every reserved archive file before Support handover or closure.')
    return r


@observed_fact
def handover_inputs(d,data):
    from . import support_handover as support
    if d.contract_handover or support.selected(d):
        raise ValidationError('PMO records this handover from the project Delivery page using the signed contract.')
    archive=current_archive(d)
    if set(data)!={'support_document','escalation_document'}:raise ValidationError('Support and escalation source documents required')
    result = {'archive_id':archive.pk,'acceptance_id':accepted_go_live(d).pk,
        'support_document':subject(d.case,data['support_document'],'support_document').pk,
        'escalation_document':subject(d.case,data['escalation_document'],'escalation_document').pk}
    from .models import ArchiveCopyPlan
    plan = ArchiveCopyPlan.objects.filter(archive=archive).order_by('-pk').first()
    if plan:
        result['file_archive'] = {'plan_id': plan.pk, 'sha256': plan.sha256}
    return result


@transaction.atomic
def acknowledge_handover(actor,case_id,dossier_id,receipt_id,status,evidence_id,note,expected):
    case=lock_case(actor,case_id,'delivery.support_receive',expected);d=dossier_for(case,dossier_id);ensure_open(d);note_required(note)
    if status not in ['received','gaps']:raise ValidationError('Record receipt or specific handover gaps; this is not an approval task')
    receipt=PublicationReceipt.objects.filter(pk=receipt_id,recipient=actor,publication__version__audience='internal',
        publication__version__deliverydocumentbinding__dossier=d,publication__version__deliverydocumentbinding__purpose='handover').first()
    if not receipt:raise ValidationError('Only the actual Support/Operations recipient can acknowledge its exact delivered handover')
    require(actor,case,'document.receive:internal')
    from apps.documents.controlled import current_version
    current_version(case,receipt.publication.version_id)
    binding=DeliveryDocumentBinding.objects.get(version=receipt.publication.version)
    if binding.snapshot!=handover_inputs(d,binding.data):raise ValidationError('Handover source changed; publish a fresh version')
    return record(actor,case,d,'handover',subject(case,evidence_id),{'receipt_id':receipt.pk,'recipient_id':actor.pk,'status':status,'note':note},binding.snapshot)


@observed_fact
def finance_inputs(d):
    from apps.finance.models import Handoff
    result=[]
    milestones=list(Milestone.objects.filter(case=d.case).order_by('pk')[:201])
    if len(milestones)>200:raise ValidationError('Milestone inventory exceeds bounded closure budget')
    for m in milestones:
        receipt=Handoff.objects.filter(case=d.case,milestone=m).first()
        expected={'milestone_id':m.pk,'name':m.name,'evidence_id':m.evidence_id,'evidence_sha256':m.evidence.sha256}
        if not receipt or receipt.payload!=expected:raise ValidationError('Finance notification receipt missing or inconsistent for milestone #'+str(m.pk))
        result.append([m.pk,receipt.pk,receipt.operation_key])
    return {'milestones':result}


@transaction.atomic
def confirm_finance(actor,case_id,dossier_id,milestone_ids,inventory_complete,evidence_id,note,expected):
    case=lock_case(actor,case_id,'delivery.finance_confirm',expected);d=dossier_for(case,dossier_id);ensure_open(d);note_required(note)
    snapshot=finance_inputs(d)
    if inventory_complete is not True or not isinstance(milestone_ids,list) or any(type(i) is not int for i in milestone_ids) or sorted(milestone_ids)!=[x[0] for x in snapshot['milestones']]:
        raise ValidationError('Finance must explicitly attest the complete milestone inventory and its exact notification receipts; unknown is not empty')
    return record(actor,case,d,'finance_confirmation',subject(case,evidence_id),{'inventory_complete':True,'note':note},snapshot)


@observed_fact
def qualified_hypercare(d):
    h=latest(d,'hypercare');require(h.actor,d.case,'delivery.manage')
    if h.snapshot!=hypercare_inputs(d) or h.snapshot['qualified'] is not True:raise ValidationError('Current qualified hypercare evidence required; unknown/failed criteria cannot close')
    return h


@observed_fact
def received_handover(d):
    # Every selected Support/Operations recipient must record actual receipt without unresolved gaps.
    bindings=DeliveryDocumentBinding.objects.filter(dossier=d,purpose='handover').order_by('-pk')
    binding=bindings.first()
    if not binding or binding.snapshot!=handover_inputs(d,binding.data):raise ValidationError('Current exact Support/Operations handover required')
    from apps.documents.controlled import current_version
    current_version(d.case,binding.version_id)
    from apps.documents.models import Publication
    publication=Publication.objects.filter(version=binding.version).order_by('-pk').first()
    if not publication:raise ValidationError('Handover has not been reserved/delivered')
    acknowledgements=[]
    for recipient in publication.recipient_ids:
        receipt=PublicationReceipt.objects.filter(publication=publication,recipient_id=recipient).first()
        ack=d.records.filter(kind='handover',data__receipt_id=receipt.pk if receipt else -1).order_by('-pk').first()
        if not ack or ack.data['status']!='received' or ack.snapshot!=binding.snapshot:raise ValidationError('Support/Operations receipt or gap resolution missing')
        if 'attestation' in ack.data:
            from .handover_replies import validate_record
            validate_record(ack, receipt)
        else:
            require(ack.actor,d.case,'delivery.support_receive');require(ack.actor,d.case,'document.receive:internal')
        acknowledgements.append(ack.pk)
    if not acknowledgements:raise ValidationError('No Support/Operations destination received the handover')
    return acknowledgements


@observed_fact
def current_retrospective(d,version_id):
    if type(version_id) is not int:raise ValidationError('Select the exact retrospective meeting version')
    meeting=MeetingVersion.objects.filter(pk=version_id,meeting__case=d.case,kind='retrospective').first()
    if not meeting or meeting.meeting.current_id!=meeting.pk or meeting.occurred_at<aware(valid_release(d).data['released_at']):
        raise ValidationError('Current post-release retrospective meeting required')
    from django.utils import timezone
    if meeting.occurred_at>timezone.now():raise ValidationError('Retrospective must have occurred')
    require(meeting.created_by,d.case,'meeting.record')
    return meeting


@observed_fact
def current_finance_confirmation(d):
    finance=latest(d,'finance_confirmation',False)
    if finance is None:
        raise ValidationError('Finance confirmation has not been recorded.', code=FINANCE_CONFIRMATION_MISSING)
    require(finance.actor,d.case,'delivery.finance_confirm')
    if finance.snapshot!=finance_inputs(d):raise ValidationError('Finance notification inventory changed; obtain current coverage confirmation')
    return finance


def closure_selection(data,optional=False):
    if not isinstance(data,dict) or set(data)!={'retrospective_id','report_evidence_id'} or any(
        not (optional and v is None) and (type(v) is not int or not 1<=v<=9223372036854775807) for v in data.values()):
        raise ValidationError('Exact integer retrospective/report references'+(' or unprovided values' if optional else '')+' required')
    return data


def closure_requirements(d,data=None):
    """Independent read-only facts; never an approval, inferred event or empty-inventory attestation."""
    from django.core.exceptions import PermissionDenied
    from django.utils import timezone
    data=data if data is not None else {'retrospective_id':None,'report_evidence_id':None}
    closure_selection(data,optional=True)
    checks=[]
    def check(key,title,fn,next_action,selection=None):
        if selection and data[selection] is None:
            checks.append({'key':key,'title':title,'status':'unknown','summary':next_action,'references':[]});return
        try:
            result=fn();refs=result if isinstance(result,list) else [result.pk]
            checks.append({'key':key,'title':title,'status':'current','summary':'Current recorded evidence is available','references':refs})
        except (ValidationError,PermissionDenied) as exc:
            status = 'unknown' if getattr(exc, 'code', None) == FINANCE_CONFIRMATION_MISSING else 'held'
            checks.append({'key':key,'title':title,'status':status,'summary':next_action,'references':[],
                'finding':'; '.join(exc.messages) if isinstance(exc,ValidationError) else str(exc)})
    closed=latest(d,'closure',False)
    def context():
        dossier_for(d.case,d.pk);return d
    check('context','Current project scope',context,'Review the current project baseline and any recorded closure')
    if closed and checks[0]['status']=='current':
        checks[0].update(status='closed',summary='Project closure is recorded. Preparation cannot reopen this delivery.',references=[d.pk,closed.pk])
    check('go_live','Go-live acceptance',lambda:accepted_go_live(d),'Review current client delivery and actual signatures')
    check('hypercare','Release stability',lambda:qualified_hypercare(d),'Resolve current stability criteria and observations')
    check('archive','Project archive',lambda:current_archive(d),'Complete the current declared archive inventory')
    from . import support_handover as support
    if d.contract_handover or support.selected(d):
        check('handover','Contract and Support handover',lambda:support.completion(d),'Check the contract and the PM’s receipt confirmation')
        if checks[-1]['status'] == 'current':
            checks[-1]['summary'] = ('PM confirmed that Support received the handover.' if support.selected(d).data['required']
                                     else 'The contract specifies direct handover to the client.')
    else:
        check('handover','Support handover',lambda:received_handover(d),'Resolve actual recipient receipt or handover gaps')
    check('retrospective','Retrospective',lambda:current_retrospective(d,data['retrospective_id']),'Select the current record of an actual post-release retrospective','retrospective_id')
    check('finance','Finance notification coverage',lambda:current_finance_confirmation(d),'Ask an authorised Finance person to confirm the exact milestone notification inventory')
    check('report','PM closure report',lambda:subject(d.case,data['report_evidence_id'],'closure_report'),'Select the PM closure report evidence','report_evidence_id')
    return {'as_of':timezone.now().isoformat(),'checks':checks,'ready_to_prepare':all(c['status']=='current' for c in checks),
        'selected':data,'recorded_closure_id':closed.pk if closed else None,
        'closure_approved':False,'debt_waived':False,'deployment_authorized':False}


def _recorded_closure_binding(dossier, closed):
    """Resolve the report consumed by this recorded closure, including pre-factory dossiers."""
    decision_id = closed.data.get('decision_id')
    version_id = closed.data.get('version_id')
    if any(type(pk) is not int or not 1 <= pk < 2**63 for pk in (decision_id, version_id)):
        raise ValidationError('The recorded closure report is unavailable.')
    decision_snapshot = dossier.records.filter(pk=decision_id, kind='closure_decision', evidence_id=closed.evidence_id,
        data__verdict='approve', data__version_id=version_id, created_at__lte=closed.created_at).values_list('snapshot', flat=True).first()
    binding = DeliveryDocumentBinding.objects.filter(
        dossier=dossier, purpose='closure', version_id=version_id, version__document__case_id=dossier.case_id,
        version__audience='internal',
    ).only('data', 'snapshot').first()
    if not isinstance(closed.snapshot, dict) or not binding or closed.snapshot != decision_snapshot or closed.snapshot != binding.snapshot:
        raise ValidationError('The recorded closure report is unavailable.')
    if closure_selection(binding.data) != {key: closed.snapshot.get(key) for key in binding.data}:
        raise ValidationError('The recorded closure report sources are unavailable.')
    return binding


@read_observation
def recorded_closure_requirements(actor, dossier, closed):
    """Read the recorded closure's public source references without preparing new work."""
    from django.core.exceptions import PermissionDenied

    case = dossier.case
    require(actor, case, 'case.read')
    require(actor, case, 'delivery.read')
    if closed.dossier_id != dossier.pk or closed.kind != 'closure':
        raise ValidationError('The closure record is outside this delivery.')
    checks = [{'key': 'context', 'title': 'Project closure', 'status': 'closed',
               'summary': 'The final closure record is retained.', 'references': [closed.pk]}]

    def add(key, title, refs=()):
        checks.append({'key': key, 'title': title, 'status': 'recorded' if refs else 'unavailable',
                       'summary': ('Evidence used for the recorded closure.' if refs else
                                   'The original evidence reference is unavailable with current access.'),
                       'references': list(refs)})

    stations = (
        ('go_live', 'Go-live acceptance', 'acceptance_id', ('go_live', 'go_live_reaffirmation')),
        ('hypercare', 'Release stability', 'hypercare_id', ('hypercare',)),
        ('archive', 'Project archive', 'archive_id', ('archive',)),
        ('handover', 'Contract and Support handover' if dossier.contract_handover or dossier.records.filter(kind='support_terms').exists() else 'Support handover',
         'handover_ids', ('handover', 'support_terms', 'pm_support_receipt')),
        ('finance', 'Finance notification coverage', 'finance_confirmation_id', ('finance_confirmation',)),
    )
    references = {}
    retrospective_refs = report_refs = ()
    try:
        binding = _recorded_closure_binding(dossier, closed)
    except ValidationError:
        pass
    else:
        snapshot = binding.snapshot
        selected = public_evidence(Evidence.objects.filter(case=case))
        retrospective = MeetingVersion.objects.select_related('created_by').filter(
            pk=binding.data['retrospective_id'], meeting__case=case, kind='retrospective', evidence__in=selected,
        ).only('pk', 'created_by', 'created_by__is_active').first()
        if retrospective:
            try:
                require(retrospective.created_by, case, 'meeting.record')
            except PermissionDenied:
                pass
            else:
                retrospective_refs = (retrospective.pk,)
        if selected.filter(pk=binding.data['report_evidence_id'], kind='closure_report').exists():
            report_refs = (binding.data['report_evidence_id'],)
        for key, _, pin, _ in stations:
            value = snapshot.get(pin)
            ids = value if key == 'handover' and isinstance(value, list) else [value]
            if 0 < len(ids) <= 100 and all(type(pk) is int and 1 <= pk < 2**63 for pk in ids):
                references[key] = ids
        recorded = dict(dossier.records.filter(pk__in={pk for ids in references.values() for pk in ids},
                                              created_at__lte=closed.created_at).values_list('pk', 'kind'))
        for key, _, _, kinds in stations:
            if any(recorded.get(pk) not in kinds for pk in references.get(key, ())):
                references.pop(key)
    for key, title, _, _ in stations:
        add(key, title, references.get(key, ()))
    add('retrospective', 'Retrospective', retrospective_refs)
    add('report', 'PM closure report', report_refs)
    return {'as_of': timezone.now().isoformat(), 'recorded_closure_id': closed.pk, 'checks': checks,
            'ready_to_prepare': False}


@observed_fact
def closure_inputs(d,data):
    closure_selection(data)
    accepted=accepted_go_live(d);h=qualified_hypercare(d);archive=current_archive(d)
    from . import support_handover as support
    if d.contract_handover or support.selected(d):
        outcome = support.completion(d)
        acknowledgements = [outcome.pk]
    else:
        acknowledgements = received_handover(d)
    meeting=current_retrospective(d,data['retrospective_id']);finance=current_finance_confirmation(d)
    report=subject(d.case,data['report_evidence_id'],'closure_report')
    return {'acceptance_id':accepted.pk,'hypercare_id':h.pk,'archive_id':archive.pk,'handover_ids':acknowledgements,
        'retrospective_id':meeting.pk,'finance_confirmation_id':finance.pk,'report_evidence_id':report.pk,
        'debt_waived':False,'deployment_authorized':False}


def _closure_authority(actor, case, verdict=None):
    for role in ('PMO Lead', 'Head of PMO'):
        try:
            return role, decision_authority(actor, case, role, verdict)
        except (PermissionDenied, ValidationError):
            continue
    return 'PMO Lead', decision_authority(actor, case, 'PMO Lead', verdict)


@transaction.atomic
def decide_closure(actor,case_id,version_id,verdict,evidence_id,note,expected):
    from apps.identity.factory_access import role_managed
    case=lock_case(actor,case_id,'delivery.closure_decide',expected);note_required(note)
    binding=DeliveryDocumentBinding.objects.select_related('version').filter(version_id=version_id,dossier__case=case,purpose='closure').first()
    if not binding:raise ValidationError('Select this case exact prepared closure report')
    d=dossier_for(case,binding.dossier_id);ensure_open(d)
    if verdict not in ['approve','return','reject']:raise ValidationError('Choose explicit closure verdict')
    if verdict == 'approve' and role_managed(actor) and actor.pk == binding.version.created_by_id:
        raise PermissionDenied('You prepared this closure report, so PMO Lead approval needs someone else.')
    role, authority=_closure_authority(actor,case,verdict)
    from apps.documents.controlled import current_version, validate_review
    validate_review(case, current_version(case, version_id))
    prior = latest(d, 'closure_decision', False)
    if (verdict == 'approve' and prior and prior.data['version_id'] == version_id
            and prior.data['verdict'] in ('return', 'reject')):
        raise ValidationError('Record corrected source and review the new closure report before approval.')
    return record(actor,case,d,'closure_decision',subject(case,evidence_id),{'verdict':verdict,'role':role,'authority':authority,'note':note,'version_id':version_id},binding.snapshot)


def current_closure_approval(d,version_id=None):
    from apps.identity.role_factory_decisions import recorded_access

    decision=latest(d,'closure_decision');recorded_access(d.case,decision.actor,'closure',decision.pk,'delivery.closure_decide')
    binding=DeliveryDocumentBinding.objects.filter(version_id=decision.data['version_id'],dossier=d,purpose='closure').first()
    if not binding or version_id is not None and binding.version_id!=version_id:
        raise ValidationError('Exact current closure report and prescribed decision required')
    role = decision.data.get('role')
    valid_authority = False
    for candidate in ([role] if role else ('PMO Lead', 'Head of PMO')):
        try:
            if decision.data['authority'] == decision_authority(decision.actor, d.case, candidate):
                valid_authority = True
                break
        except (PermissionDenied, ValidationError):
            continue
    if decision.data['verdict']!='approve' or not valid_authority or decision.snapshot!=closure_inputs(d,binding.data):
        raise ValidationError('Current PMO Lead approval of exact closure sources required')
    from apps.documents.controlled import current_version, validate_review
    validate_review(d.case, current_version(d.case, binding.version_id))
    return decision,binding


@transaction.atomic
def finalize_closure(actor,case_id,dossier_id,expected):
    case=lock_case(actor,case_id,'delivery.manage',expected);d=dossier_for(case,dossier_id);ensure_open(d);decision_authority(actor,case,'PM')
    decision,binding=current_closure_approval(d)
    return record(actor,case,d,'closure',decision.evidence,{'decision_id':decision.pk,'version_id':binding.version_id,'archive_state':'immutable_index_recorded'},decision.snapshot)

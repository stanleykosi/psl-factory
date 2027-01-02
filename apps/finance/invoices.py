from copy import deepcopy
from datetime import date
from decimal import Decimal
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.db.models import Q
from apps.core.models import Audit
from apps.core.read_observation import observed_value
from apps.core.services import lock_case,event,bump
from apps.identity.services import require,subject_scope
from apps.policy.services import active_component,reference_values,decision_authority,resolve
from apps.pmo.services import subject
from apps.identity.factory_access import finance_lead_membership as invoice_lead
from .analysis import note,review_authority
from .billing import exact,digest,ensure_current
from .models import BillingPreparation,Invoice,InvoiceReview,InvoiceJob,InvoiceIssue


DRAFT_STOP_SCHEMA = 'invoice-draft-stop/v1'


def draft_stop_history(invoice):
    return Audit.objects.filter(
        case_id=invoice.case_id, action='factory.cancel', data__schema=DRAFT_STOP_SCHEMA,
        data__invoice=invoice.pk, data__invoice_sha256=invoice.sha256,
    )


def obligation(prep):
    if prep.usage_id and prep.usage.collective_acceptance_id:
        from .usage_intake import obligation as collective_obligation
        return collective_obligation(prep.usage)
    if prep.kind == "fixed_contract":
        from .fixed_charge import obligation as fixed_obligation
        return fixed_obligation(prep.fixed_charge)
    if prep.kind == "sow_stage":
        from .signed_billing import obligation as stage_obligation
        return stage_obligation(prep.case_id, prep.coverage, prep.snapshot['stage'], prep.snapshot.get('replaces'))
    cov=prep.coverage
    identity={'case':str(prep.case_id),'customer':cov.customer,'contract':cov.contract,'kind':prep.kind}
    identity['usage']=prep.usage_id if prep.kind=='usage' else None
    return digest(identity)

def successor_drafts(invoice):
    return Invoice.objects.filter(case_id=invoice.case_id, obligation_key=invoice.obligation_key, pk__gt=invoice.pk)

def current(invoice):
    require(invoice.actor,invoice.case,'finance.invoice.draft')
    if draft_stop_history(invoice).exists():raise ValidationError('This exact invoice draft was cancelled before issuance')
    ensure_current(invoice.preparation)
    if successor_drafts(invoice).exists():raise ValidationError('A newer invoice draft exists for this obligation')
    if invoice.sha256!=digest(invoice.payload):raise ValidationError('Invoice artifact hash mismatch')

def adapter_config(case):
    configs=[active_component(k,case) for k in ['D08.adapter_contract_ref','D08.duplicate_correction_rules']]
    return {c.component:c.pk for c in configs},reference_values(configs[0])[0],reference_values(configs[1])[0]

@transaction.atomic
def draft(actor,case_id,preparation_id,reference,due_date,expected):
    case=lock_case(actor,case_id,'finance.invoice.draft',expected);require(actor,case,'finance.read')
    prep=exact(case,BillingPreparation,preparation_id)
    from .fixed_charge import preparation_access
    preparation_access(actor,prep);ensure_current(prep)
    from adapters.billing_usage import KEY
    if not KEY.fullmatch(reference):raise ValidationError('Use a bounded explicit invoice reference')
    key=obligation(prep)
    if InvoiceIssue.objects.filter(obligation_key=key).exists():raise ValidationError('Obligation already issued; retain it and use an authorised correction workflow')
    if Invoice.objects.filter(case=case,reference=reference).exclude(obligation_key=key).exists():raise ValidationError('Invoice reference belongs to another obligation')
    previous=Invoice.objects.filter(case=case,reference=reference).order_by('-version').first()
    if due_date is not None and not isinstance(due_date,date):raise ValidationError('Explicit due date must be a date')
    if prep.kind!='usage':
        if prep.result['amount_basis']!='gross_including_tax':raise ValidationError('Stage payable tax basis unresolved; configure explicit gross stage terms before invoicing')
        if due_date!=date.fromisoformat(prep.result['due_date']):raise ValidationError('Stage invoice due date must match exact configured terms')
    amount=Decimal(prep.result['total'])
    if amount<=0:raise ValidationError('Only a positive known payable amount can generate this invoice document')
    cov=prep.coverage
    payload={'document_type':'invoice','reference':reference,'version':previous.version+1 if previous else 1,'customer':cov.customer,'contract':cov.contract,
        'preparation':prep.pk,'preparation_key':prep.operation_key,'source_basis':cov.amount_basis,'amount_basis':'gross_including_tax',
        'currency':prep.result['currency'],'amount':format(amount,'f'),'due_date':due_date.isoformat() if due_date else None,'lines':prep.result['lines'],
        'usage_completeness':prep.result['usage_completeness'],'coverage_completeness':cov.completeness}
    if prep.kind == 'usage':
        component = 'D08.tax_tier_rounding_rules'
        config = active_component(component,case)
        if config.pk != prep.snapshot['policies'][component]['id']:
            raise ValidationError('Pricing changed. Prepare the usage invoice again.')
        method = reference_values(config)[0]
        payload['presentation'] = {key:method[key] for key in ('decimal_places','rounding')}
    if prep.kind == 'fixed_contract':
        payload['contract_period'] = prep.fixed_charge.payload['period']
        payload['coverage_obligation'] = prep.fixed_charge.request.obligation_key
        payload['fixed_charge'] = prep.fixed_charge_id
    record=Invoice.objects.create(case=case,preparation=prep,obligation_key=key,reference=reference,version=payload['version'],due_date=due_date,
        amount=amount,currency=prep.result['currency'],amount_basis='gross_including_tax',payload=payload,sha256=digest(payload),actor=actor)
    event(actor,case,'invoice.drafted',invoice=record.pk,obligation=key);bump(case);return record

@transaction.atomic
def review(actor,case_id,invoice_id,role,verdict,evidence_id,reason,expected,*,delegated=False):
    case=lock_case(actor,case_id,'finance.invoice.review',expected);i=exact(case,Invoice,invoice_id)
    from .fixed_charge import preparation_access
    preparation_access(actor,i.preparation);current(i);note(reason)
    if verdict not in ['approve','return','reject']:raise ValidationError('Choose a configured invoice review decision')
    authority=review_authority(actor,case,'invoice',role,verdict,i.actor_id,delegated=delegated,invoice=i)
    from apps.workflows.factory_routing import for_invoice
    for_invoice(i,actor,delegated=delegated)
    if authority.get('invoice_finance_lead') and verdict == 'approve':
        from .obligations import current as current_identity
        current_identity(i)
    if evidence_id is None:
        if not authority.get('invoice_finance_lead'):
            raise PermissionDenied('Choose the evidence supporting this invoice decision.')
        import json
        from apps.core.services import add_evidence
        evidence_id = add_evidence(actor, case.pk, 'invoice_review', json.dumps({
            'schema': 'finance-lead-invoice-decision/v1', 'invoice': i.pk, 'version': i.version,
            'actor': actor.pk, 'packet_hash': digest(review_packet(i)), 'verdict': verdict, 'reason': reason,
        }, sort_keys=True), f'role-work:finance:invoice:{i.pk}:decision', case.revision).pk
        case.refresh_from_db(fields=['revision'])
    elif case.evidence.filter(pk=evidence_id, source__startswith='role-work:finance:invoice:').exists():
        raise ValidationError('A signed invoice decision cannot be reused as evidence for another decision.')
    record=InvoiceReview.objects.create(invoice=i,role=role,verdict=verdict,authority=authority,publication_packet=review_packet(i),evidence=subject(case,evidence_id,'invoice_review'),note=reason,actor=actor)
    event(actor,case,'invoice.reviewed',invoice=i.pk,review=record.pk,verdict=verdict);bump(case);return record

def reviewed(invoice):
    current(invoice);r=InvoiceReview.objects.filter(invoice=invoice).order_by('-pk').first()
    if not r or r.verdict!='approve':raise ValidationError('Exact current invoice requires configured human Finance approval')
    if not isinstance(r.authority,dict):raise ValidationError('Typed recorded invoice authority required')
    delegated='D05.delegation_rules' in r.authority
    from apps.workflows.factory_routing import for_invoice
    for_invoice(invoice,r.actor,delegated=delegated)
    if r.publication_packet!=review_packet(invoice):raise ValidationError('Publication target, destination, policy or evidence changed; fresh exact-packet review required')
    from .fixed_charge import preparation_access
    from apps.identity.role_factory_decisions import invoice_scope
    with invoice_scope(invoice,r.actor):
        preparation_access(r.actor,invoice.preparation)
        require(r.actor,invoice.case,'finance.invoice.review')
        authority=review_authority(r.actor,invoice.case,'invoice',r.role,r.verdict,invoice.actor_id,delegated=delegated,invoice=invoice)
    strip=lambda v:{k:x for k,x in v.items() if k!='D05.decision_action_matrix'}
    if strip(authority)!=strip(r.authority):raise ValidationError('Invoice review authority changed')
    return r


def review_packet(invoice):
    """One exact packet for native UI, agents and dispatch; old empty packets need fresh review."""
    # A page compares it with the open task and again with the completed reviews: once per read.
    key=('invoice.review-packet',invoice.pk,invoice.version,invoice.sha256,invoice.preparation_id,subject_scope())
    return deepcopy(observed_value(key,lambda:_review_packet(invoice)))


def _review_packet(invoice):
    bindings={k:resolve(k,invoice.case) for k in ['D08.adapter_contract_ref','D08.duplicate_correction_rules']}
    policies={k:r.configuration.pk if r.configuration is not None else None for k,r in bindings.items()}
    adapter=reference_values(bindings['D08.adapter_contract_ref'].configuration)[0] if bindings['D08.adapter_contract_ref'].status=='ACTIVE' else None
    packet={'schema':'invoice-publication-review/v1','invoice':invoice.pk,'version':invoice.version,
        'payload_hash':invoice.sha256,'amount':invoice.payload['amount'],'currency':invoice.currency,
        'recipient_id':adapter['recipient_id'] if adapter else None,'adapter_policies':policies,
        'adapter_readiness':{k:r.status for k,r in bindings.items()},
        'preparation':invoice.preparation_id,'sources':invoice.preparation.snapshot}
    from apps.workflows.models import FactoryWork
    work=FactoryWork.objects.filter(invoice=invoice).select_related('policy','case').first()
    # Attaching an explicitly selected native invoice does not rewrite its reviewed
    # publication packet. Factory send guards still check their own current sources.
    preserve_native = work and work.request.get('mode') == 'existing-preparation/v1' and work.request.get('existing_invoice') == invoice.pk
    if work and work.policy_id and not preserve_native:
        from apps.core.evidence_access import INVOICE_MILESTONE_PROOF, public_evidence
        from apps.core.models import Evidence
        from .signed_billing import required_kinds,stage_sources
        value=reference_values(work.policy)[0];required=required_kinds(work,value['required_evidence_kinds']);latest={}
        for e in stage_sources(work,list(public_evidence(Evidence.objects.filter(case=invoice.case,kind__in=required)).order_by('kind','-version'))):
            latest.setdefault(e.kind,{'id':e.pk,'version':e.version,'sha256':e.sha256})
        if INVOICE_MILESTONE_PROOF in required:
            from apps.workflows.factory_invoice_information import current
            proof=current(work,value)
            if proof is not None:
                latest[INVOICE_MILESTONE_PROOF]={'id':proof.evidence_id,'version':proof.evidence.version,'sha256':proof.evidence.sha256}
        if set(latest)!=set(required):raise ValidationError('Required factory source evidence is missing from publication packet')
        packet['factory_sources']={'work':work.pk,'profile':work.policy_id,'evidence':latest}
        from apps.workflows.factory_routing import binding
        packet['factory_responsibility']=binding(work)
    from .obligations import review_pin
    identity_pin=review_pin(invoice)
    if identity_pin is not None:packet['obligation_identity']=identity_pin
    return packet

def factory_binding(actor,invoice,work_id):
    from apps.workflows import factory
    from apps.workflows.models import FactoryWork
    if type(work_id) is not int or work_id<1:raise ValidationError('Exact factory work identity required')
    work=FactoryWork.objects.select_related('case').filter(pk=work_id,case=invoice.case,invoice=invoice).first()
    if not work:raise ValidationError('Factory execution scope differs from the invoice target')
    factory.access(actor,work.case,'factory.execute');config,value=factory.profile(work)
    if work.cancel_requested or work.status in ['cancelled','followup_needed','verified']:raise ValidationError('Factory execution is stopped; no new invoice dispatch is permitted')
    if value['executor_id']!=actor.pk and not invoice_lead(actor, invoice.case):
        raise PermissionDenied('Current invoice executor or Finance Lead required')
    packet=review_packet(invoice)
    refs=packet.get('factory_sources',{}).get('evidence',{})
    from apps.workflows.factory_invoice_intake import bound, check
    if bound(work):
        check(work, actor)
        if work.request.get('existing_invoice') == invoice.pk:
            from apps.core.evidence_access import public_evidence
            from apps.core.models import Evidence
            refs={}
            for source in public_evidence(Evidence.objects.filter(case=work.case,kind__in=value['required_evidence_kinds'])).order_by('kind','-version'):
                refs.setdefault(source.kind, {'id':source.pk,'sha256':source.sha256})
    from apps.core.models import Evidence
    from django.utils import timezone
    observed=list(Evidence.objects.filter(case=work.case,pk__in=[row['id'] for row in refs.values()]))
    from .signed_billing import aging_kinds,required_kinds
    if set(refs)!=set(required_kinds(work,value['required_evidence_kinds'])) or len(observed)!=len(refs):raise ValidationError('Current factory source evidence is required before a new send')
    now=timezone.now();aging=aging_kinds(work,refs)
    if any(not 0<=(now-record.created_at).total_seconds()<=value['max_age_seconds'] for record in observed if record.kind in aging):
        raise ValidationError('Stale factory source evidence prevents a new send; original receipt lookup remains available')
    return {'schema':'factory-invoice-execution/v1','work':work.pk,'profile':config.pk,'executor':actor.pk}

def legacy_factory_work_id(job):
    """Infer only recorded coordinator intent, never an association or model assertion."""
    from apps.workflows.models import FactoryAttempt
    ids=list(FactoryAttempt.objects.filter(activity__work__case=job.invoice.case,activity__work__business_key=job.invoice.obligation_key,activity__kind__in=['ACT11','ACT12'],phase='observed')
        .filter(Q(result__job=job.pk)|Q(result__dispatch_job=job.pk)).values_list('activity__work_id',flat=True).distinct()[:2])
    if len(ids)>1:raise ValidationError('Conflicting historical factory scope requires operator investigation')
    return ids[0] if ids else None

def intent(actor,invoice,kind,role,correction_id=None,factory_work_id=None):
    from .fixed_charge import preparation_access
    preparation_access(actor,invoice.preparation)
    if kind in ['adjust','adjust_deliver']:
        if factory_work_id is not None:raise ValidationError('This factory definition does not authorise correction dispatch; use the native correction workflow')
        from .corrections import effect_intent
        return effect_intent(actor,invoice,kind,role,correction_id)
    policies,adapter,identity=adapter_config(invoice.case)
    if kind=='issue':
        from .obligations import issue_pin
        obligation_identity=issue_pin(invoice)
        r=reviewed(invoice)
        if role not in adapter['issuer_roles']:raise PermissionDenied('Issuer role is not configured')
        lead = invoice_lead(actor, invoice.case) if role == 'Finance' else None
        if r.authority.get('invoice_finance_lead') and not lead:
            raise PermissionDenied('A Finance Lead must explicitly authorise sending this invoice.')
        auth={'invoice_finance_lead': lead} if lead else decision_authority(actor,invoice.case,role)
        if adapter['require_due_date'] and invoice.due_date is None:raise ValidationError('Invoice due terms are not configured')
        if invoice.preparation.kind=='usage' and invoice.payload['usage_completeness']!='complete' and not adapter['allow_partial_usage']:raise ValidationError('Configured invoice policy does not allow incomplete usage coverage')
        value={'obligation_identity':obligation_identity,'policies':policies,'adapter':adapter,'identity':identity,'review':r.pk,'issuer_role':role,'issuer_authority':auth,'sha256':invoice.sha256}
        from .billing_evidence import release_context
        context=release_context(invoice,kind)
        if context is not None:value['d03_release']=context
        if factory_work_id is not None:value['factory_execution']=factory_binding(actor,invoice,factory_work_id)
        return value
    if kind!='deliver':raise ValidationError('Unknown invoice effect')
    review = reviewed(invoice)
    if not InvoiceIssue.objects.filter(invoice=invoice).exists():raise ValidationError('Proven invoice issuance is required before delivery')
    if review.authority.get('invoice_finance_lead'):
        issuance = InvoiceIssue.objects.select_related('job').get(invoice=invoice).job
        if (issuance.actor_id != actor.pk or issuance.intent.get('review') != review.pk
                or not issuance.intent['issuer_authority'].get('invoice_finance_lead')
                or issuance.intent['issuer_authority']['invoice_finance_lead'] != invoice_lead(actor, invoice.case)):
            raise PermissionDenied('The Finance Lead who authorised this exact invoice must still have sending authority.')
    from django.contrib.auth import get_user_model
    recipient=get_user_model().objects.get(pk=adapter['recipient_id']);require(recipient,invoice.case,'finance.invoice.receive')
    value={'policies':policies,'adapter':adapter,'identity':identity,'recipient':recipient.pk,'sha256':invoice.sha256,'delivery_hash':digest(delivery_payload(invoice))}
    from .billing_evidence import release_context
    context=release_context(invoice,kind)
    if context is not None:value['d03_release']=context
    if factory_work_id is not None:value['factory_execution']=factory_binding(actor,invoice,factory_work_id)
    return value

def guard_reserve(actor,case,invoice_id,kind,role,factory_work_id=None):
    if kind not in ['issue','deliver']:raise ValidationError('Typed ordinary invoice effect required')
    require(actor,case,'finance.invoice.issue' if kind=='issue' else 'finance.invoice.deliver')
    i=exact(case,Invoice,invoice_id)
    # A never-claimed pending draft remains protected by the worker's current-version
    # check. Preserve native draft revisioning; unresolved attempted effects need recovery.
    if kind=='issue' and InvoiceJob.objects.filter(invoice__case=case,invoice__obligation_key=i.obligation_key,
            status__in=['unknown','leased','held']).exclude(invoice=i).exists():
        raise ValidationError('Another invoice for this obligation has unresolved native work; reconcile its original effect before a new issuance')
    job=InvoiceJob.objects.filter(invoice=i,kind=kind).order_by('-generation').first()
    if factory_work_id is None and job:factory_work_id=job.intent.get('factory_execution',{}).get('work') or legacy_factory_work_id(job)
    value=intent(actor,i,kind,role,factory_work_id=factory_work_id)
    if kind=='issue' and InvoiceIssue.objects.filter(obligation_key=i.obligation_key).exists():raise ValidationError('This obligation already has a proven issued invoice')
    if job:
        if job.intent!=value or job.actor_id!=actor.pk:raise ValidationError('Reserved invoice intent differs; use operator reconciliation before a new reservation')
    return i,value,job


@transaction.atomic
def reserve(actor,case_id,invoice_id,kind,role,expected,factory_work_id=None):
    case=lock_case(actor,case_id,'finance.invoice.issue' if kind=='issue' else 'finance.invoice.deliver',expected)
    i,value,job=guard_reserve(actor,case,invoice_id,kind,role,factory_work_id)
    if job:return job
    job=InvoiceJob.objects.create(invoice=i,kind=kind,intent=value,operation_key=f'invoice:{i.pk}:{kind}:g1',actor=actor)
    event(actor,case,'invoice.effect_reserved',job=job.pk,kind=kind);bump(case);return job


def delivery_payload(invoice):
    p=invoice.payload
    fields=['reference','version','customer','contract','currency','amount','amount_basis','due_date']
    if invoice.preparation.kind == 'fixed_contract': fields += ['contract_period']
    return dict({k:p[k] for k in fields},document_type='invoice',projection='finance-invoice-public/v1',
        lines=[{k:v for k,v in line.items() if k in ['transaction_id','stage','quantity','unit','rate','net','tax','total']} for line in p['lines']])


def effect_action(kind):
    actions={'issue':'finance.invoice.issue','deliver':'finance.invoice.deliver','adjust':'finance.invoice.correct','adjust_deliver':'finance.invoice.correction_deliver'}
    if kind not in actions:raise ValidationError('Unregistered invoice effect kind')
    return actions[kind]

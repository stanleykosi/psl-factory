"""Forecast factory connection. Native Finance owns money, reviews and priorities."""
import hashlib
import json
import re
from copy import copy, deepcopy
from datetime import timedelta
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from apps.core.models import Audit
from apps.core.read_observation import observed_value
from apps.core.services import lock_case, add_evidence, event
from apps.identity.factory_access import finance_lead_membership
from apps.identity.services import can, require, subject_scope
from apps.documents.contracts import digest
from apps.documents.models import Publication, PublicationJob, PublicationReceipt
from apps.finance import forecast, forecast_documents, month_forecast
from apps.finance.models import ForecastRun, ForecastBinding, ForecastReview
from .models import FactoryWork as Work, FactoryActivity as Activity, FactoryAttempt as Attempt
from . import factory_forecast_sources as sources
from .factory_delivery import investigation_key
from .factory_handover import pending_job

DEFINITION = 'finance-forecast/v1'
KIND = 'agent_private_forecast_intake'
REDRAFTED = 'Redrafted from corrected monthly books.'


def finding(exc):
    return '; '.join(exc.messages) if isinstance(exc, ValidationError) else str(exc)


def source(work, actor=None, current=True):
    actor = actor or work.actor
    key = ('forecast.source', actor.pk, work.pk, work.source_head_id, current, subject_scope())
    scenario, value = observed_value(key, lambda: _source(work, actor, current))
    return copy(scenario), deepcopy(value)


def _source(work, actor, current):
    e = work.source_head
    if not e or e.case_id != work.case_id or e.kind != KIND or e.sha256 != hashlib.sha256(e.body.encode()).hexdigest():
        raise ValidationError('Exact forecast intake required')
    try:
        value = json.loads(e.body)
    except (TypeError, ValueError):
        raise ValidationError('Typed forecast intake required') from None
    # Read as current and as history in one page: the intake's provenance is the same row both times.
    audit = observed_value(('forecast.intake-audit', work.case_id, e.pk, e.sha256, e.created_by_id), lambda: Audit.objects.filter(
        case=work.case, actor_id=e.created_by_id, action__in=['factory.forecast_intake', 'factory.forecast_source'],
        data={'evidence_id': e.pk, 'sha256': e.sha256}).first())
    scenario, rows = sources.selection(actor, work.case, value, current=current)
    if not audit or scenario.reference != work.request['scenario_reference']:
        raise ValidationError('Exact native scenario intake provenance required')
    if current:
        for action in _intake_actions(work, audit):
            require(e.created_by, work.case, action)
    return scenario, value


def _intake_actions(work, audit):
    # who may have written this intake: the starter; or, for a later source, the person who corrects sources or Finance adding rows on
    # the forecast page (the database guard knows these two audit actions only)
    wrote = 'factory.start' if audit.action == 'factory.forecast_intake' else (
        'factory.manage' if can(audit.actor, work.case, 'factory.manage') else 'finance.forecast.capture')
    return ['case.read', 'finance.read', 'evidence.add', wrote]


def saver_lost_access(work, scenario):
    """Whether the person who last saved this forecast may no longer do so: nothing runs on it, and nobody can save over it, until they may."""
    if not can(scenario.actor, work.case, 'finance.forecast.capture'):
        return True
    e = work.source_head
    audit = Audit.objects.filter(case=work.case, actor_id=e.created_by_id, action__in=['factory.forecast_intake', 'factory.forecast_source'],
                                 data={'evidence_id': e.pk, 'sha256': e.sha256}).first()
    return bool(audit) and not all(can(e.created_by, work.case, action) for action in _intake_actions(work, audit))


def capture(actor, case, value, action):
    e = add_evidence(actor, case.pk, KIND, json.dumps(value, sort_keys=True), 'psl:'+sources.PROTOCOL)
    event(actor, case, action, evidence_id=e.pk, sha256=e.sha256)
    return e


@transaction.atomic
def start(actor, case_id, key, value, reference, expected=None):
    from .factory import access
    case = lock_case(actor, case_id, 'factory.start', expected)
    access(actor, case, 'factory.start', DEFINITION)
    require(actor, case, 'evidence.add')
    scenario, rows = sources.selection(actor, case, value)
    if not isinstance(key, str) or not key.isascii() or not 1 <= len(key) <= 100 or not isinstance(reference, str) or not reference.strip() or len(reference) > 160:
        raise ValidationError('Bounded work identity and description required')
    payload = {'scenario_reference':scenario.reference, 'reference':reference}
    sha = digest(payload)
    business = digest([str(case.pk), DEFINITION, scenario.reference]+(['group'] if value['audience']=='group' else []))
    old = Work.objects.filter(case=case).filter(Q(key=key) | Q(definition=DEFINITION, business_key=business)).first()
    if old:
        if old.actor_id != actor.pk or old.definition != DEFINITION or old.key == key and old.request_hash != sha:
            raise ValidationError('IDEMPOTENCY_CONFLICT: changed forecast intent')
        _, previous = source(old, actor)
        if previous != value:
            raise ValidationError('Correct the exact source selection in the existing forecast work')
        return old
    w = Work.objects.create(case=case, actor=actor, key=key, definition=DEFINITION, request=payload, request_hash=sha, business_key=business, source_head=capture(actor, case, value, 'factory.forecast_intake'))
    event(actor, case, 'factory.started', work=w.pk, definition=DEFINITION)
    return w


def observed(work, field):
    return Attempt.objects.filter(activity__work=work, phase='observed', result__head=work.source_head_id, **{'result__has_key':field}).order_by('-pk').values_list('result__'+field, flat=True).first()


def calculation_pin(work):
    """The calculation the work shows: the one it made, or a newer one of the same forecast that a person approved again."""
    return observed_value(('forecast.pin', work.pk, work.source_head_id), lambda: _calculation_pin(work))


def _calculation_pin(work):
    pk = observed(work, 'forecast_run')
    if not pk:
        return None
    # Only an approval recorded through this work: another work may share the forecast, and its approvals are its own.
    reviews = Audit.objects.filter(case=work.case, action='factory.forecast_human_action', data__work=work.pk,
                                   data__native_action='review').values_list('data__native_record', flat=True)
    again = ForecastReview.objects.filter(pk__in=list(reviews), run__case=work.case, run__scenario__forecastrun__pk=pk,
                                          run_id__gt=pk, verdict='approve')
    return again.order_by('-run_id').values_list('run_id', flat=True).first() or pk


def calculation(work, actor=None):
    # Reading which calculation the work shows. A command or a decision reads the source as current itself, first.
    _, value = source(work, actor, False)
    pk = calculation_pin(work)
    return sources.selected_run(actor or work.execution_actor, work.case, value, pk, current=False) if pk else None


def document(work):
    return copy(observed_value(('forecast.document', work.pk, work.source_head_id),lambda:_document(work)))


def _document(work):
    return ForecastBinding.objects.select_related('version__document', 'version__template').filter(version_id=observed(work, 'document_version'), run__case=work.case).first()


def principal(work, value, name, *, calculation_only=False):
    from django.contrib.auth import get_user_model
    u = get_user_model().objects.filter(pk=value[name], is_active=True).first()
    if not u:
        raise ValidationError('owner_needed: Configure the forecast '+name.replace('_id', ''))
    actions = ['case.read', 'finance.read', 'factory.execute'] + (['finance.forecast.calculate'] + ([] if calculation_only else ['finance.publish', 'document.draft']) if name == 'preparer_id' else ['document.publish'])
    try:
        for action in actions:
            require(u, work.case, action)
    except PermissionDenied:
        raise ValidationError('owner_needed: Forecast principal lacks current native permissions') from None
    return u


def works_out(work, actor):
    """Whose name a new calculation is made in when a forecast is approved again: the work's preparer, as in the factory's own step (ACT08),
    so the reviewer stays a different person. The reviewer's own where the set-up names nobody who may."""
    from .factory import profile
    try:
        return principal(work, profile(work, recovery=True)[1], 'preparer_id', calculation_only=True)
    except ValidationError:
        return actor


def report(work, actor=None, *, read_verified_group=False):
    _, value = source(work, actor)
    verification_finding = None
    if read_verified_group and value['audience'] == 'group' and work.status == 'verified':
        # Final verification includes the native calculation, approval and disclosure checks.
        try:
            result = verify(work, actor)
            return {'stage': 'complete', 'audience': 'group', 'run': result['forecast_run'], 'finding': ''}
        except (ValidationError, PermissionDenied) as exc:
            # Identify the earliest withheld station without rereading final delivery.
            verification_finding = finding(exc)
    r = calculation(work, actor)
    status = {'stage':'calculate','audience':value['audience'], 'run':r.pk if r else None,
              'finding':verification_finding or ''}
    if not r:
        return status
    try:
        status['stage'] = 'rework'
        forecast.current(r)
        status['stage'] = 'review'
        try:
            forecast.approved(r)
        except (ValidationError, PermissionDenied):
            if not forecast.approval_stands(r):
                raise
            if work.status != 'verified' and (why := forecast.approve_again(r)):
                # A set-up item that stops the send anyway stays the reason; approving again would not help yet.
                waits = None if value['audience'] == 'group' else set_up_waits(work, value)
                status.update(stage='publication', finding=waits or why, **({'waits': waits} if waits else {'approve_again': why}))
                return status
        if value['audience']=='group':
            from apps.finance import group_forecast
            status['stage']='group_policy'
            group_forecast.inputs(r)
            binding=document(work)
            if binding:
                status['stage']='group_review'
                group_forecast.approved(binding.version)
        status['stage'] = 'publication'
        if verification_finding is None:
            try:
                verify(work, actor)
            except (ValidationError, PermissionDenied):
                if work.status != 'verified' or value['audience'] == 'group' or not sent_stands(work, actor):
                    raise
            status['stage'] = 'complete'
    except (ValidationError, PermissionDenied) as exc:
        status['finding'] = finding(exc)
    return status


def snapshot(work, value, reader=None):
    from .factory import access
    actor = reader or work.execution_actor
    access(actor, work.case, 'factory.read' if reader is not None else 'factory.execute', DEFINITION)
    scenario, selected = source(work, actor)
    _, rows = sources.selection(actor, work.case, selected)
    latest = {KIND:work.source_head}
    for e in rows:
        if e.kind not in latest or latest[e.kind].version < e.version:
            latest[e.kind] = e
    missing = [k for k in value['required_evidence_kinds'] if k not in latest]
    cutoff = timezone.now()-timedelta(seconds=value['max_age_seconds'])
    stale = [k for k in value['required_evidence_kinds'] if any(e.kind == k and e.created_at < cutoff for e in rows)]
    if stale and monthly_in_force(work, actor, scenario):
        stale = []
    native = report(work, actor, read_verified_group=reader is not None)
    jobs = list(PublicationJob.objects.filter(publication__factory_work=work).order_by('pk'))
    state = {'case_revision':work.case.revision, 'profile':work.policy_id, 'sources':[(e.pk, e.sha256) for e in rows]+[(work.source_head_id,work.source_head.sha256)], 'native':native, 'checks':{'selection':digest(selected)}, 'jobs':[(j.pk,j.status) for j in jobs]}
    state['hash'] = digest(state)
    state['work_revision'] = work.revision
    return state, latest, missing, stale, [], jobs


def monthly_in_force(work, actor, scenario):
    """Chidi's forecast from the 1st does not age out: through its first month, and afterwards once approved, it is judged by its records."""
    if not month_forecast.drafted(scenario):
        return False
    if forecast.current_start(scenario.payload['as_of']):
        return True
    run = calculation(work, actor)
    return bool(run and forecast.approval_stands(run))


SENDER_WAITS = ('The internal version waits: PSL to confirm who sends the cash forecast. The Finance Lead may approve it but may not '
                'publish Finance documents.')


def set_up_waits(work, selected, value=None):
    """What in the set-up stops the internal version being prepared or sent, in plain words, or None."""
    why = forecast_documents.waits(work.case, selected)
    if why:
        return why
    if value is None:
        from .factory import profile
        try:
            value = profile(work, recovery=True)[1]
        except ValidationError:
            return None
    try:
        principal(work, value, 'preparer_id')
        principal(work, value, 'executor_id')
    except ValidationError:
        return SENDER_WAITS
    return None


def approve_again(work, run, selected):
    """Why an approved forecast must be approved again before it is sent, or None. Asked only when nothing in the set-up would stop it
    anyway, so nobody is asked to approve again for something that still could not be sent."""
    why = forecast.approve_again(run)
    if why and selected['audience'] != 'group' and set_up_waits(work, selected):
        return None
    return why


def internal_waits(work, selected, value=None):
    """Why the internal version of an approved month forecast can't be prepared or sent, in plain words, or None."""
    why = set_up_waits(work, selected, value)
    if why or work.status == 'verified':
        return why
    try:
        run = calculation(work)
    except (ValidationError, PermissionDenied):
        return None
    return forecast.approve_again(run) if run else None


def sent_stands(work, actor=None):
    """A sent forecast still reads as approved and sent after a later staff or Setup change. For what people see only: sending, and
    the work's own verification, stay on `verify`."""
    try:
        r, binding = calculation(work, actor), document(work)
        if not r or not binding or binding.run_id != r.pk or not forecast.approval_stands(r):
            return False
        # The approval it was sent on. The same calculation may have been approved again since, through another work that shares it.
        sent_on = ForecastReview.objects.filter(pk=binding.snapshot.get('output_review'), run=r, verdict='approve').first()
        if not sent_on:
            return False
    except (ValidationError, PermissionDenied):
        return False
    try:
        now = forecast.approved(r).pk
    except (ValidationError, PermissionDenied):
        now = None
    if now == sent_on.pk:
        return False  # the approval is not why verification failed
    if now:
        try:
            if dict(forecast_documents.report_inputs(r, binding.version.audience), output_review=sent_on.pk) != binding.snapshot:
                return False
        except (ValidationError, PermissionDenied):
            return False
    p = Publication.objects.filter(version=binding.version, factory_work=work, factory_source=work.source_head).first()
    receipts = list(PublicationReceipt.objects.filter(publication=p)) if p else []
    return bool(receipts) and {x.recipient_id for x in receipts} == set(p.recipient_ids) and all(
        x.payload == binding.version.payload and x.payload_sha256 == binding.version.payload_sha256 for x in receipts)


def outdated(work, binding):
    """The prepared version is of an earlier calculation or approval."""
    run = calculation(work)
    review = forecast.latest_review(run) if run else None
    return bool(run) and (binding.run_id != run.pk or not review or binding.snapshot.get('output_review') != review.pk)


def eligible(work, value, state, latest, missing, stale, tasks, jobs):
    job = pending_job(jobs)
    if job:
        return ['ACT11' if job.status == 'pending' else 'ACT12'], 'Deliver or reconcile the original reviewed cash report'
    if any(j.status in ['held','leased'] for j in jobs):
        return [], 'Resolve the original controlled delivery before changing sources'
    if not Activity.objects.filter(work=work, key=investigation_key(work,state), status='succeeded').exists():
        return ['ACT04'], 'Investigate selected assumptions, openings, coverage and calculation pins'
    if missing or stale:
        return [], 'Required forecast evidence missing or stale: '+', '.join(missing+stale)
    stage = state['native']['stage']
    held = state['native'].get('waits') or state['native'].get('approve_again')
    if held:
        return [], held
    if stage == 'calculate':
        return ['ACT08'], 'Calculate the exact scenario using native Finance rules'
    scenario, selected = source(work, work.execution_actor, False)
    drafted = month_forecast.drafted(scenario)
    if stage == 'rework' and drafted:
        return ['ACT08'], 'Calculate again, because the records changed'
    if stage == 'rework':
        return [], 'Native calculation changed; explicitly correct the same source selection or select a revised scenario before recalculation'
    if stage in ['group_policy','group_review']:
        return [], 'Await exact group owner disclosure or human artifact/recipient review: '+state['native']['finding']
    if stage == 'review':
        return [], 'Await native readiness and exact human forecast review: '+state['native']['finding']
    if stage == 'complete':
        return ['ACT13'], 'Verify reviewed forecast and every aggregate recipient receipt'
    binding = document(work)
    if binding and state['native']['audience'] != 'group' and outdated(work, binding):
        binding = None
    if not binding and drafted and state['native']['audience'] != 'group':
        why = internal_waits(work, selected, value)
        if why:
            return [], why
    if not binding:
        return ['ACT09'], 'Prepare the owner-permitted group rows' if state['native']['audience']=='group' else 'Prepare the reviewed aggregate forecast'
    if state['native']['audience'] != 'group':
        from .finance_forecast_records import released
        if not released(work, calculation(work)):
            return [], 'Await the release approval of this forecast before it is sent'
    return ['ACT11'], 'Reserve current reviewed aggregate report delivery'


def act(work, choice, value, latest, missing, tasks, jobs):
    from .factory import access
    case = lock_case(work.execution_actor, work.case_id, 'factory.execute')
    access(work.execution_actor, case, 'factory.execute', DEFINITION)
    from apps.identity.models import Grant
    list(Grant.objects.select_for_update().filter(case=case).order_by('pk'))
    if case.revision != work.case.revision:
        raise ValidationError('STALE_VERSION: forecast sources changed')
    _, selected = source(work, work.execution_actor)
    kind = choice['activity']
    r = calculation(work)
    if kind == 'ACT04':
        return {'head':work.source_head_id, 'investigation':sources.investigation(work.execution_actor, case, selected, r.pk if r else None)}
    if kind == 'ACT08':
        u = principal(work, value, 'preparer_id', calculation_only=True)
        r = sources.prepare(u, case.pk, selected, case.revision)
        return {'head':work.source_head_id, 'forecast_run':r.pk}
    if kind == 'ACT09':
        if not r:
            raise ValidationError('Calculate this exact selected scenario first')
        u = principal(work, value, 'preparer_id')
        v = forecast_documents.draft(u, case.pk, r.pk, selected['template_id'], selected['audience'], case.revision)
        return {'head':work.source_head_id, 'document_version':v.pk, 'forecast_run':r.pk}
    if kind in ['ACT11','ACT12']:
        job = pending_job(jobs)
        if job:
            return {'head':work.source_head_id, 'publication_job':job.pk}
        if kind == 'ACT12':
            raise ValidationError('No original uncertain delivery')
        from apps.documents.controlled import reserve_publication
        u = principal(work, value, 'executor_id')
        binding = document(work)
        if not binding:
            raise ValidationError('Prepare an exact native forecast document')
        p = reserve_publication(u, case.pk, binding.version_id, case.revision, factory_work_id=work.pk)
        return {'head':work.source_head_id, 'publication':p.pk}
    if kind == 'ACT13':
        result = verify(work, work.execution_actor)
        work.status = 'verified'
        return result
    raise ValidationError('Actual verification, matching, reviews and priorities require human native actions')


def publication_scope(actor, case, version, work_id):
    from .factory import access, profile
    w = Work.objects.select_related('case','actor','source_head').get(pk=work_id,case=case,definition=DEFINITION)
    access(actor,case,'factory.execute',DEFINITION)
    config,value = profile(w)
    if w.policy_id != config.pk or principal(w,value,'executor_id').pk != actor.pk:
        raise PermissionDenied('Exact current publisher and factory policy required')
    principal(w,value,'preparer_id')
    if w.cancel_requested or w.status in ['verified','cancelled','followup_needed']:
        raise ValidationError('Forecast publication is stopped')
    _,selected = source(w,actor)
    binding = document(w)
    r = calculation(w,actor)
    if not binding or not r or binding.run_id != r.pk or binding.version_id != version.pk or version.template_id != selected['template_id'] or version.audience != selected['audience']:
        raise ValidationError('Exact observed selected forecast document required')
    if forecast_documents.report_inputs(r,version.audience) != binding.snapshot:
        raise ValidationError('Forecast report inputs changed')
    from .finance_forecast_records import released
    if version.audience != 'group' and not released(w, r):
        raise ValidationError('Approve release of this exact forecast review before publication.')
    return {'factory_work_id':w.pk,'factory_policy_id':config.pk,'factory_source_id':w.source_head_id}


def verify(work, actor=None):
    # The stations, the page and the changed-since check all verify: once for each reader in one page read.
    key = ('forecast.verify', getattr(actor, 'pk', None), work.pk, work.source_head_id, work.status, subject_scope())
    return deepcopy(observed_value(key, lambda: _verify(work, actor)))


def _verify(work, actor=None):
    from .factory import profile
    from apps.documents.controlled import current_version, validate_review, publication_requirements
    _, selected = source(work,actor)
    binding = document(work)
    r = calculation(work,actor)
    if not binding or not r or binding.run_id != r.pk:
        raise ValidationError('Await exact reviewed aggregate forecast')
    review = forecast.approved(r)
    v = binding.version
    if v.template_id != selected['template_id'] or v.audience != selected['audience']:
        raise ValidationError('Exact selected template and audience required for final verification')
    if forecast_documents.report_inputs(r,v.audience) != binding.snapshot:
        raise ValidationError('Exact current native forecast report inputs required for final verification')
    current_version(work.case,v.pk)
    dr = validate_review(work.case,v)
    policies,recipients,retention = publication_requirements(work.case,v)
    config,value = profile(work,recovery=True)
    user = principal(work,value,'executor_id')
    principal(work,value,'preparer_id')
    p = Publication.objects.filter(version=v,factory_work=work,factory_source=work.source_head,factory_policy=config,actor=user).first()
    if not p or p.policies != policies or p.recipient_ids != recipients or p.retention_days != retention or p.review_id != (dr.pk if dr else None):
        raise ValidationError('Await current exact forecast publication')
    receipts = list(PublicationReceipt.objects.filter(publication=p).order_by('pk'))
    if not receipts or {x.recipient_id for x in receipts} != set(recipients) or any(x.payload != v.payload or x.payload_sha256 != v.payload_sha256 for x in receipts):
        raise ValidationError('Every exact aggregate forecast recipient receipt required')
    if v.audience=='group':
        from apps.finance.group_forecast import verified as group_verified
        group_verified(v)
    return {'verified':True,'head':work.source_head_id,'forecast_run':r.pk,'forecast_review':review.pk,'document_version':v.pk,'publication':p.pk,'receipt_ids':[x.pk for x in receipts],'cash_mutated':False,'execution_authorized':False}


def require_settled_planning(work):
    from apps.agents.factory_coordinator import pending, has_receipt
    planning = pending(work)
    if planning and not has_receipt(planning):
        raise ValidationError('Reconcile original planning response before source correction')


@transaction.atomic
def correct(actor, work_id, expected, case_expected, selected, reason):
    from .factory import access
    w = Work.objects.select_for_update(of=('self',)).select_related('case','actor','source_head').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.manage',DEFINITION)
    w.case = lock_case(actor,w.case_id,'evidence.add',case_expected)
    return _replace_source(actor, w, expected, selected, reason)


def _replace_source(actor, w, expected, selected, reason):
    if type(expected) is not int or w.revision != expected or w.cancel_requested or w.status in ['cancelled','followup_needed']:
        raise ValidationError('STALE_VERSION: refresh exact forecast work')
    if w.lease_until and w.lease_until > timezone.now() or PublicationJob.objects.filter(publication__factory_work=w,status__in=['pending','unknown','leased','held']).exists():
        raise ValidationError('Resolve original effects before source correction')
    require_settled_planning(w)
    old,previous = source(w,actor,False)
    scenario,rows = sources.selection(actor,w.case,selected)
    if (selected['audience']=='group')!=(previous['audience']=='group'):
        raise ValidationError('Start separate explicit work for the group audience; correction preserves audience class')
    if scenario.reference != old.reference:
        raise ValidationError('Correct only this native scenario reference')
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:
        raise ValidationError('Explain the source-owned forecast correction')
    if selected == previous:
        binding = document(w)
        r = calculation(w,actor)
        stale = False
        source(w,actor)  # the same sources again: whoever wrote the intake must still have access to it
        try:
            if r:forecast.current(r)
            if binding:
                from apps.documents.controlled import current_version
                current_version(w.case,binding.version_id)
        except (ValidationError,PermissionDenied):
            stale = True
        if binding and selected['audience']=='group' and binding.version.reviews.order_by('-pk').filter(verdict__in=['return','reject']).exists():
            stale=True
        cancelled = PublicationJob.objects.filter(publication__factory_work=w,publication__version_id=binding.version_id if binding else None,status='cancelled').exists()
        if not stale and not cancelled:
            raise ValidationError('Provide changed sources or resolve a stale/cancelled original output')
    old_head = w.source_head_id
    w.source_head = capture(actor,w.case,selected,'factory.forecast_source')
    w.status='ready';w.finding='';w.revision+=1;w.save()
    event(actor,w.case,'factory.forecast_corrected',work=w.pk,previous=old_head,current=w.source_head_id,reason=reason)
    return w


@transaction.atomic
def redraft_month(actor, work, period):
    """Only a corrected stored reading can replace a monthly draft through this path."""
    from .factory import access
    w = Work.objects.select_for_update(of=('self',)).select_related('case', 'source_head').get(
        pk=work.pk, case_id=work.case_id, definition=DEFINITION)
    access(actor, w.case, 'factory.start', DEFINITION)
    w.case = lock_case(actor, w.case_id, 'finance.forecast.capture', work.case.revision)
    require(actor, w.case, 'evidence.add')
    old, selection = source(w, actor, False)
    if (selection['audience'] != 'internal' or old.reference != month_forecast.reference(period)
            or not month_forecast.opening_changed(old)):
        raise ValidationError('Refresh the monthly forecast before preparing it again.')
    draft = month_forecast.prepare(actor, w.case, period)
    w.case.refresh_from_db()
    selected = month_forecast.selection_of(draft)['value']
    return _replace_source(actor, w, work.revision, selected, REDRAFTED)


@transaction.atomic
def human_action(actor, work_id, expected, case_expected, scenario_id, action, data):
    """Exact-work wrapper; never exposed to factory coordinator tools."""
    from .factory import access
    w = Work.objects.select_for_update(of=('self',)).select_related('case','actor','source_head').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION)
    scenario, selected = source(w,actor)
    if type(expected) is not int or w.revision != expected or scenario_id != scenario.pk or w.cancel_requested or w.lease_until and w.lease_until > timezone.now():
        raise ValidationError('STALE_VERSION: refresh exact selected forecast work')
    r = calculation(w,actor)
    if action in ['review','priority'] and (not r or data['run'].pk != r.pk):
        raise ValidationError('Choose the exact current work calculation pin')
    if action == 'group_review':
        from apps.finance import group_forecast
        binding=document(w)
        if selected['audience']!='group' or not binding or data['version'].pk!=binding.version_id:
            raise ValidationError('Choose this work exact group artifact')
        result=group_forecast.review(actor,w.case_id,binding.version_id,data['role'],data['verdict'],data['reason'],case_expected)
    elif action == 'review':
        if data['verdict'] == 'approve':
            r, case_expected = forecast.for_approval_again(works_out(w, actor), r, case_expected, data.get('gaps_shown'))
        result = forecast.review(actor,w.case_id,r.pk,data['role'],data['verdict'],data['evidence'].pk if data.get('evidence') else None,data['reason'],case_expected)
    elif action == 'priority':
        result = forecast.prioritize(actor,w.case_id,r.pk,data['role'],data['reference'],data['description'],data['owner'].pk,data['due_at'],data['evidence'].pk,data['reason'],case_expected)
    elif action == 'support':
        if data['scenario'].pk!=scenario.pk:raise ValidationError('Select exact forecast work scenario')
        result=forecast.record_support(actor,w.case_id,scenario.pk,data['item_key'],data['previous'].pk if data['previous'] else None,data['evidence'].pk,data['mode'],data['uncertainty'],data['observed_on'],data['role'],data['reason'],case_expected)
    elif action == 'actual':
        result = forecast.capture_actual(actor,w.case_id,data['evidence'].pk,case_expected,data['lot'].pk if data['lot'] else None)
    elif action == 'verify':
        result = forecast.verify_actual(actor,w.case_id,data['actual'].pk,data['role'],data['evidence'].pk,case_expected)
    elif action == 'match':
        if data['scenario'].pk != scenario.pk:
            raise ValidationError('Match only the exact selected native scenario')
        result = forecast.match(actor,w.case_id,scenario.pk,data['item_key'],data['actual'].pk,data['amount'],data['operation_key'],data['evidence'].pk,case_expected)
    elif action == 'unmatch':
        if data['match'].root_id != forecast.root_of(scenario).pk:
            raise ValidationError('Reverse only a match from this exact scenario lineage')
        result = forecast.unmatch(actor,w.case_id,data['match'].pk,data['evidence'].pk,data['reason'],case_expected)
    else:
        raise ValidationError('Choose an explicit native human forecast action')
    event(actor,w.case,'factory.forecast_human_action',work=w.pk,scenario=scenario.pk,native_action=action,native_record=result.pk)
    return result


STOPPED = ('blocked', 'configuration_needed', 'owner_needed', 'preparer_needed', 'waiting_effect')
# A 'waiting' run is held only by these; anything else it says is a person's turn, or left over from an earlier step.
HELD_WHILE_WAITING = ('Required forecast evidence missing or stale', 'Native calculation changed', 'Who does what')
NOT_WORKED_OUT = 'The forecast can’t be worked out'
NOT_APPROVABLE = 'The forecast can’t be approved'
SAVER_LOST = 'the person who last saved it no longer has access to do that. Give them that access again.'
ALLOWANCE_USED = ('Chidi has used all that is allowed for this work. Saving the figures again won’t help. '
                  'Ask the set-up account to check Chidi’s working settings.')
ANSWER_UNKNOWN = 'Chidi’s last answer did not arrive, so it has to be checked before anything else is done. Ask the set-up account to check it.'
SETTINGS_CHANGED = 'Chidi’s working settings have changed since this work started. Ask the set-up account to move this work to the new settings.'
SETTING_OFF = 'a setting Chidi works under is not in force. Ask the set-up account to put it in force in Setup.'
NOBODY_ABLE = 'nobody is named, or allowed, to do the next step. Ask the set-up account to check Who does what.'
TRY_AGAIN = ('Chidi could not finish. Whoever manages this work can start it again with Resume, under More actions. '
             'If it stops again, tell the set-up account.')
# Refusals about the figures or records themselves that are already written for people.
PLAIN_REFUSALS = ('The invoice was not issued at the opening date.',
                  'The balances in the books changed. Prepare the forecast from the corrected reading.')


def not_worked_out(actor, work, scenario, stage, issue, worked_out=False):
    """(why the calculation is stopped and where to put it right, in plain words; whether that is in the figures on this page). None while it
    is being worked out or already is. `worked_out`: it has been, and only its records can no longer be used."""
    if stage not in ('source', 'calculate', 'rework') or work.status in ('verified', 'cancelled', 'followup_needed'):
        return None
    raw = _stop(work, issue)
    if not raw:
        return None
    lead = NOT_APPROVABLE if worked_out and stage == 'source' else NOT_WORKED_OUT
    if 'exceeds configured precision' in raw:
        words = _too_fine(actor, work, scenario)
        if words:
            return words, True
    return _stop_words(work, scenario, raw, lead), False


def _stop(work, issue):
    """The stop as recorded, or '': what this read ran into, or the reason the held work keeps. A missing permission recorded by the work
    names it, so it is used before the bare refusal."""
    held = work.status in STOPPED or (work.status == 'waiting' and any(words in work.finding for words in HELD_WHILE_WAITING))
    stored = work.finding if held else ''
    raw = stored if stored.startswith('Stopped:') else issue or stored
    return raw[2:-2] if raw.startswith("['") and raw.endswith("']") else raw


def _stop_words(work, scenario, raw, lead=NOT_WORKED_OUT):
    """Any other stop, by its cause. Only a cause in the figures sends the person to the figures; an exception's own words are never shown."""
    from apps.core.factory_api.plain_words import SAID
    if 'BUDGET_EXHAUSTED' in raw:
        return f'{lead}: {ALLOWANCE_USED}'
    if work.status == 'waiting_effect':
        return f'{lead}: {ANSWER_UNKNOWN}'
    # Before the recorded permission: that names whoever the work runs as, and it is the saver who lost it.
    if saver_lost_access(work, scenario):
        return f'{lead}: {SAVER_LOST}'
    raw = raw.removeprefix('owner_needed: ')
    # These already say who puts them right.
    if raw.startswith('Stopped:') or 'Who does what' in raw:
        return raw
    if raw.startswith('Required forecast evidence missing or stale'):
        return f'{lead}: some records it needs are missing or too old. Read them again from the monthly Finance page.'
    if 'D10.forecast_inclusion_rule_id' in raw:
        return f'{lead}: the calculation method is not set up. Ask the set-up account to put it in force.'
    if 'policy_changed' in raw or 'settings changed' in raw:
        return f'{lead}: {SETTINGS_CHANGED}'
    if (work.status == 'configuration_needed' or re.search(r'\b[A-Z]+\d*\.[a-z_]+: [A-Z]+', raw)
            or any(w in raw for w in ('configuration_needed', 'policy_unconfigured', 'Factory execution is disabled', 'coordinator principal'))):
        return f'{lead}: {SETTING_OFF}'
    if work.status in ('owner_needed', 'preparer_needed') or 'lacks current native permissions' in raw:
        return f'{lead}: {NOBODY_ABLE}'
    if raw in PLAIN_REFUSALS:
        return f'{lead}. {raw}'
    said = SAID.get(raw)
    return f'{lead}. {said}' if said else f'{lead}: {TRY_AGAIN}'


def returned_words(work, actor):
    """Who returned or rejected the forecast as it is worked out now and why, and what to do; None when the latest review did neither.
    The first word is the card's label. The reason can name accounts and amounts, so only the Finance Lead and the person who
    prepared it read it."""
    run = calculation(work, actor)
    review = run and forecast.latest_review(run)
    said_as = {'return': 'Returned', 'reject': 'Rejected'}.get(review.verdict) if review else None
    if not said_as:
        return None
    reads = actor is not None and (actor.pk == work.actor_id or finance_lead_membership(actor, work.case) is not None)
    said = f': {review.reason.rstrip(".")}' if reads else ''
    return f'{said_as} by {review.actor.get_full_name() or review.actor.get_username()}{said}. Change the inputs or opening cash.'


def approval_held(run):
    """Why nobody can approve this worked-out forecast, as the review station says it; None when approval is not held."""
    from apps.finance import forecast_gaps
    try:
        if run.result['status'] == 'held' and 'D10.forecast_inclusion_rule_id' in ' '.join(run.result['findings']):
            return forecast_gaps.NO_METHOD
        return forecast_gaps.hold(run)
    except (ValidationError, PermissionDenied):
        return None


def _too_fine(actor, work, scenario):
    """The rows and balances with more decimals than the forecast's method can use, named for a reader who may read Finance."""
    from apps.identity.services import can
    from . import finance_forecast_records as records
    rule = records.amount_rule(work.case)
    if rule is None:
        return None
    rows = [i['key'] for i in scenario.payload['items'] if not records.usable(i['amount'], rule)]
    balances = [o['account'] for o in scenario.payload['openings'] if not records.usable(o['amount'], rule)]
    if not rows and not balances:
        return None
    if can(actor, work.case, 'finance.read'):
        labels = month_forecast.item_labels(actor, scenario)
        accounts = month_forecast.account_labels(scenario)
        names = ' for ' + ', '.join([labels.get(k, k) for k in rows] + [accounts.get(a, a) for a in balances])
    else:
        names = ''
    where = ' and '.join(w for w, found in (('Money in and out', rows), ('Opening cash', balances)) if found)
    return f'{NOT_WORKED_OUT}: use {records.decimals_words(rule["decimal_places"])}{names}. Correct it in {where} and save.'


def projection(actor, work, *, include_progress=False):
    from .factory import access, profile
    from .factory_progress import current_plan_step
    access(actor,work.case,'factory.read',DEFINITION)
    scenario,selected = source(work,actor,False)
    status={'stage':'source','finding':''};options=[];next_action='Review selected forecast sources';issue=''
    group = selected['audience'] == 'group'
    current=True
    step = None
    try:
        source(work,actor)
        if not group:
            status=report(work,actor)
        _,value=profile(work)
        state,*args=snapshot(work,value,reader=actor)
        if group:
            status=state['native']
        options,next_action=eligible(work,value,state,*args)
        if include_progress:
            step = current_plan_step(work, state['hash'], options)
    except (ValidationError,PermissionDenied) as exc:
        current=False;issue=finding(exc);next_action=issue
    jobs=list(PublicationJob.objects.filter(publication__factory_work=work).select_related('publication').order_by('pk'))
    changed=False
    if work.status=='verified':
        if group and current:
            # The read snapshot already checked the original publication and recipients.
            changed = status['stage'] != 'complete'
            if changed:
                issue = status['finding']
        else:
            try:verify(work,actor)
            except (ValidationError,PermissionDenied) as exc:
                if group or not sent_stands(work,actor):changed=True;issue=finding(exc)
    can_correct=False
    try:
        require(actor,work.case,'factory.manage');require(actor,work.case,'evidence.add')
        can_correct=not work.cancel_requested and work.status not in ['cancelled','followup_needed'] and not (work.lease_until and work.lease_until>timezone.now()) and not any(j.status in ['pending','unknown','leased','held'] for j in jobs)
    except PermissionDenied:pass
    run_id=calculation_pin(work)
    r=sources.selected_run(actor,work.case,selected,run_id,current=False) if run_id else None
    # A staff change that stops the sources being read as current does not take an approval off the page.
    if not current and r and not group and status['stage']=='source' and forecast.approval_stands(r):
        status={'stage':'publication','finding':'','audience':selected['audience']}
        if why := internal_waits(work, selected):  # the next step says the same reason as the page
            status['waits'] = why
    if why := not_worked_out(actor, work, scenario, status['stage'], '' if current else issue, bool(r)):
        status['not_worked_out'], status['fix_in_figures'] = why
    if r and status['stage'] == 'review':
        # Worked out, and then the work itself was stopped: nobody is offered a decision, so the page says why.
        why = approval_held(r) or (None if current else _stop_words(work, scenario, _stop(work, issue), NOT_APPROVABLE))
        if why:
            status['approval_held'] = why
    for job in jobs:
        job.can_operate=False;job.can_retry=False
        job.receipts=list(PublicationReceipt.objects.filter(publication=job.publication).order_by('pk'))
        try:
            require(actor,work.case,'document.operate')
            job.can_operate=not (work.lease_until and work.lease_until>timezone.now()) and not job.receipts and job.status in ['pending','held']
            job.can_retry=job.can_operate and not work.cancel_requested and job.status=='held'
        except PermissionDenied:pass
    decisions = {v: [] for v in ('approve', 'return', 'reject')}
    again = status.get('approve_again')
    if current and r and (status['stage'] in ('review', 'rework') or again) and not work.cancel_requested and not (work.lease_until and work.lease_until > timezone.now()):
        from apps.policy.services import active_component, reference_values
        from apps.finance import forecast_gaps
        try:
            require(actor, work.case, 'finance.forecast.review')
            require(actor, work.case, 'finance.read')
            purpose = 'forecast_rollover' if scenario.parent_id else 'forecast'
            matrix = reference_values(active_component('D05.decision_action_matrix', work.case))[0]
            candidates = [entry for entry in matrix.get('finance', []) if entry['purpose'] == purpose]
            for verdict in ('return', 'reject', 'approve'):
                worked_out_by = r.actor_id
                if verdict == 'approve':
                    if again and (again in forecast.NEEDS_ACCESS or not forecast.current_start(r.result['as_of'])):
                        continue
                    if again:
                        # Approving again works out the same forecast afresh, so the stored calculation need not be current.
                        _, held, worked_out_by = forecast.fresh_gaps(r)
                    else:
                        forecast.review_snapshot(r)
                        held = forecast_gaps.hold(r)
                    if held:
                        continue
                    if worked_out_by is None:
                        preparer = works_out(work, actor)
                        require(preparer, work.case, 'finance.forecast.calculate')
                        worked_out_by = preparer.pk
                for role in dict.fromkeys(entry['role'] for entry in candidates if verdict in entry['actions']):
                    try:
                        forecast.review_authority(actor, work.case, purpose, role, verdict, worked_out_by)
                    except (ValidationError, PermissionDenied):
                        continue
                    decisions[verdict].append(role)
        except (ValidationError, PermissionDenied):
            pass
    if (current and group and status['stage'] == 'group_review' and not work.cancel_requested
            and not (work.lease_until and work.lease_until > timezone.now())):
        from apps.finance import group_forecast
        binding = document(work)
        try:
            if binding:
                decisions = group_forecast.review_options(binding, actor)
        except (ValidationError, PermissionDenied):
            pass
    review_roles = list(dict.fromkeys(role for roles in decisions.values() for role in roles))
    can_restart=False;restart_policy=None
    try:
        require(actor,work.case,'factory.manage');require(actor,work.case,'evidence.add')
        from apps.policy.services import active_component
        from .factory_definitions import definition
        restart_policy=active_component(definition(DEFINITION)['component'],work.case).pk
        can_restart=work.cancel_requested and work.status=='cancelled' and not (work.lease_until and work.lease_until>timezone.now()) and not any(j.status in ['pending','unknown','leased','held'] for j in jobs) and not PublicationReceipt.objects.filter(publication__factory_work=work).exists()
    except (PermissionDenied,ValidationError):pass
    group_disclosure=None
    group_binding=document(work)
    if group_binding and selected['audience']=='group':
        from django.contrib.auth import get_user_model
        group_disclosure={'configuration':group_binding.snapshot['projection_config'],
            'recipients':list(get_user_model().objects.filter(pk__in=group_binding.snapshot['projection']['recipient_ids']).order_by('pk').values('id','username')),
            'payload_sha256':group_binding.version.payload_sha256}
    progress = {'label': 'Investigating the selected cash forecast sources.', 'watching': True} if step == 'ACT04' else None
    return {'group_disclosure':group_disclosure,'can_restart':can_restart,'restart_policy':restart_policy,'review_roles':review_roles,'decisions':decisions,'scenario':scenario,'selection':selected,'run':r,'document':document(work),'jobs':jobs,'status':status,'finding':issue,'intake_current':current,'readiness_changed':changed,'next_options':options,'next_action':next_action,'can_correct':can_correct,'progress':progress}


def reconcile(actor,work_id,expected,adapter=None):
    from .factory_forecast_recovery import reconcile as check_original

    return check_original(actor, work_id, expected, adapter)


@transaction.atomic
def operate(actor,work_id,expected,case_expected,job_id,action,reason):
    from .factory import access,cancellation_status
    from apps.documents.delivery import operate_publication
    w=Work.objects.select_for_update(of=('self',)).select_related('case').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);require(actor,w.case,'document.operate')
    if any(type(pk) is not int or pk<1 for pk in [expected,case_expected,job_id]) or w.revision!=expected:raise ValidationError('STALE_VERSION: refresh exact forecast and engagement versions')
    if w.lease_until and w.lease_until>timezone.now():raise ValidationError('Wait for the current worker before operating delivery')
    if not PublicationJob.objects.filter(pk=job_id,publication__factory_work=w).exists():raise ValidationError('Choose this work original delivery')
    if action not in ['cancel','retry'] or not isinstance(reason,str):raise ValidationError('Choose a native recovery action and explain it')
    operate_publication(actor,w.case_id,job_id,action,reason,case_expected)
    w.status=cancellation_status(w) if w.cancel_requested else 'ready' if action=='retry' else 'blocked'
    w.finding='' if action=='retry' else 'Delivery cancelled. Review a current source package before another publication.'
    w.observation_hash='';w.revision+=1;w.save();return w


@transaction.atomic
def cancel(actor,work_id,expected):
    from .factory import access,manage,cancellation_status
    if type(expected) is not int or expected<1:raise ValidationError('Exact rendered work version required')
    w=Work.objects.select_for_update(of=('self',)).select_related('case').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.manage',DEFINITION)
    if w.revision!=expected:raise ValidationError('STALE_VERSION: refresh current forecast work')
    if w.status in ['verified','followup_needed']:raise ValidationError('Delivered or accepted work requires native follow-up')
    if w.status=='cancelled':return w
    if not w.cancel_requested:w=manage(actor,w.pk,w.revision,'cancel')
    if w.lease_until and w.lease_until>timezone.now():return w
    w.status=cancellation_status(w);w.finding='Stopping work cannot undo an already delivered document or forecast review.'
    w.lease_until=None;w.revision+=1;w.save();return w


@transaction.atomic
def restart(actor, work_id, expected, case_expected, selected, configuration_id, reason):
    """Fresh human instruction after settled, never-delivered preparation only."""
    from .factory import access, profile
    from .factory_definitions import definition
    from apps.agents.factory_coordinator import pending, has_receipt
    from apps.policy.services import active_component
    w = Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.manage',DEFINITION)
    w.case=lock_case(actor,w.case_id,'evidence.add',case_expected)
    if type(expected) is not int or w.revision!=expected or w.status!='cancelled' or not w.cancel_requested:
        raise ValidationError('Only settled stopped forecast preparation can receive a fresh instruction')
    if w.lease_until and w.lease_until>timezone.now() or PublicationJob.objects.filter(publication__factory_work=w,status__in=['pending','unknown','leased','held']).exists():
        raise ValidationError('Resolve every original effect before restarting')
    planning=pending(w)
    if planning and not has_receipt(planning):
        raise ValidationError('Resolve the original planning response before restarting')
    if PublicationReceipt.objects.filter(publication__factory_work=w).exists():
        raise ValidationError('Delivered forecasts require source-owned follow-up, not restart')
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:
        raise ValidationError('Explain the explicit fresh preparation instruction')
    old,previous=source(w,actor,False)
    scenario,rows=sources.selection(actor,w.case,selected)
    if (selected['audience']=='group')!=(previous['audience']=='group'):
        raise ValidationError('Start separate explicit work for the group audience; restart preserves audience class')
    if scenario.reference!=old.reference:
        raise ValidationError('Restart only the exact native scenario reference')
    config=active_component(definition(DEFINITION)['component'],w.case)
    if type(configuration_id) is not int or config.pk!=configuration_id:
        raise ValidationError('Explicitly select the exact current reviewed operating policy')
    old_policy=w.policy_id
    if old_policy and old_policy!=config.pk:
        require(actor,w.case,'policy.activate')
    w.policy=config
    _,value=profile(w)
    principal(w,value,'preparer_id');principal(w,value,'executor_id')
    if w.budget_limit==0 and w.budget_used==0:
        w.budget_limit=value['max_tokens']
    old_head=w.source_head_id
    w.source_head=capture(actor,w.case,selected,'factory.forecast_source')
    w.cancel_requested=False;w.status='ready';w.finding='';w.lease_until=None;w.fence+=1;w.revision+=1;w.save()
    event(actor,w.case,'factory.forecast_restarted',work=w.pk,previous=old_head,current=w.source_head_id,previous_policy=old_policy,current_policy=config.pk,reason=reason,spent=w.budget_used,lifetime_allowance=w.budget_limit)
    return w

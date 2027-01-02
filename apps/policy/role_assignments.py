"""D05 nomination/eligibility interfaces; explicit owner values, never action grants."""
from apps.core.read_observation import observed_value
import json
from collections import defaultdict
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.utils import timezone
from jsonschema import Draft202012Validator,FormatChecker
from apps.core.services import lock_case
from .document_validators import ROLES

COMPONENT='D05.role_principal_assignments'
V1='schema:psl/role-assignment/v1'
V2='schema:psl/role-assignment/v2'
ELIGIBILITY={'type':'object','properties':{'roles':{'type':'array','minItems':2,'maxItems':len(ROLES),'uniqueItems':True,'items':{'enum':ROLES}},
    'valid_from':{'type':'string','format':'date-time'},'valid_until':{'type':'string','format':'date-time'}},
    'required':['roles','valid_from','valid_until'],'additionalProperties':False}
BASE={'role':{'enum':ROLES},'user_id':{'type':'integer','minimum':1,'maximum':2147483647}}
SCHEMAS={V1:{'type':'object','properties':BASE,'required':list(BASE),'additionalProperties':False},
    V2:{'type':'object','properties':dict(BASE,eligibility=ELIGIBILITY),'required':list(BASE)+['eligibility'],'additionalProperties':False}}


def principal_id(value):
    """JSON Schema integers include 17.0. Preserve old hashes and normalize at the boundary."""
    if type(value) is float and value.is_integer():
        value = int(value)
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise ValidationError('A positive integer account ID is required.')
    return value


def instant(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        if timezone.is_naive(result):raise ValueError()
        return result
    except (ValueError,TypeError,AttributeError):raise ValidationError('Explicit timezone-aware eligibility timestamps required') from None


def signature(value):
    e=value['eligibility']
    return (tuple(sorted(e['roles'])),instant(e['valid_from']),instant(e['valid_until']))


def validate_assignment_shape(target):
    schema=SCHEMAS.get(target.schema_ref)
    if schema is None or list(Draft202012Validator(schema,format_checker=FormatChecker()).iter_errors(target.content)):
        raise ValidationError('Expected a closed typed role assignment v1 or explicit eligibility v2')
    value=target.content
    principal_id(value['user_id'])
    if 'eligibility' in value:
        roles,start,end=signature(value)
        if value['role'] not in roles or start>=end:raise ValidationError('Eligibility must include this role and have a positive explicit window')


def validate_collection(values, *, runtime=False, known_users=None):
    # A person may hold several roles. Resolve everyone in one fresh snapshot.
    # At runtime inactive nominees remain part of history, and the actual
    # decision maker's active status is checked separately by assert_assigned.
    ids = {principal_id(v['user_id']) for v in values}
    if known_users is None:
        people = get_user_model().objects.filter(pk__in=ids)
        if not runtime:
            people = people.filter(is_active=True)
        known_users = set(people.values_list('pk', flat=True))
    if not ids.issubset(known_users):
        raise ValidationError('Unknown or inactive nominated human')
    for user_id in ids:
        group=[v for v in values if principal_id(v['user_id'])==user_id]
        explicit=[v for v in group if 'eligibility' in v]
        if explicit:
            expected=signature(explicit[0])
            if len(explicit)!=len(group) or any(signature(v)!=expected for v in explicit) or set(expected[0])!={v['role'] for v in group}:
                raise ValidationError('Every assigned role in this exact human bundle needs the same explicit eligibility and window')


def eligibility(case,values,user_id,at=None,*,active=None):
    user_id = principal_id(user_id)
    group=[v for v in values if principal_id(v['user_id'])==user_id];roles=sorted({v['role'] for v in group})
    state='not_assigned';eligible=False
    if active is False:state='inactive_account'
    elif roles:
        if len(roles)==1:state='single_role';eligible=True
        elif all('eligibility' in v for v in group):
            start,end=signature(group[0])[1:];eligible=start<=(at or timezone.now())<end
            state='explicit_current' if eligible else 'eligibility_window_not_current'
        elif case.synthetic:state='synthetic_fixture_only';eligible=True
        else:state='owner_eligibility_unconfigured'
    return {'user_id':user_id,'roles':roles,'eligibility':state,'eligible_role_bundle':eligible,
        'action_authority_granted':False,'independence_controls_waived':False}


@dataclass(frozen=True)
class _AssignmentBatch:
    references: dict
    evidence: dict
    users: set


def _load_batch(configs):
    from apps.core.models import Evidence
    from .models import RegisteredReference
    from .services import evidence_key, reference_key

    wanted, proofs = set(), set()
    for config in configs:
        envelope = config.envelope
        try:
            for item in envelope['value']:
                ref, version = reference_key(item)
                if isinstance(ref, str) and type(version) is int and 0 < version <= 2**31 - 1:
                    wanted.add((config.case_id, ref, version))
            for key in [*envelope['evidence_refs'], envelope['human_decision_ref']]:
                proofs.add(evidence_key(key))
        except (KeyError, TypeError, ValidationError):
            # validate_envelope rejects the malformed project independently.
            continue
    references, evidence = defaultdict(dict), defaultdict(dict)
    ids = set()
    records = RegisteredReference.objects.filter(
        case_id__in={c for c, _, _ in wanted}, ref__in={r for _, r, _ in wanted},
        version__in={v for _, _, v in wanted})
    for row in records:
        if (row.case_id, row.ref, row.version) in wanted:
            references[row.case_id][row.ref, row.version] = row
            if isinstance(row.content, dict):
                try:
                    ids.add(principal_id(row.content.get('user_id')))
                except ValidationError:
                    continue  # validate_assignment_shape rejects only the affected configuration.
    for case_id, pk, kind in Evidence.objects.filter(pk__in=proofs).values_list('case_id', 'pk', 'kind'):
        evidence[case_id][pk] = kind
    users = set(get_user_model().objects.filter(pk__in=ids).values_list('pk', flat=True))
    return _AssignmentBatch(references, evidence, users)


_resolving = ContextVar('resolving_assignments', default=frozenset())


def _scoped_origins(configs, at):
    """One permission query per applier and action, one health check per distinct origin."""
    from .impact import policy_cases
    from .scopes import source_health, values

    applications = [c.scope_application for c in configs if hasattr(c, 'scope_application')]
    by_actor, sources = defaultdict(set), {}
    for app in applications:
        by_actor[app.actor].update((app.configuration.case_id, app.source.configuration.case_id))
        sources[app.source_id] = app.source
    access = {(actor.pk, action): set(policy_cases(actor, action).filter(pk__in=ids).values_list('pk', flat=True))
              for actor, ids in by_actor.items() for action in ('policy.read', 'policy.configure')}
    healthy = {}
    for pk, source in sorted(sources.items()):
        if source.configuration.component == COMPONENT and source_health(source, at) == 'ACTIVE':
            healthy[pk] = values(source.configuration)
    return access, healthy


def _origin_permits(config, application, local, access, healthy):
    from .scopes import application_matches

    source = application.source
    origin = source.configuration.case
    return (config.case_id in access[application.actor_id, 'policy.configure']
            and origin.pk in access[application.actor_id, 'policy.read']
            and config.case.tenant == origin.tenant and config.case.synthetic == origin.synthetic
            and (source.kind == 'organization' or config.case_id == origin.pk)
            and source.pk in healthy and application_matches(config, application, healthy[source.pk], local))


def assigned_projects(actor, projects, role):
    """Resolve active D05 bundles in bulk, checking linked sources through the native authority path."""
    from django.db.models import Case, OuterRef, Q, Subquery, When
    from .models import Configuration, PolicyState, RegisteredReference
    from .services import validate_envelope

    # Origin checks may need project read access. A nomination cannot establish
    # its own source authority, directly or through another scoped application.
    key = (actor.pk, role)
    if key in _resolving.get():
        return []
    possible = RegisteredReference.objects.filter(
        case__in=projects, schema_ref__in=SCHEMAS, content__role=role, content__user_id=actor.pk).values('case_id')
    latest = PolicyState.objects.filter(configuration_id=OuterRef('pk')).order_by('-pk').values('state')[:1]
    heads = (Configuration.objects.filter(case_id__in=possible, component=COMPONENT)
             .annotate(current=Subquery(latest))
             .filter(Q(current__isnull=True) | Q(current__in=('active', 'revoked', 'superseded')))
             .order_by('case_id', Case(When(current__isnull=True, then=0), default=1), '-revision').distinct('case_id'))
    heads = heads.select_related('case', 'scope_application__actor', 'scope_application__source__configuration__case')
    configs = [c for c in heads if c.current == 'active']
    if not configs:
        return []
    batch = _load_batch(configs)
    at = timezone.now()
    named = []
    token = _resolving.set(_resolving.get() | {key})
    try:
        access, healthy = _scoped_origins(configs, at)
        for config in configs:
            try:
                values = validate_envelope(config.case, config.envelope, runtime=True, batch=batch)
                end = config.envelope.get('effective_until')
                if instant(config.envelope['effective_from']) > at or (end and at >= instant(end)):
                    continue
                result = eligibility(config.case, values, actor.pk, at, active=actor.is_active)
                if role not in result['roles'] or not result['eligible_role_bundle']:
                    continue
                application = getattr(config, 'scope_application', None)
                if application and not _origin_permits(config, application, values, access, healthy):
                    continue
                named.append(config.pk)
            except (ValidationError, PermissionDenied, ValueError, KeyError, TypeError):
                continue
    finally:
        _resolving.reset(token)
    # A command may have waited for a source lock since choosing these versions.
    return list(Configuration.objects.filter(pk__in=named).annotate(current=Subquery(latest))
                .filter(current='active').values_list('case_id', flat=True))


def assert_assigned(actor,case,values,role):
    if not observed_value(('active-user',actor.pk),lambda:get_user_model().objects.filter(pk=actor.pk,is_active=True).exists()):raise PermissionDenied('Current active nominated human required')
    if not any(v['role']==role and principal_id(v['user_id'])==actor.pk for v in values):raise PermissionDenied('Human role is not assigned by current policy')
    result=eligibility(case,values,actor.pk,active=True)
    if not result['eligible_role_bundle']:
        if result['eligibility']=='owner_eligibility_unconfigured':raise ValidationError('Operational dual-role eligibility is not configured for this exact bundle')
        raise ValidationError('Explicit role-bundle eligibility window is not current')


def _draft(actor,case_id,assignments,evidence_id,effective_from,component,v1,v2,key,prefix,v3=None):
    from .services import register_reference,save_draft
    from .registry import components
    case=lock_case(actor,case_id,'policy.configure')
    if not isinstance(assignments,list) or not 1<=len(assignments)<=100 or any(not isinstance(v,dict) for v in assignments):
        raise ValidationError('Supply one to100 assignment objects within this technical draft budget')
    if len(json.dumps(assignments,allow_nan=False))>32000:raise ValidationError('Role assignment draft budget exceeded')
    if timezone.is_naive(effective_from):raise ValidationError('Timezone-aware configuration effective time required')
    refs=[register_reference(actor,case_id,prefix+':'+str(uuid4()),v3 if v3 and 'decision_scope' in v else v2 if key in v else v1,v,evidence_id).ref for v in assignments]
    return save_draft(actor,case_id,{'slot_id':'D05','component_id':component,'component_schema_ref':components()[component]['schema_ref'],
        'schema_version':'1','policy_revision':1,'lifecycle':'draft','subject_scope':{'kind':'project' if case.kind=='project' else 'service','ref':str(case.pk)},
        'effective_from':effective_from.isoformat(),'effective_until':None,'evidence_refs':[f'evidence:{evidence_id}'],
        'human_decision_ref':f'evidence:{evidence_id}','implementation_id':'psl.reference-validation','implementation_version':'1',
        'reviewed_implementation_ref':'code:apps/policy/services.py#reference-validation-v1','fixture_scope':'synthetic_test' if case.synthetic else 'operational','value':refs})


@transaction.atomic
def draft(actor,case_id,assignments,evidence_id,effective_from):
    return _draft(actor,case_id,assignments,evidence_id,effective_from,COMPONENT,V1,V2,'eligibility','roles')


@transaction.atomic
def draft_delegations(actor,case_id,delegations,evidence_id,effective_from):
    from .delegation_validators import V1 as D1,V2 as D2,V3 as D3
    return _draft(actor,case_id,delegations,evidence_id,effective_from,'D05.delegation_rules',D1,D2,'delegate_eligibility','delegations',D3)


def invoice_delegation_source(actor,case):
    from .services import resolve,reference_values
    from .impact import configuration,context
    context(actor,case.pk);authorize_header(actor,case,'D05.delegation_rules')
    result=resolve('D05.delegation_rules',case)
    if result.status=='ACTIVE':
        config=configuration(actor,case.pk,result.configuration.pk)
        return config,reference_values(config)
    if result.status in ['CONFLICT','AMBIGUOUS']:raise ValidationError('Resolve conflicting delegation sources before editing invoice delegates')
    return None,[]


@transaction.atomic
def draft_invoice_delegation(actor,case_id,value,evidence_id,effective_from,source_configuration,replacement=None):
    """Preserve other native delegation records; replace only an exact scoped invoice row."""
    from apps.finance.billing import digest
    case=lock_case(actor,case_id,'policy.configure')
    current,records=invoice_delegation_source(actor,case)
    if source_configuration is not None and type(source_configuration) is not int:raise ValidationError('Exact delegation source version required')
    if source_configuration!=(current.pk if current else None):raise ValidationError('STALE_VERSION: delegation source changed; reload before saving')
    updated=list(records)
    if replacement:
        matches=[i for i,r in enumerate(records) if digest(r)==replacement and r.get('decision_scope',{}).get('decision_type')=='finance.invoice.review'
            and r['decision_scope']['case_ref']==str(case.pk)]
        if len(matches)!=1:raise ValidationError('STALE_VERSION: select one unchanged invoice delegation to replace')
        updated[matches[0]]=value
    else:updated.append(value)
    return draft_delegations(actor,case_id,updated,evidence_id,effective_from)


def authorize_header(actor,case,component):
    from .impact import configuration
    from .models import Configuration
    for candidate in Configuration.objects.filter(case=case,component=component).order_by('-revision'):
        if candidate.states.order_by('-pk').first().state in ['active','revoked','superseded']:
            return configuration(actor,case.pk,candidate.pk)
    return None


def _with_window(row,values):
    """The owner's window for a person on explicit eligibility rows; null for everyone else."""
    group=[v for v in values if v['user_id']==row['user_id']]
    if group and all('eligibility' in v for v in group):
        _,start,end=signature(group[0]);return dict(row,valid_from=start.isoformat(),valid_until=end.isoformat())
    return dict(row,valid_from=None,valid_until=None)


def report(actor,case_id):
    from .impact import context,configuration
    from .services import resolve,reference_values
    case=context(actor,case_id)
    # Reauthorize the stored origin even when revocation makes resolution unavailable.
    # An empty/unavailable result must not bypass the same source boundary as a current one.
    authorize_header(actor,case,COMPONENT)
    resolved=resolve(COMPONENT,case)
    if resolved.status!='ACTIVE':return {'component':COMPONENT,'status':resolved.status,'assignments':[],'effects_scheduled':False}
    cfg=configuration(actor,case_id,resolved.configuration.pk);values=reference_values(cfg)
    people={principal_id(v['user_id']) for v in values}
    active_people=set(get_user_model().objects.filter(pk__in=people,is_active=True).values_list('pk',flat=True))
    return {'component':COMPONENT,'configuration':cfg.pk,'status':'ACTIVE','assignments':[_with_window(eligibility(case,values,pk,active=pk in active_people),values) for pk in sorted(people)],
        'effects_scheduled':False,'action_authority_granted':False,'independence_controls_waived':False}

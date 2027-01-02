"""Explicit scoped sources and target-local policy applications, without precedence."""
from datetime import datetime
import uuid
from django.core.exceptions import PermissionDenied, ValidationError, ObjectDoesNotExist
from django.db import connection, transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from apps.core.models import Case, Evidence
from apps.core.read_observation import observed_value
from apps.core.services import event
from apps.identity.services import require, subject_scope
from .models import Configuration, ScopeVersion, ScopeState, ScopeApplication
from adapters.policy_scope import bind


def state(source):
    return observed_value(('scope.state', source.pk),
                          lambda: source.states.order_by('-pk').values_list('state', flat=True).first())


def family(source):
    return ScopeVersion.objects.filter(configuration__case=source.configuration.case,
        configuration__component=source.configuration.component, kind=source.kind, ref=source.ref)


def mutex(source):
    # Local workflow transactions retain this lock until their effect reservation commits.
    # Source transitions take the same lock, so revocation cannot interleave that boundary.
    if connection.in_atomic_block:
        from .costing_validators import COMPONENT as COSTING

        # costing_studio.selected calls source_health before source_case locks
        # the owner. Take the owner first, as publication already does.
        if source.kind == 'organization' and source.configuration.component == COSTING:
            Case.objects.select_for_update().only('pk').get(pk=source.configuration.case_id)
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s, %s)', [74123, source.pk])


def authorized(actor, case, action):
    require(actor, case, 'case.read')
    require(actor, case, action)


def authorize_publication(actor, case):
    """The home publishes automatic rules. Older sources remain usable by explicit application."""
    from .organisation_rules import current_set

    authorized(actor, case, 'policy.read')
    registration = current_set(case.tenant, case.synthetic)
    if registration and case.pk != registration.home_id:
        raise PermissionDenied('Publish organisation rules from the registered home workspace.')


def descriptor(config, kind, ref):
    case = config.case
    if kind == 'organization' and ref == case.tenant:
        return
    if kind == 'project' and case.kind == 'project' and ref == str(case.pk):
        return
    if kind == 'service' and case.kind == 'support' and ref == str(case.pk):
        return
    if kind == 'contract' and ref.startswith('evidence:'):
        # A recorded draft SOW is usable before signature; this never signs it.
        if Evidence.objects.filter(case=case, pk=ref[9:] if ref[9:].isdigit() else None, kind='sow').exists():
            return
    raise ValidationError('Scope must identify this tenant, project, service or recorded SOW')


def inline_value(config):
    from .registry import PROJECT_USE_COMPONENTS
    return config.component == 'D04.iana_timezone' or config.component in PROJECT_USE_COMPONENTS


def values(config, *, budget=None):
    from .services import reference_values
    if inline_value(config):
        return [config.envelope['value']]
    return reference_values(config, budget=budget)


def source_health(source, at=None, *, budget=None, prefetched=None):
    # One page read asks this of the same organisation source many times. A caller with its own time, byte budget or
    # preloaded rows is always answered from them.
    from .role_assignments import _resolving

    # Inside a role lookup some rows are left out to stop it looping, so what is found there is not kept.
    if at is not None or budget is not None or prefetched is not None or _resolving.get():
        return _source_health(source, at, budget=budget, prefetched=prefetched)
    return observed_value(('scope.health', source.pk, subject_scope()), lambda: _source_health(source))


def _source_health(source, at=None, *, budget=None, prefetched=None):
    from .services import validate_envelope
    mutex(source)
    at = at or timezone.now()
    current = prefetched['state'] if prefetched is not None else state(source)
    if current == 'revoked':
        return 'REVOKED'
    if current != 'active':
        return 'INVALID'
    if prefetched is not None and 'head_pk' in prefetched:
        if prefetched['head_pk'] != source.pk:
            return 'INVALID'
    else:
        head = family(source).filter(states__state__in=['active', 'revoked']).only('id').order_by('-revision').first()
        if head.pk != source.pk:
            return 'INVALID'
    try:
        activated = (prefetched['activated'] if prefetched is not None and prefetched.get('activated') is not None
                     else source.states.filter(state='active').select_related('actor').latest('pk'))
        authorized(activated.actor, source.configuration.case, 'policy.activate')
        descriptor(source.configuration, source.kind, source.ref)
        validate_envelope(source.configuration.case, source.configuration.envelope, runtime=True, budget=budget)
        config_state = (prefetched['config_state'] if prefetched is not None and 'config_state' in prefetched
                        else source.configuration.states.order_by('-pk').first().state)
        if config_state != 'validated':
            return 'INVALID'
        start = datetime.fromisoformat(source.configuration.envelope['effective_from'])
        end_raw = source.configuration.envelope.get('effective_until')
        end = datetime.fromisoformat(end_raw) if end_raw else None
        if timezone.is_naive(start) or (end is not None and timezone.is_naive(end)):
            return 'INVALID'
    except (PermissionDenied, ValidationError, ValueError, KeyError, TypeError):
        return 'INVALID'
    if at < start:
        return 'MISSING'
    if end and at >= end:
        return 'EXPIRED'
    return 'ACTIVE'


@transaction.atomic
def create(actor, configuration_id, kind, ref, binding_paths):
    from .services import validate_envelope
    config = Configuration.objects.select_related('case').get(pk=configuration_id)
    case = Case.objects.select_for_update().get(pk=config.case_id)
    authorized(actor, case, 'policy.configure')
    if config.states.order_by('-pk').first().state != 'validated' or ScopeApplication.objects.filter(configuration=config).exists():
        raise ValidationError('Sources require an independently validated, unapplied configuration')
    descriptor(config, kind, ref)
    if kind == 'organization':
        authorize_publication(actor, case)
    validate_envelope(case, config.envelope)
    bind(values(config), binding_paths, [])
    versions = ScopeVersion.objects.filter(configuration__case=case, configuration__component=config.component, kind=kind, ref=ref)
    revision = (versions.order_by('-revision').values_list('revision', flat=True).first() or 0) + 1
    source = ScopeVersion.objects.create(configuration=config, kind=kind, ref=ref, revision=revision,
        binding_paths=binding_paths, created_by=actor)
    ScopeState.objects.create(source=source, state='draft', actor=actor)
    event(actor, case, 'policy.scope.drafted', source=source.pk, kind=kind, ref=ref, revision=revision)
    return source


@transaction.atomic
def transition(actor, source_id, target):
    from .services import require_effective_replacement, validate_envelope
    source = ScopeVersion.objects.select_related('configuration__case').get(pk=source_id)
    case = Case.objects.select_for_update().get(pk=source.configuration.case_id)
    authorized(actor, case, 'policy.activate' if target in ['active', 'revoked'] else 'policy.configure')
    if source.kind == 'organization' and target != 'revoked':
        authorize_publication(actor, case)
    # Lock every existing version before supersession (canonical order).
    with connection.cursor() as cursor:
        cursor.execute('''
            SELECT pg_advisory_xact_lock(74123, ordered.id::integer)
            FROM (SELECT v.id FROM policy_scopeversion v
                  JOIN policy_configuration c ON c.id = v.configuration_id
                  WHERE c.case_id = %s AND c.component = %s AND v.kind = %s AND v.ref = %s
                  ORDER BY v.id) ordered
        ''', [case.pk, source.configuration.component, source.kind, source.ref])
    if (state(source), target) not in [('draft', 'validated'), ('validated', 'active'), ('active', 'revoked')]:
        raise ValidationError('Invalid scoped policy lifecycle transition')
    if target != 'revoked':
        descriptor(source.configuration, source.kind, source.ref)
        validate_envelope(case, source.configuration.envelope)
        if source.configuration.states.order_by('-pk').first().state != 'validated':
            raise ValidationError('Source configuration must remain validated')
    if target == 'active':
        if family(source).order_by('-revision').first().pk != source.pk:
            raise ValidationError('Stale scope draft')
        last = ScopeState.objects.filter(source_id=OuterRef('pk')).order_by('-pk')
        active = list(family(source).exclude(pk=source.pk).alias(current=Subquery(last.values('state')[:1]))
                      .filter(current='active').only('pk').order_by('pk'))
        if source.kind == 'organization' and len(active) > 1:
            raise ValidationError('Conflicting active organisation sources require review.')
        if active:
            require_effective_replacement(source.configuration)
        for other in active:
            ScopeState.objects.create(source=other, state='superseded', actor=actor)
    ScopeState.objects.create(source=source, state=target, actor=actor)
    event(actor, case, 'policy.scope.' + target, source=source.pk,
        impact_reassessment_required=target in ['active', 'revoked'])
    return source


@transaction.atomic
def apply(actor, source_id, case_id, decision_id, bindings):
    from .services import register_reference, save_draft, validate_envelope
    source = ScopeVersion.objects.select_related('configuration__case').get(pk=source_id)
    # A registered home is last for either direction. Unrelated pairs retain
    # their stable UUID order, including historical cross-applications.
    from .organisation_rules import current_set
    origin = source.configuration.case
    registration = current_set(origin.tenant, origin.synthetic)
    target = uuid.UUID(str(case_id))
    ids = sorted({target, origin.pk}, key=lambda pk: (bool(registration and pk == registration.home_id), pk))
    locked = {pk: Case.objects.select_for_update().get(pk=pk) for pk in ids}
    case = locked[target]
    source.configuration.case = locked[origin.pk]
    authorized(actor, source.configuration.case, 'policy.read')
    authorized(actor, case, 'policy.configure')
    if case.tenant != source.configuration.case.tenant or case.synthetic != source.configuration.case.synthetic:
        raise PermissionDenied('Policy scopes cannot cross tenant or classification boundaries')
    if source.kind != 'organization' and case.pk != source.configuration.case_id:
        raise ValidationError('Project, contract and service scopes require their exact case; no implicit rebinding')
    if source_health(source) != 'ACTIVE':
        raise ValidationError('Selected source version is not currently ACTIVE')
    decision = Evidence.objects.filter(case=case, pk=decision_id, kind='policy_decision').first()
    if not decision:
        raise ValidationError('Target owner decision evidence is required')
    bound = bind(values(source.configuration), source.binding_paths, bindings,
        cross_case=case.pk != source.configuration.case_id)
    envelope = dict(source.configuration.envelope, subject_scope={'kind':'project' if case.kind == 'project' else 'service', 'ref':str(case.pk)},
        evidence_refs=[f'evidence:{decision.pk}'], human_decision_ref=f'evidence:{decision.pk}')
    if inline_value(source.configuration):
        envelope['value'] = bound[0]
    else:
        from .models import RegisteredReference
        original = source.configuration.envelope['value']
        refs = [original] if isinstance(original, (dict, str)) else original
        local = []
        for item, content in zip(refs, bound):
            ref, version = (item['artifact_ref'], item['artifact_version']) if isinstance(item, dict) else (item, 1)
            record = RegisteredReference.objects.get(case=source.configuration.case, ref=ref, version=version)
            local.append(register_reference(actor, case.pk, f'scope:{uuid.uuid4()}', record.schema_ref, content, decision.pk))
        if isinstance(original, dict):
            record = local[0]
            envelope['value'] = dict(original, artifact_ref=record.ref, artifact_version=record.version, sha256=record.sha256)
        else:
            envelope['value'] = [r.ref for r in local] if isinstance(original, list) else local[0].ref
    validate_envelope(case, envelope)
    config = save_draft(actor, case.pk, envelope)
    ScopeApplication.objects.create(configuration=config, source=source, bindings=bindings, actor=actor)
    event(actor, case, 'policy.scope.applied', source=source.pk, configuration=config.pk,
        source_configuration=source.configuration_id, source_revision=source.revision)
    return config


def application_health(config, at=None, *, budget=None):
    applications = ScopeApplication.objects.filter(configuration=config)
    # Most rules are local. Avoid joining the source, case and staff tables
    # for them. Always check for an application again on the next lookup.
    if not applications.exists():
        return 'ACTIVE'
    applications = applications.select_related('source__configuration__case', 'actor')
    if budget is not None:
        applications = applications.defer('bindings', 'source__binding_paths', 'source__configuration__envelope')
    application = applications.first()
    if not application:
        return 'INVALID'
    return _application_health(config, application, at, budget=budget)


def _application_health(config, application, at=None, *, budget=None):
    try:
        authorized(application.actor, config.case, 'policy.configure')
        authorized(application.actor, application.source.configuration.case, 'policy.read')
        source = application.source
        if config.case.tenant != source.configuration.case.tenant or config.case.synthetic != source.configuration.case.synthetic:
            return 'INVALID'
        if config.component != source.configuration.component or (source.kind != 'organization' and config.case_id != source.configuration.case_id):
            return 'INVALID'
        if budget is not None:
            budget.load(config, 'envelope')
            budget.load(source.configuration, 'envelope')
            budget.load(source, 'binding_paths')
            budget.load(application, 'bindings')
        if not application_matches(config, application, values(source.configuration, budget=budget),
                                   values(config, budget=budget)):
            return 'INVALID'
    except (PermissionDenied, ValidationError, ValueError, KeyError, ObjectDoesNotExist):
        return 'INVALID'
    return source_health(application.source, at, budget=budget)


def application_matches(config, application, original, local):
    source = application.source
    bound = bind(original, source.binding_paths, application.bindings,
                 cross_case=config.case_id != source.configuration.case_id)
    keys = ('effective_from', 'effective_until', 'implementation_id', 'implementation_version',
            'reviewed_implementation_ref', 'component_schema_ref', 'schema_version', 'fixture_scope')
    return bound == local and all(config.envelope.get(k) == source.configuration.envelope.get(k) for k in keys)


def readable_application(actor, application):
    """The caller has scoped the target. Check the reader's origin access before revealing its identity or health."""
    try:
        authorized(actor, application.source.configuration.case, 'policy.read')
    except PermissionDenied:
        return {'configuration_id': application.configuration_id, 'source_id': None, 'status': 'source_access_needed'}
    return {'configuration_id': application.configuration_id, 'source_id': application.source_id,
            'status': application_health(application.configuration)}


def report(actor, case_id):
    from apps.core.workbench import granted
    case = Case.objects.get(pk=case_id)
    authorized(actor, case, 'policy.read')
    sources = []
    readable = granted(actor, ['case.read', 'policy.read'])
    for source in ScopeVersion.objects.filter(configuration__case=case).select_related('configuration__case').order_by('-pk')[:100]:
        sources.append({'id':source.pk, 'kind':source.kind, 'ref':source.ref, 'revision':source.revision,
            'component':source.configuration.component, 'state':state(source), 'health':source_health(source),
            'binding_paths':source.binding_paths, 'applications':list(source.applications.filter(configuration__case__in=readable).order_by('pk').values_list('configuration_id', flat=True)[:100])})
    applications = []
    rows = ScopeApplication.objects.filter(configuration__case=case).select_related(
        'configuration__case', 'source__configuration__case')
    for application in rows[:100]:
        visible = readable_application(actor, application)
        applications.append({'configuration': visible['configuration_id'], 'source': visible['source_id'],
                             'status': visible['status']})
    return {'sources':sources, 'applications':applications, 'limit':100, 'automatic_precedence':False}


def resolve_source(actor, authority_case_id, component, kind, ref, at=None, expected_revision=None):
    """Typed exact-source lookup; no precedence, inheritance or hidden source enumeration."""
    from .services import Resolution
    case = Case.objects.get(pk=authority_case_id)
    authorized(actor, case, 'policy.read')
    source = ScopeVersion.objects.filter(configuration__case=case, configuration__component=component,
        kind=kind, ref=ref, states__state__in=['active','revoked']).order_by('-revision').first()
    if not source:
        return Resolution('MISSING', component, reason='No published version at the explicit source scope')
    if expected_revision is not None and expected_revision != source.revision:
        return Resolution('INVALID', component, reason='Stale scoped source revision')
    status = source_health(source, at)
    return Resolution(status, component, source if status == 'ACTIVE' else None,
        reason='' if status == 'ACTIVE' else 'Selected scoped source unavailable; no fallback')

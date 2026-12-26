from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re
import hashlib
import json
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from apps.core.models import Evidence
from apps.core.read_observation import is_observing, observed_value
from apps.core.services import lock_case, event
from apps.identity.services import require
from .models import Configuration, PolicyState, RegisteredReference
from .envelope_validation import envelope_errors
from .registry import components, dependencies


NO_ACTIVATED_VERSION = 'No activated component version'


@dataclass(frozen=True)
class Resolution:
    status: str
    component: str
    configuration: object = None
    reason: str = ''


class PolicyHold(ValidationError):
    def __init__(self, results):
        self.results = results
        super().__init__([f'{r.component}: {r.status} {r.reason}' for r in results])


def _observed_list(case_id, values, budget):
    """One fresh query per command lookup. Only read observations can reuse it."""
    if (budget is not None or not 1 < len(values) <= 500
            or not all(isinstance(ref, str) for ref in values)):
        return None
    def read():
        return {row.ref: row for row in RegisteredReference.objects.filter(
            case_id=case_id, ref__in=values, version=1)}
    return observed_value(('policy.registered-list', case_id, tuple(values)), read)


def evidence_key(ref):
    if not isinstance(ref, str) or not re.fullmatch(r'evidence:[1-9][0-9]{0,18}', ref):
        raise ValidationError('Use an exact evidence reference on this case.')
    key = int(ref[9:])
    if key > 2**63 - 1:
        raise ValidationError('Evidence reference is out of range.')
    return key


def policy_decisions(case):
    from apps.core.evidence_access import public_evidence
    return public_evidence(case.evidence.filter(kind='policy_decision'))


def decision_evidence(case, key):
    """Only a policy recorder or activator can supply a decision for adoption."""
    from apps.identity.services import can

    decision = policy_decisions(case).filter(pk=key).select_related('created_by').defer('body').first()
    if decision is None:
        raise ValidationError('Use policy-decision evidence from this exact case')
    if not any(can(decision.created_by, case, action) for action in ('policy.configure', 'policy.activate')):
        raise ValidationError('The decision recorder lacks policy authority on this case.')
    return decision


def _validate_evidence(case, envelope, *, runtime, batch=None):
    decision = evidence_key(envelope.get('human_decision_ref'))
    if not isinstance(envelope.get('evidence_refs'), list):
        raise ValidationError('Supply a list of supporting evidence references.')
    supporting = {evidence_key(ref) for ref in envelope['evidence_refs']}
    ids = supporting | {decision}
    if not runtime:
        # Recheck the recorder through activation. Later staff changes do not
        # undo an adopted decision. Its category and case remain mandatory.
        decision_evidence(case, decision)
        other = supporting - {decision}
        if other and Evidence.objects.filter(case=case, pk__in=other).count() != len(other):
            raise ValidationError('Evidence/decision references must identify evidence on this case')
        return
    if batch is None:
        kinds = observed_value(
            ('envelope-evidence', case.pk, tuple(sorted(ids))),
            lambda: dict(Evidence.objects.filter(case=case, pk__in=ids).values_list('pk', 'kind')),
        )
    else:
        kinds = batch.evidence.get(case.pk, {})
    if not supporting.issubset(kinds):
        raise ValidationError('Evidence/decision references must identify evidence on this case')
    if kinds.get(decision) != 'policy_decision':
        raise ValidationError('Use policy-decision evidence from this exact case')


def reference_key(item):
    return (item['artifact_ref'], item['artifact_version']) if isinstance(item, dict) else (item, 1)


def validate_envelope(case, envelope, runtime=False, *, budget=None, batch=None):
    errors = sorted(envelope_errors(envelope), key=lambda e: str(e.path))
    if errors:
        raise ValidationError([f'{list(e.path)}: {e.message}' for e in errors])
    component = components()[envelope['component_id']]
    if envelope['subject_scope'] != {'kind': 'project' if case.kind == 'project' else 'service', 'ref': str(case.pk)}:
        raise ValidationError('Executable local configurations require exact case scope; reusable sources must be explicitly applied, with no scope or stage fallback')
    if (envelope['fixture_scope'] == 'synthetic_test') != case.synthetic:
        raise ValidationError('Synthetic and operational scopes cannot mix')
    if envelope['implementation_id'] != 'psl.reference-validation' or envelope['implementation_version'] != '1':
        raise ValidationError('Implementation ID/version has no reviewed validator')
    if envelope['reviewed_implementation_ref'] != 'code:apps/policy/services.py#reference-validation-v1':
        raise ValidationError('Reviewed implementation reference does not match code registry')
    if envelope['schema_version'] != '1':
        raise ValidationError('Unsupported schema version')
    if envelope['component_schema_ref'] != component['schema_ref']:
        raise ValidationError('Incorrect component schema')
    try:
        start = datetime.fromisoformat(envelope['effective_from'])
        end = datetime.fromisoformat(envelope['effective_until']) if envelope.get('effective_until') else None
    except (TypeError, ValueError) as exc:
        raise ValidationError('Effective timestamps must be valid ISO-8601 date-times with a timezone offset') from exc
    if timezone.is_naive(start) or (end is not None and timezone.is_naive(end)):
        raise ValidationError('Effective timestamps must include an explicit timezone offset')
    if end and end <= start:
        raise ValidationError('Effective end must follow start')
    _validate_evidence(case, envelope, runtime=runtime, batch=batch)
    value = envelope['value']
    from .registry import PROJECT_USE_COMPONENTS
    if envelope['component_id'] in PROJECT_USE_COMPONENTS:
        if case.kind != 'project':
            raise ValidationError('This permission needs a project workspace.')
        if envelope['component_id'] == 'OPS.specialist_source_reading':
            from apps.agents.specialists import validate_selection
            validate_selection(value['processes'], value['roles'], value['source_kinds'],
                               coordinate=value.get('coordinate_specialists', False))
        if envelope['component_id'] == 'OPS.winning_bid_reuse':
            from apps.pmo.models import RFPOutcome
            from apps.core.models import Case

            for entry in value['answers']:
                outcome = RFPOutcome.objects.filter(pk=entry['outcome_id'], submission__response__rfp__case=case,
                                                    result='won').select_related('submission__response').first()
                if not outcome or not any(row['key'] == entry['requirement'] and row['disposition'] == 'addressed'
                                          for row in outcome.submission.response.matrix):
                    raise ValidationError('Choose an answered requirement in a winning submission from this project.')
                if not Case.objects.filter(pk=entry['destination'], tenant=case.tenant, synthetic=case.synthetic,
                                           kind='project').exists():
                    raise ValidationError('Choose a destination project in the same organisation and data environment.')
        return
    if envelope['component_id'] == 'D04.iana_timezone':
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValidationError('Unknown IANA timezone')
        return
    # Reference-backed values require a reviewed domain schema. Arbitrary text cannot execute rules.
    values = value if isinstance(value, list) else [value]
    storage_rule = envelope['component_id'] == 'D11.template_storage_retention_rules'
    resolved_contents=[]
    observed = _observed_list(case.pk, values, budget) if batch is None else None
    batched = None
    if batch is not None:
        batched = batch.references.get(case.pk, {})
    elif observed is None and budget is None and len(values) > 1:
        wanted_refs = {item['artifact_ref'] if isinstance(item, dict) else item for item in values}
        batched = {(row.ref, row.version): row for row in RegisteredReference.objects.filter(case=case, ref__in=wanted_refs)}
    for item in values:
        ref, version = reference_key(item)
        if observed is not None:
            target = observed.get(ref)
        elif batched is not None:
            target = batched.get((ref, version))
        elif budget is None and is_observing():
            target = observed_value(
                ('registered-ref', case.pk, ref, version),
                lambda r=ref, v=version: RegisteredReference.objects.filter(case=case, ref=r, version=v).first(),
            )
        else:
            targets = RegisteredReference.objects.filter(case=case, ref=ref, version=version)
            if budget is not None:
                targets = targets.defer('content')
            target = targets.first()
        if not target:
            raise ValidationError('Registered domain reference is missing')
        if budget is not None:
            budget.load(target, 'content')
        resolved_contents.append(target.content)
        digest = hashlib.sha256(json.dumps(target.content, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if target.sha256 != digest or (isinstance(item, dict) and (item['sha256'] != digest or item['schema_ref'] != target.schema_ref)):
            raise ValidationError('Referenced content hash/schema does not match')
        if envelope['component_id'] == 'D05.role_principal_assignments':
            from .role_assignments import validate_assignment_shape
            validate_assignment_shape(target)
            continue
        if storage_rule:
            from .document_validators import validate_reference
            validate_reference(envelope['component_id'], target, case, runtime=runtime)
            continue
        from .clock_validators import SUPPORTED as CLOCK_COMPONENTS, validate_reference as validate_clock_reference
        from .document_validators import SUPPORTED, validate_reference
        from .revision_validators import SUPPORTED as REVISION_COMPONENTS, validate_reference as validate_revision_reference
        from .change_validators import SUPPORTED as CHANGE_COMPONENTS, validate_reference as validate_change_reference
        from .emergency_validators import SUPPORTED as EMERGENCY_COMPONENTS, validate_reference as validate_emergency_reference
        from .delivery_validators import SUPPORTED as DELIVERY_COMPONENTS, validate_reference as validate_delivery_reference
        from .rfp_validators import SUPPORTED as RFP_COMPONENTS,validate_reference as validate_rfp_reference
        from .finance_validators import SUPPORTED as FINANCE_COMPONENTS,validate_reference as validate_finance_reference
        from .billing_validators import SUPPORTED as BILLING_COMPONENTS,validate_reference as validate_billing_reference
        from .settlement_validators import SUPPORTED as SETTLEMENT_COMPONENTS,validate_reference as validate_settlement_reference
        from .baas_validators import SUPPORTED as BAAS_COMPONENTS,validate_reference as validate_baas_reference
        from .partner_validators import handles,validate_reference as validate_partner
        from .payment_validators import SCHEMAS as PAYMENT_COMPONENTS,validate_reference as validate_payment
        from .validation_validators import SCHEMAS as VALIDATION_COMPONENTS,validate_reference as validate_discovery
        from .recognition_validators import SCHEMAS as RECOGNITION_COMPONENTS,validate_reference as validate_recognition
        from .hrfinance_validators import handles as hr_handles,validate_reference as validate_hr
        from .payroll_validators import SCHEMAS as PAYROLL_COMPONENTS,validate_reference as validate_payroll
        from .bu_validators import SCHEMAS as BU_COMPONENTS,validate_reference as validate_bu
        from .schedule_validators import SCHEMAS as SCHEDULE_COMPONENTS,validate_reference as validate_schedule
        from .ppe_validators import SCHEMAS as PPE_COMPONENTS,validate_reference as validate_ppe
        from .ledger_validators import SCHEMAS as LEDGER_COMPONENTS,validate_reference as validate_ledger
        from .support_validators import SCHEMAS as SUPPORT_COMPONENTS,validate_reference as validate_support
        from .approval_validators import SCHEMAS as APPROVAL_COMPONENTS,validate_reference as validate_approval
        from .migration_validators import SCHEMAS as MIGRATION_COMPONENTS,validate_reference as validate_migration
        from .d03_validators import SCHEMAS as D03_COMPONENTS,validate_reference as validate_d03
        from .costing_validators import SCHEMAS as COSTING_COMPONENTS,validate_reference as validate_costing
        from .operator_validators import SCHEMAS as OPERATOR_COMPONENTS,validate_reference as validate_operator
        from .readiness_validators import SCHEMAS as READINESS_COMPONENTS,validate_reference as validate_readiness
        from .agent_data_validators import SCHEMAS as DATA_COMPONENTS,validate_reference as validate_data
        from .support_agent_validators import SCHEMAS as SUPPORT_AGENT_COMPONENTS,validate_reference as validate_support_agent
        from .support_release_validators import SCHEMAS as RELEASE_COMPONENTS,validate_reference as validate_release
        from .support_channel_validators import SCHEMAS as CHANNEL_COMPONENTS,validate_reference as validate_channel
        from .signature_validators import COMPONENT as SIGNATURE_COMPONENT, validate_reference as validate_signature
        from .change_applicability_validators import COMPONENT as APPLICABILITY_COMPONENT, validate_reference as validate_applicability
        if envelope['component_id'] == APPLICABILITY_COMPONENT:
            validate_applicability(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] == SIGNATURE_COMPONENT:
            validate_signature(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in CHANNEL_COMPONENTS:
            validate_channel(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in RELEASE_COMPONENTS:
            validate_release(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in SUPPORT_AGENT_COMPONENTS:
            validate_support_agent(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in DATA_COMPONENTS:
            validate_data(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in READINESS_COMPONENTS:
            validate_readiness(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in OPERATOR_COMPONENTS:
            validate_operator(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in COSTING_COMPONENTS:
            validate_costing(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in D03_COMPONENTS:
            validate_d03(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in MIGRATION_COMPONENTS:
            validate_migration(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in APPROVAL_COMPONENTS:
            validate_approval(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in SUPPORT_COMPONENTS:
            validate_support(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in LEDGER_COMPONENTS:
            validate_ledger(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in PPE_COMPONENTS:
            validate_ppe(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in SCHEDULE_COMPONENTS:
            validate_schedule(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in BU_COMPONENTS:
            validate_bu(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in PAYROLL_COMPONENTS:
            validate_payroll(envelope['component_id'],target,case,runtime=runtime)
        elif hr_handles(envelope['component_id'],target):
            validate_hr(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in RECOGNITION_COMPONENTS:
            validate_recognition(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in VALIDATION_COMPONENTS:
            validate_discovery(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in PAYMENT_COMPONENTS:
            validate_payment(envelope['component_id'],target,case,runtime=runtime)
        elif handles(envelope['component_id'],target):
            validate_partner(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in BAAS_COMPONENTS:
            validate_baas_reference(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in SETTLEMENT_COMPONENTS:
            validate_settlement_reference(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in BILLING_COMPONENTS:
            validate_billing_reference(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in FINANCE_COMPONENTS or envelope['component_id']=='D06.unit_sign_currency_period' and target.schema_ref in ['schema:psl/source-conventions/v2','schema:psl/source-conventions/v3']:
            validate_finance_reference(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in RFP_COMPONENTS:
            validate_rfp_reference(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] in DELIVERY_COMPONENTS:
            validate_delivery_reference(envelope['component_id'],target,case)
        elif envelope['component_id'] in EMERGENCY_COMPONENTS:
            validate_emergency_reference(envelope['component_id'],target,case)
        elif envelope['component_id'] in CHANGE_COMPONENTS:
            validate_change_reference(envelope['component_id'],target,case)
        elif envelope['component_id'] in REVISION_COMPONENTS:
            validate_revision_reference(envelope['component_id'],target,case)
        elif envelope['component_id'] in CLOCK_COMPONENTS:
            validate_clock_reference(envelope['component_id'],target,case)
        elif envelope['component_id'] in SUPPORTED:
            validate_reference(envelope['component_id'],target,case,runtime=runtime)
        elif envelope['component_id'] == 'D06.source_schema_ref':
            if target.schema_ref != 'schema:psl/controlled-csv/v1' or target.content != {'columns': ['account', 'amount', 'currency', 'period']}:
                raise ValidationError('Expected the reviewed controlled CSV schema')
        elif envelope['component_id'] == 'D06.unit_sign_currency_period':
            from jsonschema import validate
            from jsonschema.exceptions import ValidationError as SchemaError
            schema = {'type':'object','properties':{'currency':{'type':'string','pattern':'^[A-Z]{3}$'}, 'unit':{'const':'major_currency'}, 'period':{'type':'string','pattern':r'^\d{4}-(0[1-9]|1[0-2])$'}, 'sign_convention':{'enum':['debit_positive','credit_positive']}},'required':['currency','unit','period','sign_convention'],'additionalProperties':False}
            if target.schema_ref != 'schema:psl/source-conventions/v1':
                raise ValidationError('Unsupported source convention schema')
            try:
                validate(target.content,schema)
            except SchemaError as exc:
                raise ValidationError(exc.message)
        else:
            raise ValidationError('Domain semantic validator is not implemented for this component yet; draft is retained')
    if envelope['component_id']=='D05.role_principal_assignments':
        from .role_assignments import validate_collection as validate_role_collection
        validate_role_collection(resolved_contents, runtime=runtime, known_users=batch.users if batch else None)
        return resolved_contents
    if not storage_rule:
        from .d03_validators import validate_collection as validate_d03_collection
        validate_d03_collection(envelope['component_id'],resolved_contents)
        from .payment_validators import validate_collection as validate_payment_collection
        validate_payment_collection(envelope['component_id'],resolved_contents)
        from .partner_validators import validate_collection as validate_partner_collection
        validate_partner_collection(envelope['component_id'],resolved_contents)
        from .settlement_validators import SUPPORTED as SETTLEMENT_COMPONENTS,validate_collection as validate_settlement_collection
        if envelope['component_id'] in SETTLEMENT_COMPONENTS:validate_settlement_collection(envelope['component_id'],resolved_contents)
        from .billing_validators import SUPPORTED as BILLING_COMPONENTS,validate_collection as validate_billing_collection
        if envelope['component_id'] in BILLING_COMPONENTS:validate_billing_collection(envelope['component_id'],resolved_contents)
        from .finance_validators import SUPPORTED as FINANCE_COMPONENTS,validate_collection
        if envelope['component_id'] in FINANCE_COMPONENTS:validate_collection(envelope['component_id'],resolved_contents)
    if envelope['component_id'] in ['D01.change_type_catalogue','D11.adapter_configuration_refs']:
        if len(values)>100:
            raise ValidationError('Standard catalogue exceeds the 100-entry validation budget')
        keys = [content['key'] for content in resolved_contents]
        if len(keys)!=len(set(keys)):
            raise ValidationError('Standard catalogue keys must be unique')


@transaction.atomic
def save_draft(actor, case_id, envelope):
    case = lock_case(actor, case_id, 'policy.configure')
    if not isinstance(envelope, dict):
        raise ValidationError('Configuration envelope must be a JSON object')
    component = envelope.get('component_id')
    if component not in components():
        raise ValidationError('Unknown component')
    _validate_evidence(case, envelope, runtime=False)
    revision = (Configuration.objects.filter(case=case, component=component).order_by('-revision').values_list('revision', flat=True).first() or 0) + 1
    envelope = dict(envelope, policy_revision=revision, lifecycle='draft')
    config = Configuration.objects.create(case=case, component=component, revision=revision, envelope=envelope, created_by=actor)
    PolicyState.objects.create(configuration=config, state='draft', actor=actor)
    event(actor, case, 'policy.drafted', configuration=config.pk, component=component, revision=revision)
    return config


def require_effective_replacement(config):
    # Activation supersedes the predecessor immediately. Scheduling an initial version is safe.
    now = timezone.now()
    if datetime.fromisoformat(config.envelope['effective_from']) > now:
        raise ValidationError('Wait until the new policy takes effect before replacing the active version.')
    end = config.envelope.get('effective_until')
    if end and datetime.fromisoformat(end) <= now:
        raise ValidationError('An expired policy cannot replace the active version.')


@transaction.atomic
def transition(actor, config_id, state):
    config = Configuration.objects.get(pk=config_id)
    case = lock_case(actor, config.case_id, 'policy.activate' if state in ['active', 'revoked'] else 'policy.configure')
    from .models import ScopeVersion
    from .scopes import application_health
    if ScopeVersion.objects.filter(configuration=config).exists():
        raise ValidationError('Scoped source configuration is frozen; use its independent scope lifecycle')
    if state != 'revoked' and application_health(config) != 'ACTIVE':
        raise ValidationError('Scoped origin is unavailable; select and review a new source application')
    current = config.states.order_by('-pk').first().state
    if state not in {'validated', 'active', 'revoked'}:
        raise ValidationError('Unsupported lifecycle action')
    if state == 'validated' and current != 'draft' or state == 'active' and current != 'validated' or state == 'revoked' and current != 'active':
        raise ValidationError('Invalid policy lifecycle transition')
    if state != 'revoked':
        validate_envelope(case, config.envelope)
    if state == 'active':
        latest = Configuration.objects.filter(case=case, component=config.component).order_by('-revision').first()
        if latest.pk != config.pk:
            raise ValidationError('Stale policy draft')
        last = PolicyState.objects.filter(configuration_id=OuterRef('pk')).order_by('-pk')
        active = list(Configuration.objects.filter(case=case, component=config.component).exclude(pk=config.pk)
                      .alias(current=Subquery(last.values('state')[:1])).filter(current='active')
                      .order_by('pk').values_list('pk', flat=True))
        if active:
            require_effective_replacement(config)
        for pk in active:
            PolicyState.objects.create(configuration_id=pk, state='superseded', actor=actor)
    PolicyState.objects.create(configuration=config, state=state, actor=actor)
    event(actor, case, 'policy.' + state, configuration=config.pk)
    if state == 'active' and config.component == 'D05.role_principal_assignments':
        # 14 Dec 2026: the Finance Lead this Who does what names Finance runs the invoice line here (finance_projects).
        from apps.identity.finance_projects import store_named
        store_named(case)
    return config


def _resolution_candidate(component, case):
    """Read one metadata row. Missing history outranks even a newer active revision."""
    # Inspect the latest state of EVERY revision before filtering. Applying
    # the state filter inside the lateral join could resurrect a revoked rule.
    rows = Configuration.objects.raw("""
        SELECT c.id, c.case_id, c.component, c.revision, latest.state AS observed_state
        FROM "policy_configuration" c
        LEFT JOIN LATERAL (
            SELECT s.state FROM policy_policystate s
            WHERE s.configuration_id = c.id ORDER BY s.id DESC LIMIT 1
        ) latest ON true
        WHERE c.case_id = %s AND c.component = %s
          AND (latest.state IS NULL OR latest.state IN ('active', 'revoked', 'superseded'))
        ORDER BY (latest.state IS NULL) DESC, c.revision DESC LIMIT 1
    """, [case.pk, component])
    candidate = next(iter(rows), None)
    if candidate is not None:
        if candidate.observed_state is None:
            raise ValidationError('A configuration revision is missing its state.')
        if not is_observing():
            # Commands must re-read the winning state at the point of use.
            del candidate.observed_state
    return candidate


def _latest_state(config):
    if hasattr(config, 'observed_state'):
        if config.observed_state is None:
            raise ValidationError('A configuration revision is missing its state.')
        return config.observed_state
    return config.states.order_by('-pk').values_list('state', flat=True).first()


def resolve(component, case, at=None, expected_revision=None, *, budget=None):
    if at is None and expected_revision is None and budget is None:
        from apps.core.read_observation import observed_value
        return observed_value(('policy.resolve', component, case.pk), lambda: _resolve(component, case))
    return _resolve(component, case, at, expected_revision, budget=budget)


def _resolve(component, case, at=None, expected_revision=None, *, budget=None):
    at = at or timezone.now()
    config = _resolution_candidate(component, case)
    if config is None:
        return Resolution('MISSING', component, reason=NO_ACTIVATED_VERSION)
    state = _latest_state(config)
    if state == 'revoked':
        return Resolution('REVOKED', component)
    if state != 'active':
        return Resolution('INVALID', component, reason='Selected policy revision is no longer active')
    from .scopes import application_health
    origin_status = application_health(config, at, budget=budget)
    if origin_status != 'ACTIVE':
        return Resolution(origin_status, component, reason='Explicit scoped source is unavailable; no fallback')
    if expected_revision is not None and config.revision != expected_revision:
        return Resolution('INVALID', component, reason='Stale policy revision')
    try:
        if budget is not None and 'envelope' in config.get_deferred_fields():
            budget.load(config, 'envelope')
        validate_envelope(case, config.envelope, runtime=True, budget=budget)
        start = datetime.fromisoformat(config.envelope['effective_from'])
        end = datetime.fromisoformat(config.envelope['effective_until']) if config.envelope.get('effective_until') else None
        if timezone.is_naive(start) or (end is not None and timezone.is_naive(end)):
            return Resolution('INVALID', component, reason='Naive effective timestamp')
    except (ValidationError, ValueError, KeyError, TypeError) as exc:
        return Resolution('INVALID', component, reason=str(exc))
    if at < start:
        return Resolution('MISSING', component, reason='Version is not yet effective')
    if end and at >= end:
        return Resolution('EXPIRED', component)
    return Resolution('ACTIVE', component, config)


def require_operation(operation, case):
    results = [resolve(c, case) for c in dependencies(operation)]
    missing = [r for r in results if r.status != 'ACTIVE']
    if missing:
        raise PolicyHold(missing)
    return results


def role_policy(actor, case, role):
    result = resolve('D05.role_principal_assignments', case)
    if result.status != 'ACTIVE':
        raise PolicyHold([result])
    from .role_assignments import assert_assigned
    assert_assigned(actor,case,reference_values(result.configuration),role)
    return result.configuration


@transaction.atomic
def register_reference(actor, case_id, ref, schema_ref, content, evidence_id):
    case = lock_case(actor,case_id,'policy.configure')
    for field, value in (('ref', ref), ('schema_ref', schema_ref)):
        limit = RegisteredReference._meta.get_field(field).max_length
        if not isinstance(value, str) or len(value) > limit:
            raise ValidationError(f'{field} must be a string of at most {limit} characters.')
    from .role_assignments import SCHEMAS, principal_id
    if schema_ref in SCHEMAS:
        if not isinstance(content, dict):
            raise ValidationError('Supply a role assignment object.')
        content = dict(content, user_id=principal_id(content.get('user_id')))
    evidence = policy_decisions(case).filter(pk=evidence_id).first()
    if not evidence or not ref.strip() or not schema_ref.startswith('schema:'):
        raise ValidationError('Reference needs a schema identifier and this case owner-decision evidence')
    try:
        encoded = json.dumps(content,sort_keys=True,separators=(',',':'),allow_nan=False)
    except (TypeError,ValueError):
        raise ValidationError('Policy reference content must be finite JSON values')
    if len(encoded) > 32000:
        raise ValidationError('Reference content budget exceeded')
    revision = (RegisteredReference.objects.filter(case=case,ref=ref).order_by('-version').values_list('version',flat=True).first() or 0) + 1
    reference = RegisteredReference.objects.create(case=case,ref=ref,schema_ref=schema_ref,version=revision,
        content=content,sha256=hashlib.sha256(encoded.encode()).hexdigest(),evidence=evidence)
    event(actor,case,'policy.reference_registered',reference=reference.pk,ref=ref,version=revision,sha256=reference.sha256)
    return reference


def active_component(component,case,*,budget=None):
    result=resolve(component,case,budget=budget)
    if result.status!='ACTIVE':
        raise PolicyHold([result])
    return result.configuration


def reference_values(configuration, *, budget=None):
    if budget is not None and 'envelope' in configuration.get_deferred_fields():
        budget.load(configuration, 'envelope')
    value=configuration.envelope['value']
    refs = [reference_key(item) for item in (value if isinstance(value, list) else [value])]
    if isinstance(value, list):
        observed = _observed_list(configuration.case_id, value, budget)
        if observed is not None:
            from copy import deepcopy
            if any(ref not in observed for ref in value):
                raise RegisteredReference.DoesNotExist('A registered reference was not found.')
            return [deepcopy(observed[ref].content) for ref in value]
    records = RegisteredReference.objects.filter(case_id=configuration.case_id)
    if budget is None and len(refs) > 1:
        wanted = set(refs)
        found = {(r.ref, r.version): r.content
                 for r in records.filter(ref__in={ref for ref, _ in refs}).only('ref', 'version', 'content')}
        if not wanted <= set(found):
            raise RegisteredReference.DoesNotExist('A registered reference was not found.')
        return [found[pair] for pair in refs]
    if budget is not None:
        records = records.defer('content')
    values = []
    for ref, version in refs:
        if budget is None and is_observing():
            from copy import deepcopy
            record = observed_value(
                ('registered-ref', configuration.case_id, ref, version),
                lambda r=ref, v=version: records.filter(ref=r, version=v).first(),
            )
            if record is None:
                raise RegisteredReference.DoesNotExist('A registered reference was not found.')
            values.append(deepcopy(record.content))
        else:
            record = records.get(ref=ref, version=version)
            values.append(record.content if budget is None else budget.load(record, 'content'))
    return values


def _decision_matrix_actions(case, role):
    from apps.core.read_observation import observed_value

    matrix = observed_value(('d05-matrix', case.pk), lambda: active_component('D05.decision_action_matrix', case))
    rules = observed_value(('d05-matrix-values', case.pk), lambda: reference_values(matrix)[0].get('rules', []))
    actions = {action for row in rules if row['role'] == role for action in row['actions']}
    return matrix, actions


def assigned_decision_options(actor, case, role, actions):
    """Observe available decisions for one assigned role in the current request."""
    role_policy(actor, case, role)
    try:
        _, configured = _decision_matrix_actions(case, role)
    except (PermissionDenied, ValidationError):
        configured = set()
    return [action for action in actions if action == 'approve' or action in configured]


def decision_authority(actor,case,role,action='approve',delegated=False,delegation_context=None):
    pinned={}
    if type(delegated) is not bool:raise ValidationError('Delegated authority mode must be boolean')
    if delegation_context is not None and not isinstance(delegation_context,dict):raise ValidationError('Typed delegation context required')
    if delegation_context is not None and not delegated:raise ValidationError('Scoped delegation requires explicit delegated mode')
    from apps.core.read_observation import observed_check, observed_value
    # Inside one read these lookups are asked once, not once per role and verdict (9 Dec: a change page needed 1,321 queries).
    assignment=observed_value(('d05-assignment',case.pk),lambda:active_component('D05.role_principal_assignments',case))
    pinned[assignment.component]=assignment.pk
    if not delegated:
        from .role_assignments import assert_assigned
        values=observed_value(('d05-assignment-values',case.pk),lambda:reference_values(assignment))
        observed_check(('d05-assigned',actor.pk,case.pk,role),lambda:assert_assigned(actor,case,values,role))
    else:
        delegation=active_component('D05.delegation_rules',case)
        now=timezone.now()
        matches=[r for r in reference_values(delegation) if r['delegate_id']==actor.pk and r['role']==role and
            datetime.fromisoformat(r['valid_from'])<=now<datetime.fromisoformat(r['valid_until'])]
        if delegation_context is None:matches=[r for r in matches if 'decision_scope' not in r]
        else:
            from .delegation_validators import invoice_scope_status
            if delegation_context.get('case_ref')!=str(case.pk):raise ValidationError('Delegation context must match the exact current case')
            scoped=[]
            for record in matches:
                status=invoice_scope_status(record,delegation_context)
                if status=='UNCONFIGURED':raise ValidationError('Invoice delegation scope needs configured actions, currency and amount limit')
                if status=='MATCH':scoped.append(record)
            matches=scoped
        assigned=reference_values(assignment)
        from django.contrib.auth import get_user_model
        from .delegation_validators import assert_delegate_eligible
        valid=False;qualification_errors=[];qualified=[]
        for record in matches:
            if not any(v['role']==role and v['user_id']==record['principal_id'] for v in assigned):continue
            principal=get_user_model().objects.filter(pk=record['principal_id'],is_active=True).first()
            if principal is None:continue
            try:
                role_policy(principal,case,role)
                assert_delegate_eligible(actor,case,record,assigned)
            except (ValidationError,PermissionDenied) as exc:
                qualification_errors.append(exc);continue
            valid=True;qualified.append(record)
            if delegation_context is None:break
        if not valid:
            if qualification_errors:raise qualification_errors[0]
            raise PermissionDenied('No current delegated authority for this person and role')
        pinned[delegation.component]=delegation.pk
        if delegation_context is not None:
            if len(qualified)!=1:raise ValidationError('Conflicting current invoice delegations require owner review')
            record=qualified[0]
            pinned['invoice_delegation']={'principal_id':record['principal_id'],'delegate_id':record['delegate_id'],
                'rule_sha256':hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
                'scope_sha256':hashlib.sha256(json.dumps(record['decision_scope'],sort_keys=True,separators=(',',':')).encode()).hexdigest(),
                'scope_checks':{'project':'matched','decision':'matched','action':'matched','currency':'matched','amount':'within_configured_limit'}}
    if action!='approve':
        matrix,configured=_decision_matrix_actions(case,role)
        if action not in configured:
            raise PermissionDenied('Decision action is not granted by configured authority')
        pinned[matrix.component]=matrix.pk
    return pinned

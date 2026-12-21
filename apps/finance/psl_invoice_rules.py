"""PSL's invoice rules as versioned settings (design engineer, 14 Dec 2026, on PSL's behalf).

Production had no invoice policy at all, so the invoice line held at every step that reads one. PSL's rules, given on
14 Dec 2026, map onto the existing typed components below; nothing here adds a business rule PSL did not give, and every
person is a role (Who does what names the people). Where a component needs a value PSL has not given, the platform's
engineering default is used and labelled as one (attempt limits, leases, two decimal places for naira and kobo), or the
dependent step stays held with "PSL to confirm" (overpayments, cash reversals, merging two invoice identities).

`apply_rules(tenant, synthetic)` puts the rules in force through the same versioned, audited policy services the Setup
screens use (registered reference, save draft, validated, active), by the organisation's set-up account on a recorded
policy decision: on the home workspace and as the organisation's rule (so new projects copy it,
apps/policy/organisation_rules.py), then on every existing project. A project already running the same value is left as
it is; a different value already in force is refused unless `replace` is given. `dry_run` validates everything inside
the transaction and rolls it back.

The invoice line's owners (F30) are left empty in the setting and resolved by role at each run: the project's Finance
(the Finance Lead, through Who does what), as the execution settings do (apps/policy/execution_settings.py).
"""
import uuid
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Audit, Case
from apps.core.services import add_evidence, event

DECIDED = 'PSL\'s invoice rules (design engineer, 14 Dec 2026, on PSL\'s behalf)'
IN_FORCE = 'policy.psl_invoice_rules_in_force'
COPIED = 'policy.organisation_rule_copied'
FINANCE = 'Finance'          # the Finance Lead's role in Who does what (apps/policy/role_sync.STAFF_ROLES)
MATRIX = 'D05.decision_action_matrix'
NAMESPACE = 'D08.obligation_namespace'
RESPONSIBILITY = 'OPS.factory_finance_responsibility'
RECEIPT_SOURCE = 'recorded-by-finance'
REVIEWED = ('invoice', 'invoice_correction')
MATRIX_SCHEMAS = [f'schema:psl/decision-actions/v{n}' for n in range(1, 9)]
MATRIX_MINIMUM = 'schema:psl/decision-actions/v6'
# The set-up account receives each issued invoice into PSL Factory's internal register (D08 adapter recipient).
RECEIVE = 'finance.invoice.receive'


def _digest(value):
    from .billing import digest

    return digest(value)


def matrix_entries():
    """Rule 1: the Finance Lead (role Finance) approves, returns or rejects invoices and their corrections, including ones
    she prepared or asked for herself (design engineer decided 14 Dec 2026, on PSL's behalf)."""
    return [{'purpose': purpose, 'role': FINANCE, 'actions': ['approve', 'return', 'reject'], 'allow_preparer_review': True}
            for purpose in REVIEWED]


def values(case, recipient_id):
    """{component: value} of PSL's rules for this organisation (the matrix is merged per project, see `wanted`)."""
    return {
        # Rules 1-3: issued by Finance into PSL Factory's own register; the signed stage amount is the payable amount.
        'D08.adapter_contract_ref': {'implementation': 'internal_invoice_register_v1', 'recipient_id': recipient_id,
                                     'require_due_date': True, 'allow_partial_usage': False, 'issuer_roles': [FINANCE],
                                     'payable_basis': 'gross_including_tax'},
        # Rule 3: one invoice per signed stage; a correction voids it whole (engineering defaults: 3 attempts, 30 s lease).
        'D08.duplicate_correction_rules': {'implementation': 'single_obligation_v1', 'on_unknown': 'reconcile_first',
                                           'max_attempts': 3, 'lease_seconds': 30, 'cancellation': 'sticky_before_effect',
                                           'correction': {'implementation': 'canonical_adjustments_v1', 'allowed_kinds': ['void'],
                                                          'decimal_places': 2, 'credit_allocation_conflict': 'hold',
                                                          'void_allocations': 'hold', 'void_amount': 'current_adjusted_face',
                                                          'void_terminal': True}},
        # Rule 3: one series across all clients. The key is the signed SOW's billing record and stage
        # (apps/finance/invoice_identity.py). Merging two identities stays held: PSL to confirm who may.
        NAMESPACE: {'implementation': 'explicit_obligation_identity_v1', 'namespace': f'{case.tenant}-signed-sow-stages',
                    'key_contract': {'reference': 'psl-signed-sow-stage', 'version': 1,
                                     'sha256': _digest({'key': 'sow:<billing record>:stage:<position>[:replaces:<issued invoice>]'})},
                    'history_scope': {'reference': 'psl-invoices-from-14-dec-2026', 'version': 1,
                                      'sha256': _digest({'scope': 'invoices issued in PSL Factory from 14 Dec 2026'}),
                                      'coverage': 'unresolved'},
                    'resolver_role': FINANCE, 'resolver_ids': [recipient_id], 'legacy_mode': 'explicit_reconciliation_only'},
        # Rule 4: Finance records payments itself, with or without proof; the person recording also confirms it and picks
        # the invoice it pays. Payments are in the signed SOW's currency (naira, kobo).
        'D14.receipt_verification_source_ref': {'source': RECEIPT_SOURCE, 'implementation': 'supplied_statement_v1',
                                                'currency': 'NGN', 'amount_basis': 'gross_including_tax', 'decimal_places': 2,
                                                'require_independent_evidence': False},
        'D14.recorder_authority_ref': {'roles': [FINANCE], 'allow_reporter_verify': True},
        'D14.allocation_rule_ref': {'implementation': 'explicit_human_v1', 'roles': [FINANCE], 'allow_reassignment': False,
                                    'allow_verifier_allocation': True, 'overdue_definition': 'due_date_before_as_of',
                                    'decimal_places': 2},
        # Rule 3: a correction voids the original (on a void note) before the replacement is issued.
        'D14.adjustment_correction_rule_refs': [{'target': 'invoice_void', 'implementation': 'canonical_adjustment_v1',
                                                 'roles': [FINANCE], 'require_distinct_preparer': False}],
        'D14.legal_document_requirements': [{'target': 'invoice_void', 'evidence_kind': 'invoice_void_note',
                                             'reason_required': True}],
        # Rule 5: Finance owns the invoice line from the completed milestone; owners resolved by role at each run.
        RESPONSIBILITY: {'definition': 'pmo-finance/v1', 'process_id': 'F30', 'activity': 'ACT10',
                         'method': 'native_finance_single_review/v1', 'process_owner_id': None, 'activity_owner_id': None,
                         'policy_owner_id': None, 'governance_resolver_id': None},
    }


COMPONENTS = (MATRIX, 'D08.adapter_contract_ref', 'D08.duplicate_correction_rules', NAMESPACE,
              'D14.receipt_verification_source_ref', 'D14.recorder_authority_ref', 'D14.allocation_rule_ref',
              'D14.adjustment_correction_rule_refs', 'D14.legal_document_requirements', RESPONSIBILITY)


# -- what is in force ----------------------------------------------------------------------------------------------------

def _active(component, case):
    from apps.policy.services import resolve

    result = resolve(component, case)
    return result.configuration if result.status == 'ACTIVE' else None


def _content(config):
    from apps.policy.scopes import values as scoped_values

    found = scoped_values(config)
    return found if isinstance(config.envelope['value'], list) else found[0]


def _matrix_record(config):
    from apps.policy.models import RegisteredReference

    value = config.envelope['value']
    return RegisteredReference.objects.get(case_id=config.case_id, ref=value['artifact_ref'], version=value['artifact_version'])


def wanted_matrix(current):
    """(content, schema) of the matrix in force with only its invoice and invoice-correction review entries set."""
    content, schema = {}, MATRIX_MINIMUM
    if current is not None:
        record = _matrix_record(current)
        content, schema = dict(record.content), record.schema_ref
        if MATRIX_SCHEMAS.index(schema) < MATRIX_SCHEMAS.index(MATRIX_MINIMUM):
            schema = MATRIX_MINIMUM
    kept = [entry for entry in content.get('finance', []) if entry.get('purpose') not in REVIEWED]
    content['finance'] = kept + matrix_entries()
    return content, schema


def _linked(config, source):
    from apps.policy.models import ScopeApplication

    return source is not None and ScopeApplication.objects.filter(configuration=config, source=source).exists()


def compare(case, component, wanted, source=None):
    """'set' (nothing in force), 'same' or 'differs' (another value is in force), for one project and component."""
    current = _active(component, case)
    if current is None:
        return 'set'
    if component == MATRIX:
        ours = {entry['purpose']: entry for entry in matrix_entries()}
        theirs = [e for e in _matrix_record(current).content.get('finance', []) if e.get('purpose') in REVIEWED]
        if any(entry != ours[entry['purpose']] for entry in theirs):
            return 'differs'
        return 'same' if len(theirs) == len(ours) else 'set'
    if component == NAMESPACE:
        return 'same' if _content(current) == wanted and _linked(current, source) else 'differs'
    return 'same' if _content(current) == wanted else 'differs'


def summary(component, wanted):
    """One plain line for the command's listing."""
    if component == MATRIX:
        return ('Finance Lead (role Finance) approves, returns or rejects invoices and corrections, her own too (design '
                'engineer decided 14 Dec 2026)')
    if component == RESPONSIBILITY:
        return 'invoice line owners: the project\'s Finance Lead, by role at each run'
    return ', '.join(f'{k}={v}' for k, v in (wanted.items() if isinstance(wanted, dict) else
                                             [('records', len(wanted))]) if k != 'sha256')


# -- putting them in force -----------------------------------------------------------------------------------------------

def _grant_receive(applier, case):
    """The set-up account receives issued invoices into the internal register on this project (recorded access change)."""
    from apps.identity.intake import AccessChange, current
    from apps.identity.models import Grant

    if Grant.objects.filter(case=case, user=applier, action=RECEIVE, active=True).exists():
        return
    authority = current(applier, case.tenant, 'manage_access')
    if RECEIVE not in authority.value['allowed_actions']:
        raise PermissionDenied(f'The organisation set-up account lacks authority to grant {RECEIVE}.')
    Grant.objects.update_or_create(case=case, user=applier, action=RECEIVE, defaults={'active': True})
    AccessChange.objects.create(case=case, subject=applier, action=RECEIVE, enabled=True, authority=authority, actor=applier,
                                reason='PSL invoice rules: the set-up account keeps the internal invoice register')


def grant_register(applier, case, config):
    """Before an organisation copy of the adapter rule: the set-up account receives issued invoices here when it is the
    register the rule names (a project's copy is checked against that grant)."""
    if _content(config).get('recipient_id') == applier.pk:
        _grant_receive(applier, case)


def _envelope(case, component, value, decision):
    from apps.policy.registry import components

    return {'slot_id': component.split('.')[0], 'component_id': component,
            'component_schema_ref': components()[component]['schema_ref'], 'schema_version': '1', 'policy_revision': 1,
            'lifecycle': 'draft', 'subject_scope': {'kind': 'project', 'ref': str(case.pk)},
            'effective_from': (timezone.now() - timedelta(seconds=1)).isoformat(), 'effective_until': None,
            'evidence_refs': [f'evidence:{decision.pk}'], 'human_decision_ref': f'evidence:{decision.pk}',
            'implementation_id': 'psl.reference-validation', 'implementation_version': '1',
            'reviewed_implementation_ref': 'code:apps/policy/services.py#reference-validation-v1',
            'fixture_scope': 'synthetic_test' if case.synthetic else 'operational', 'value': value}


def draft(applier, case, component, wanted, decision):
    """A draft version of one component on this workspace (not yet validated)."""
    from apps.policy.finance_drafts import draft_finance_policy
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import register_reference, save_draft

    if component == MATRIX:
        content, schema = wanted_matrix(_active(MATRIX, case))
        record = register_reference(applier, case.pk, f'psl-invoice-rules:{uuid.uuid4()}', schema, content, decision.pk)
        return save_draft(applier, case.pk, _envelope(case, component, {
            'artifact_ref': record.ref, 'artifact_version': record.version, 'sha256': record.sha256,
            'schema_ref': record.schema_ref}, decision))
    if component == RESPONSIBILITY:
        return draft_operator_policy(applier, case.pk, component, wanted, decision.pk, timezone.now() - timedelta(seconds=1))
    return draft_finance_policy(applier, case.pk, component, wanted, decision.pk, timezone.now() - timedelta(seconds=1))


def _in_force(applier, case, config):
    from apps.policy.services import transition

    transition(applier, config.pk, 'validated')
    transition(applier, config.pk, 'active')
    event(applier, case, IN_FORCE, configuration=config.pk, component=config.component)
    return config


def _share(applier, home, component, wanted, decision):
    """The organisation's rule: a separate validated twin on the home registered as an active organisation source."""
    from apps.policy import scopes
    from apps.policy.services import transition

    twin = draft(applier, home, component, wanted, decision)
    transition(applier, twin.pk, 'validated')
    source = scopes.create(applier, twin.pk, 'organization', home.tenant, [])
    scopes.transition(applier, source.pk, 'validated')
    scopes.transition(applier, source.pk, 'active')
    return source


def _source(tenant, synthetic, component):
    from apps.policy.organisation_rules import active_sources

    return next((s for s in active_sources(tenant, synthetic, components=[component]) if s.configuration.component == component), None)


def _source_matches(source, component, wanted):
    if source is None:
        return False
    if component == MATRIX:
        entries = [e for e in _matrix_record(source.configuration).content.get('finance', []) if e.get('purpose') in REVIEWED]
        return sorted(entries, key=lambda e: e['purpose']) == matrix_entries()
    return _content(source.configuration) == wanted


def projects(rule_set):
    return [rule_set.home] + list(Case.objects.filter(tenant=rule_set.tenant, synthetic=rule_set.synthetic, kind='project')
                                  .exclude(pk=rule_set.home_id).order_by('created_at', 'pk'))


def apply_rules(tenant, synthetic=False, *, replace=False, dry_run=False):
    """Put PSL's invoice rules in force for the organisation. Returns rows (place, component, outcome, summary), where
    outcome is set, same, replaced or refused (another value is in force; give replace to change it)."""
    from apps.policy import organisation_rules, scopes

    rule_set = organisation_rules.current_set(tenant, synthetic)
    if rule_set is None:
        raise ValidationError(f'"{tenant}" ({"demo" if synthetic else "operational"}) has no home workspace for organisation '
                              'rules; nothing was changed.')
    rows = []
    with transaction.atomic():
        home, applier = rule_set.home, rule_set.applier
        wanted = values(home, applier.pk)
        for case in projects(rule_set):
            organisation_rules._grant(applier, case)
            _grant_receive(applier, case)
        decision = add_evidence(applier, home.pk, 'policy_decision',
                                f'{DECIDED}: the Finance Lead approves invoices and corrections, including ones she prepared '
                                'or asked for herself (design engineer decided 14 Dec 2026); invoices are sent by '
                                'email from PSL Factory or by hand and recorded; numbers PSL-INV-<year>-<running number>, assigned on issue, never '
                                'reused, a correction voids the original and takes a new number naming it; Finance records '
                                'payments, part payments allowed; Finance owns the invoice line from the completed billing '
                                'milestone; no tax. Roles only; no person is named.', f'psl-invoice-rules:{tenant}')
        # The organisation's rules first (new projects copy them), then each workspace's own version.
        for component in COMPONENTS:
            source = _source(tenant, synthetic, component)
            outcome = ('same' if _source_matches(source, component, wanted.get(component)) else 'set' if source is None
                       else 'replaced' if replace else 'refused')
            if outcome in ('set', 'replaced'):
                _share(applier, home, component, wanted.get(component), decision)
            rows.append(('the organisation (new projects)', component, outcome, summary(component, wanted.get(component))))
        sources = {component: _source(tenant, synthetic, component) for component in COMPONENTS}
        shared = _source_matches(sources[NAMESPACE], NAMESPACE, wanted[NAMESPACE])
        for case in projects(rule_set):
            place = 'the home workspace' if case.pk == home.pk else case.title
            proof = decision if case.pk == home.pk else None
            for component in COMPONENTS:
                state = compare(case, component, wanted.get(component), sources[NAMESPACE])
                outcome = state
                if state == 'differs':
                    outcome = 'replaced' if replace else 'refused'
                if component == NAMESPACE and outcome != 'same' and not shared:
                    outcome = 'refused'      # the organisation keeps another identity rule; a project only links to it
                if outcome in ('set', 'replaced'):
                    if proof is None:
                        case.refresh_from_db(fields=['revision'])
                        proof = add_evidence(applier, case.pk, 'policy_decision', f'{DECIDED}, applied to this project by the '
                                             'organisation set-up account.', f'psl-invoice-rules:{tenant}')
                    # A project running the organisation's matrix (a copy, not its own) takes the organisation's new
                    # version, so later organisation changes still reach it (pre-sale catch-up, 6 Dec 2026).
                    follows = (component == MATRIX and case.pk != home.pk and _active(MATRIX, case) is not None
                               and not organisation_rules._drafted(case, MATRIX)
                               and _source_matches(sources[MATRIX], MATRIX, None))
                    if follows:
                        organisation_rules.copy(applier, sources[MATRIX], case, proof)
                    elif component == NAMESPACE:
                        _in_force(applier, case, scopes.apply(applier, sources[NAMESPACE].pk, case.pk, proof.pk, []))
                    else:
                        _in_force(applier, case, draft(applier, case, component, wanted.get(component), proof))
                rows.append((place, component, outcome, summary(component, wanted.get(component))))
        event(applier, home, 'policy.psl_invoice_rules_applied', dry_run=dry_run, replace=replace,
              outcomes=[[place, component, outcome] for place, component, outcome, _ in rows])
        if dry_run:
            transaction.set_rollback(True)
    return rows


# -- reading them at run time --------------------------------------------------------------------------------------------

def psl_setting(config):
    """Whether this configuration was put in force from PSL's rules (here, or as a copy of the organisation's rule)."""
    return Audit.objects.filter(case_id=config.case_id, action__in=(IN_FORCE, COPIED), data__configuration=config.pk,
                                data__component=config.component).exists()


def owners(case, config, value):
    """Rule 5: the invoice line's empty owners in PSL's setting are the project's Finance Lead, by role, at each run."""
    from apps.policy.execution_settings import RoleMissing, holder
    from apps.policy.factory_routing_validators import OWNERS

    if all(value[name] is not None for name in OWNERS) or not psl_setting(config):
        return value
    try:
        lead = holder(case, FINANCE)
    except RoleMissing:
        return value
    return dict(value, **{name: lead for name in OWNERS if value[name] is None})

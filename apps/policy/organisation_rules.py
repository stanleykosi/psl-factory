"""Organisation-wide rules (3 Dec 2026): set once on the home workspace, copied into every new project.

A rule becomes an organisation rule through the existing scoped-source lifecycle (`scopes.create` with kind
"organization", then validated and active): nothing here weakens that. When a project is created, `apply_to_new_project`
copies each currently ACTIVE organisation rule of the same organisation and classification into it as an independent
copy (not a linked scope application, which would turn invalid when the organisation rule changes), and switches it on. The copy is the project's own rule from then on (a project overrides it with a
newer version of its own); changing the organisation rule later affects projects created afterwards only.

The organisation's set-up account does the copying. It receives exactly the rule actions it needs on the new project,
recorded as access changes, because the platform re-checks at every use that the account that applied a rule may still
configure it. Rules that need project-specific values (a source with binding paths) are not copied; they are listed as
needing the project's own values.

Projects that existed before a rule was set (4 Dec 2026) get the current organisation version through
`apply_to_existing_projects` (Setup's "Use for every project", or `manage.py apply_organisation_rules --tenant <key>`),
only where the project never had a version of that rule in force.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Case
from apps.core.services import add_evidence, event

from .models import OrganisationRuleSet, ScopeVersion
from . import scopes

# `costing.read` lets the costing rule's studio link be drafted on the project (read only).
# `document.template` loads PSL's SOW template (PSL's Scope of Work layout, 5 Dec 2026) on the new project.
APPLIER_ACTIONS = ('case.read', 'evidence.add', 'policy.read', 'policy.configure', 'policy.activate', 'costing.read',
                   'document.template')


def current_set(tenant, synthetic):
    return OrganisationRuleSet.objects.filter(tenant=tenant, synthetic=synthetic).select_related(
        'home', 'applier').order_by('-pk').first()


@transaction.atomic
def register(actor, home, applier):
    """Name the home workspace and the account that applies organisation rules (organisation start only)."""
    if home.kind != 'project':
        raise ValidationError('The organisation home must be a project workspace.')
    row = OrganisationRuleSet.objects.create(tenant=home.tenant, synthetic=home.synthetic, home=home, applier=applier,
                                             actor=actor)
    event(actor, home, 'policy.organisation_rules_registered', rule_set=row.pk, applier=applier.pk)
    return row


def active_sources(tenant, synthetic):
    """The current head of each organisation rule of this organisation and classification, when ACTIVE."""
    heads = {}
    rows = ScopeVersion.objects.filter(kind='organization', ref=tenant, configuration__case__tenant=tenant,
                                       configuration__case__synthetic=synthetic).select_related(
        'configuration__case').order_by('configuration__component', '-revision')
    for source in rows:
        key = (source.configuration.case_id, source.configuration.component)
        if key not in heads and scopes.state(source) in ('active', 'revoked'):
            heads[key] = source
    return [source for source in heads.values() if scopes.source_health(source) == 'ACTIVE']


def _grant(applier, case):
    from apps.identity.intake import AccessChange, current
    from apps.identity.models import Grant

    # Recorded under the set-up account's own current authority (the database guard requires the actor's own).
    authority = current(applier, case.tenant, 'manage_access')

    for action in APPLIER_ACTIONS:
        if not Grant.objects.filter(case=case, user=applier, action=action, active=True).exists():
            if action not in authority.value['allowed_actions']:
                raise PermissionDenied(f'The organisation set-up account lacks authority to grant {action}.')
            Grant.objects.create(case=case, user=applier, action=action)
            AccessChange.objects.create(case=case, subject=applier, action=action, enabled=True, authority=authority,
                                        actor=applier, reason='Organisation rules: the set-up account applies them')


def copy(applier, source, case, decision):
    """An independent copy of the organisation rule as the project's own active rule.

    Not a linked scope application: a linked copy turns invalid when the organisation rule changes, which would stop the
    lines of every running project. The project keeps the version it started with; the event records where it came from.
    """
    import uuid

    from .costing_validators import COMPONENT as COSTING
    from .models import RegisteredReference
    from .services import register_reference, save_draft, transition

    original = source.configuration
    if original.component == COSTING:
        # The costing rule, its price check and their reviews live on the home workspace; a project pins the
        # organisation's reviewed calculator through the existing studio link instead of copying record ids.
        from django.utils import timezone

        from apps.pmo.costing_studio import draft_application

        config = draft_application(applier, case.pk, source.pk, decision.pk, timezone.now())
        transition(applier, config.pk, 'validated')
        transition(applier, config.pk, 'active')
        event(applier, case, 'policy.organisation_rule_copied', configuration=config.pk, component=original.component,
              source=source.pk, source_revision=source.revision, source_configuration=original.pk)
        return config
    envelope = dict(original.envelope, subject_scope={'kind': 'project', 'ref': str(case.pk)},
                    evidence_refs=[f'evidence:{decision.pk}'], human_decision_ref=f'evidence:{decision.pk}')
    if original.component != 'D04.iana_timezone':
        value = original.envelope['value']
        refs = [value] if isinstance(value, (dict, str)) else value
        local = []
        for item in refs:
            ref, version = (item['artifact_ref'], item['artifact_version']) if isinstance(item, dict) else (item, 1)
            record = RegisteredReference.objects.get(case=original.case, ref=ref, version=version)
            local.append(register_reference(applier, case.pk, f'organisation:{uuid.uuid4()}', record.schema_ref,
                                            record.content, decision.pk))
        if isinstance(value, dict):
            envelope['value'] = dict(value, artifact_ref=local[0].ref, artifact_version=local[0].version,
                                     sha256=local[0].sha256)
        else:
            envelope['value'] = [r.ref for r in local] if isinstance(value, list) else local[0].ref
    config = save_draft(applier, case.pk, envelope)
    transition(applier, config.pk, 'validated')
    transition(applier, config.pk, 'active')
    event(applier, case, 'policy.organisation_rule_copied', configuration=config.pk, component=original.component,
          source=source.pk, source_revision=source.revision, source_configuration=original.pk)
    return config


def apply_to_new_project(case, authority=None):
    """Copy the organisation's active rules into a just-created project; returns (applied, needing_values)."""
    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None or case.kind != 'project' or case.pk == rule_set.home_id:
        return [], []
    sources = active_sources(case.tenant, case.synthetic)
    if not sources:
        return [], []
    return _apply(rule_set, case, sources, 'Organisation rules applied when this project was created')


def _apply(rule_set, case, sources, reason):
    applier = rule_set.applier
    _grant(applier, case)
    case.refresh_from_db(fields=['revision'])
    names = ', '.join(sorted(f'{s.configuration.component} v{s.revision}' for s in sources))
    decision = add_evidence(applier, case.pk, 'policy_decision', f'{reason}: {names}.',
                            f'organisation-rules:{case.tenant}')
    applied, needing = [], []
    for source in sorted(sources, key=lambda s: s.configuration.component):
        if source.binding_paths:
            needing.append(source.configuration.component)
            continue
        config = copy(applier, source, case, decision)
        applied.append(config)
    event(applier, case, 'policy.organisation_rules_applied', applied=[c.pk for c in applied], needing_values=needing)
    return applied, needing


def has_own(case, component):
    """Whether the project has ever had a version of this rule in force (its own, or an earlier organisation copy)."""
    from .models import PolicyState

    return PolicyState.objects.filter(configuration__case=case, configuration__component=component,
                                      state='active').exists()


def apply_to_existing_projects(tenant, synthetic, components=None, requested_by=None):
    """Give projects created before an organisation rule existed the current organisation version (4 Dec 2026).

    Only where a project has never had a version of that rule in force: a project's own rule, or the version it started
    with, is never replaced. Runs through the same copy as a new project, by the organisation's set-up account. Each
    project is applied on its own; a project the copy refuses is reported and left as it was.
    Returns a list of (case, applied components, components needing project values, refusal or None).
    """
    rule_set = current_set(tenant, synthetic)
    if rule_set is None:
        raise ValidationError('This organisation has no home workspace for organisation rules.')
    sources = [s for s in active_sources(tenant, synthetic)
               if components is None or s.configuration.component in components]
    results = []
    if not sources:
        return results
    projects = Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').exclude(
        pk=rule_set.home_id).order_by('created_at', 'pk')
    for case in projects:
        missing = [s for s in sources if not has_own(case, s.configuration.component)]
        if not missing:
            continue
        try:
            with transaction.atomic():
                applied, needing = _apply(rule_set, case, missing, 'Organisation rules applied to this existing project')
                if requested_by is not None:
                    event(requested_by, case, 'policy.organisation_rules_requested', applied=[c.pk for c in applied])
        except (ValidationError, PermissionDenied) as exc:
            results.append((case, [], [], '; '.join(getattr(exc, 'messages', [str(exc)]))))
            continue
        results.append((case, [c.component for c in applied], needing, None))
    return results


def report(case):
    """For a project: which of its rules were copied from the organisation (component → organisation rule revision)."""
    from apps.core.models import Audit

    rows = Audit.objects.filter(case=case, action='policy.organisation_rule_copied').order_by('pk')
    return {row.data['component']: row.data['source_revision'] for row in rows}


def load_sow_template(case):
    """PSL's SOW template (PSL's Scope of Work layout, version 1) on a project of an organisation with a set-up account.

    Loaded by the set-up account, as the organisation rules are. Returns the template, or None when there is no
    organisation set-up, the workspace is not a project or the template is already there.
    """
    from apps.pmo.sow_document import load_template

    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None or case.kind != 'project' or case.pk == rule_set.home_id:
        return None
    _grant(rule_set.applier, case)
    template = load_template(rule_set.applier, case)
    if template is not None:
        event(rule_set.applier, case, 'organisation.sow_template_loaded', template=template.pk)
    return template


def load_sow_template_safely(case):
    """As load_sow_template, for project creation: a set-up problem never stops the project being created."""
    try:
        with transaction.atomic():
            return load_sow_template(case)
    except (ValidationError, PermissionDenied):
        return None


def load_sow_templates(tenant, synthetic):
    """PSL's SOW template on every existing project of the organisation that lacks it: [(case, loaded or refusal)]."""
    if current_set(tenant, synthetic) is None:
        return []
    out = []
    for case in Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').order_by('created_at', 'pk'):
        try:
            with transaction.atomic():
                template = load_sow_template(case)
        except (ValidationError, PermissionDenied) as exc:
            out.append((case, '; '.join(getattr(exc, 'messages', [str(exc)]))))
            continue
        if template is not None:
            out.append((case, None))
    return out


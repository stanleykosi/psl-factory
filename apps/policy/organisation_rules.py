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
`apply_to_existing_projects` (putting a pre-sale version in force, Setup's catch-up "Use for every project", or `manage.py apply_organisation_rules --tenant <key>`),
only where the project never had a version of that rule in force (for components named in `refresh`, also where it only
ever had an earlier organisation copy: pre-sale decisions follow the organisation's version, 6 Dec 2026). The costing
rule refreshes the same way when the organisation puts a new version in use (Setup's "Use for the organisation", or
`manage.py follow_organisation_costing_rule --tenant <key> --apply`), except on a project that has priced work with its
rule (apps/pmo/costing_studio.priced): that project keeps its rule and figures.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import OuterRef, Subquery

from apps.core.models import Case
from apps.core.services import add_evidence, event

from .models import OrganisationRuleSet, PolicyState, ScopeState, ScopeVersion
from . import scopes

# `costing.read` lets the costing rule's studio link be drafted on the project (read only).
# `document.read` and `document.template` give the project the organisation's templates (5 Dec 2026).
APPLIER_ACTIONS = ('case.read', 'evidence.add', 'policy.read', 'policy.configure', 'policy.activate', 'costing.read',
                   'document.read', 'document.template')


def current_set(tenant, synthetic):
    from apps.core.read_observation import observed_value
    return observed_value(
        ('org-rule-set', tenant, bool(synthetic)),
        lambda: OrganisationRuleSet.objects.filter(tenant=tenant, synthetic=synthetic).select_related(
            'home', 'applier').order_by('-pk').first(),
    )


@transaction.atomic
def register(actor, home, applier):
    """Name the home workspace and the account that applies organisation rules (organisation start only)."""
    previous = current_set(home.tenant, home.synthetic)
    if previous:
        # Serialize a home change with rollouts using the previous registration.
        Case.objects.select_for_update().get(pk=previous.home_id)
    if home.kind != 'project':
        raise ValidationError('The organisation home must be a project workspace.')
    row = OrganisationRuleSet.objects.create(tenant=home.tenant, synthetic=home.synthetic, home=home, applier=applier,
                                             actor=actor)
    event(actor, home, 'policy.organisation_rules_registered', rule_set=row.pk, applier=applier.pk)
    return row


def active_sources(tenant, synthetic, *, components=None, require_healthy=False):
    """The current head of each organisation rule of this organisation and classification, when ACTIVE."""
    from apps.core.read_observation import is_observing, observed_value
    from .models import RegisteredReference

    rule_set = current_set(tenant, synthetic)
    if rule_set is None:
        return []
    heads = {}
    active = set()
    latest = ScopeState.objects.filter(source_id=OuterRef('pk')).order_by('-pk').values('state')[:1]
    cfg_latest = PolicyState.objects.filter(configuration_id=OuterRef('configuration_id')).order_by('-pk').values('state')[:1]
    rows = ScopeVersion.objects.filter(kind='organization', ref=tenant, configuration__case_id=rule_set.home_id,
                                       configuration__case__tenant=tenant,
                                       configuration__case__synthetic=synthetic)
    if components is not None:
        rows = rows.filter(configuration__component__in=components)
    rows = rows.select_related('configuration__case').annotate(
        latest_state=Subquery(latest), config_state=Subquery(cfg_latest),
    ).order_by('configuration__component', '-revision')
    for source in rows:
        key = source.configuration.component
        if source.latest_state == 'active':
            if key in active:
                raise ValidationError('Conflicting active organisation sources require review.')
            active.add(key)
        if key not in heads and source.latest_state in ('active', 'revoked', 'superseded'):
            heads[key] = source
    candidates = [s for s in heads.values() if s.latest_state == 'active']
    if require_healthy and len(candidates) != len(heads):
        raise ValidationError('An organisation rule was withdrawn. Review it before installing a replacement.')
    if not candidates:
        return []
    activated_by_source = {}
    for row in ScopeState.objects.filter(source_id__in=[s.pk for s in candidates], state='active').select_related('actor').order_by('-pk'):
        activated_by_source.setdefault(row.source_id, row)
    if is_observing() and len(candidates) > 1:
        by_case = {}
        for s in candidates:
            val = s.configuration.envelope.get('value')
            if isinstance(val, dict) and 'artifact_ref' in val:
                by_case.setdefault(s.configuration.case_id, set()).add(val['artifact_ref'])
        for cid, refs in by_case.items():
            for ref_row in RegisteredReference.objects.filter(case_id=cid, ref__in=refs):
                observed_value(('registered-ref', cid, ref_row.ref, ref_row.version), lambda r=ref_row: r)
    healthy = [
        source for source in candidates
        if scopes.source_health(
            source,
            prefetched={
                'state': source.latest_state,
                'head_pk': source.pk,
                'activated': activated_by_source.get(source.pk),
                'config_state': source.config_state,
            },
        ) == 'ACTIVE'
    ]
    if require_healthy and len(healthy) != len(candidates):
        raise ValidationError('An organisation rule is unavailable. Review it before installing a replacement.')
    return healthy


def _grant(applier, case):
    from apps.identity.intake import AccessChange, current
    from apps.identity.models import Grant

    # Recorded under the set-up account's own current authority (the database guard requires the actor's own).
    authority = current(applier, case.tenant, 'manage_access')

    for action in APPLIER_ACTIONS:
        if not Grant.objects.filter(case=case, user=applier, action=action, active=True).exists():
            if action not in authority.value['allowed_actions']:
                raise PermissionDenied(f'The organisation set-up account lacks authority to grant {action}.')
            Grant.objects.update_or_create(case=case, user=applier, action=action, defaults={'active': True})
            AccessChange.objects.create(case=case, subject=applier, action=action, enabled=True, authority=authority,
                                        actor=applier, reason='Organisation rules: the set-up account applies them')


def setup_account(case):
    """The organisation's set-up account, holding its rule actions on this workspace (7 Dec 2026: it switches the costing rule
    on when the PMO Lead or Finance who confirmed it asks; apps/core/factory_api/costing_setup.use)."""
    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None:
        raise ValidationError('This organisation has no home workspace for organisation rules.')
    _grant(rule_set.applier, case)
    return rule_set.applier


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
    if original.component == 'D08.obligation_namespace':
        # Invoice identity is one organisation-wide series (14 Dec 2026): every project links to the organisation's rule
        # (apps/finance/obligations.contract refuses an independent copy).
        config = scopes.apply(applier, source.pk, case.pk, decision.pk, [])
        transition(applier, config.pk, 'validated')
        transition(applier, config.pk, 'active')
        event(applier, case, 'policy.organisation_rule_copied', configuration=config.pk, component=original.component,
              source=source.pk, source_revision=source.revision, source_configuration=original.pk)
        return config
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
    if original.component == 'D08.adapter_contract_ref':
        # PSL's invoice rules (14 Dec 2026): the set-up account keeps the internal invoice register the copy names.
        from apps.finance.psl_invoice_rules import grant_register
        grant_register(applier, case, original)
    envelope = dict(original.envelope, subject_scope={'kind': 'project', 'ref': str(case.pk)},
                    evidence_refs=[f'evidence:{decision.pk}'], human_decision_ref=f'evidence:{decision.pk}')
    from .registry import PROJECT_USE_COMPONENTS
    if original.component != 'D04.iana_timezone' and original.component not in PROJECT_USE_COMPONENTS:
        value = original.envelope['value']
        refs = [value] if isinstance(value, (dict, str)) else value
        local = []
        for item in refs:
            ref, version = (item['artifact_ref'], item['artifact_version']) if isinstance(item, dict) else (item, 1)
            record = RegisteredReference.objects.get(case=original.case, ref=ref, version=version)
            content = record.content
            from . import forecast_method
            if original.component == forecast_method.COMPONENT:
                content = forecast_method.with_evidence(applier, case, content)
            local.append(register_reference(applier, case.pk, f'organisation:{uuid.uuid4()}', record.schema_ref,
                                            content, decision.pk))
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


def has_own(case, component, refresh=()):
    """Whether the project has ever had a version of this rule in force (its own, or an earlier organisation copy).

    For a component in `refresh` (6 Dec 2026), a version that was only an earlier organisation copy is not the project's
    own: the organisation's newer version replaces it. A version the project drafted itself is always kept, and so is
    the costing rule of a project that has priced work with it (apps/pmo/costing_studio.priced): its figures stay.
    """
    from .costing_validators import COMPONENT as COSTING
    from .models import PolicyState

    active = PolicyState.objects.filter(configuration__case=case, configuration__component=component, state='active')
    if component not in refresh:
        return active.exists()
    if _drafted(case, component):
        return True
    # A prior activation that no longer resolves is not an empty project.
    # In particular, a newer organisation copy must never undo a revocation.
    from .execution_settings import COMPONENTS
    if component in COMPONENTS and active.exists():
        from .services import resolve
        if resolve(component, case).status != 'ACTIVE':
            return True
    if component == COSTING and active.exists():
        from apps.pmo.costing_studio import priced
        return priced(case)
    return False


def apply_to_existing_projects(tenant, synthetic, components=None, requested_by=None, refresh=(), *,
                               expected_source=None, include_skipped=False, keep=None, follow=None):
    """Give projects created before an organisation rule existed the current organisation version (4 Dec 2026).

    Only where a project has never had a version of that rule in force: a project's own rule, or the version it started
    with, is never replaced. Runs through the same copy as a new project, by the organisation's set-up account. Each
    project is applied on its own; a project the copy refuses is reported and left as it was.
    Two hooks run inside each project's own transaction, after it is locked: `keep(case)` names components this run
    leaves as they are there; `follow(case)` runs after the copy, and a refusal from either undoes the project's copy.
    Returns a list of (case, applied components, components needing project values, refusal or None).
    """
    rule_set = current_set(tenant, synthetic)
    if rule_set is None:
        raise ValidationError('This organisation has no home workspace for organisation rules.')
    sources = [s for s in active_sources(tenant, synthetic)
               if components is None or s.configuration.component in components]
    if expected_source is not None and [s.pk for s in sources] != [expected_source]:
        raise ValidationError('Published rule changed or became unavailable before rollout. Review before retrying.')
    results = []
    if not sources:
        return results
    projects = Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').exclude(
        pk=rule_set.home_id).order_by('created_at', 'pk')
    for case in projects:
        try:
            with transaction.atomic():
                # Native costing takes the target project before its studio
                # owner. Publication must have committed before this loop.
                expected = case.revision
                projects_in_scope = Case.objects.select_for_update().filter(
                    tenant=tenant, synthetic=synthetic, kind='project')
                project = projects_in_scope.filter(pk=case.pk).first()
                if project is None or project.revision != expected:
                    raise ValidationError('Project changed during rollout. Review before retrying.')
                case = project
                if not projects_in_scope.filter(pk=rule_set.home_id).only('pk').first():
                    raise ValidationError('Organisation home changed during rollout.')
                current = current_set(tenant, synthetic)
                if current is None or current.pk != rule_set.pk:
                    raise ValidationError('Organisation home changed during rollout.')
                kept = keep(case) if keep is not None else ()
                missing = [s for s in sources if s.configuration.component not in kept
                           and not has_own(case, s.configuration.component, refresh) and not _holds(case, s)]
                if not missing:
                    if follow is not None:
                        follow(case)
                    if include_skipped:
                        results.append((case, [], [], None))
                    continue
                if any(s.configuration.case_id != current.home_id or scopes.source_health(s) != 'ACTIVE'
                       for s in missing):
                    raise ValidationError('Organisation rule changed during rollout. Review before retrying.')
                applied, needing = _apply(current, case, missing, _reason(case, missing))
                if follow is not None:
                    follow(case)
                if requested_by is not None:
                    event(requested_by, case, 'policy.organisation_rules_requested', applied=[c.pk for c in applied])
        except (ValidationError, PermissionDenied) as exc:
            results.append((case, [], [], '; '.join(getattr(exc, 'messages', [str(exc)]))))
            continue
        results.append((case, [c.component for c in applied], needing, None))
    return results


def _reason(case, sources):
    """The human decision the copy rests on: for a project following a newer organisation version, the organisation's
    own change (who put it in use, and when); otherwise the organisation's rules for an existing project."""
    from .models import PolicyState

    following = [s for s in sources if PolicyState.objects.filter(
        configuration__case=case, configuration__component=s.configuration.component, state='active').exists()]
    if not following:
        return 'Organisation rules applied to this existing project'
    changes = []
    for source in following:
        used = source.states.filter(state='active').select_related('actor').latest('pk')
        who = (used.actor.get_full_name() or used.actor.username).strip()
        changes.append(f'{source.configuration.component} v{source.revision} put in use for the organisation by {who} '
                       f'on {used.created_at:%d %b %Y}')
    from .costing_validators import COMPONENT as COSTING

    why = (' as it has not priced any work with the earlier one'
           if any(s.configuration.component == COSTING for s in following) else '')
    return 'The organisation changed its rule (' + '; '.join(changes) + '); this project follows the organisation’s ' \
           'version' + why


def costing_plan(tenant, synthetic):
    """What following the organisation's current costing rule would do to each project (6 Dec 2026), without changing
    anything: [(case, outcome)] where outcome is 'follows', 'keeps' (priced work stays on its rule), 'own' (the project's
    own rule) or 'current' (already on it). Projects with no costing rule at all are filled by `apply_to_existing_projects`
    and listed as 'follows'."""
    from apps.pmo.costing_studio import priced

    from .costing_validators import COMPONENT as COSTING

    rule_set = current_set(tenant, synthetic)
    if rule_set is None:
        raise ValidationError('This organisation has no home workspace for organisation rules.')
    source = next((s for s in active_sources(tenant, synthetic, components=[COSTING]) if s.configuration.component == COSTING), None)
    if source is None:
        return []
    out = []
    for case in Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').exclude(
            pk=rule_set.home_id).order_by('created_at', 'pk'):
        if _holds(case, source):
            out.append((case, 'current'))
        elif not has_own(case, COSTING, [COSTING]):
            out.append((case, 'follows'))
        else:
            out.append((case, 'keeps' if priced(case) and not _drafted(case, COSTING) else 'own'))
    return out


def _drafted(case, component):
    """Whether the project has switched on a version of this rule of its own (not an organisation copy)."""
    from apps.core.models import Audit

    from .models import PolicyState

    configurations = set(PolicyState.objects.filter(configuration__case=case, configuration__component=component,
                                                    state='active').values_list('configuration_id', flat=True))
    copies = {row.data.get('configuration') for row in Audit.objects.filter(
        case=case, action='policy.organisation_rule_copied', data__component=component)}
    return bool(configurations - copies)


def _holds(case, source):
    """Whether the project already runs this very organisation version (a copy of this source)."""
    from apps.core.models import Audit

    return Audit.objects.filter(case=case, action='policy.organisation_rule_copied', data__source=source.pk).exists()


def report(case):
    """For a project: which of its rules were copied from the organisation (component → organisation rule revision)."""
    from apps.core.models import Audit

    rows = Audit.objects.filter(case=case, action='policy.organisation_rule_copied').order_by('pk')
    return {row.data['component']: row.data['source_revision'] for row in rows}


def record_address(tenant, synthetic):
    """The organisation's permanent office address on its home workspace, by the set-up account (5 Dec 2026).

    The address is PSL's organisation constant (apps/pmo/sow_document.OFFICE_ADDRESSES); an organisation without one is
    left alone. Returns the address recorded now, or None when nothing changed (already recorded, or no constant).
    """
    from apps.pmo.sow_document import OFFICE_ADDRESSES, office_address, set_office_address

    rule_set = current_set(tenant, synthetic)
    address = OFFICE_ADDRESSES.get(tenant)
    if rule_set is None or address is None or office_address(rule_set.home) == address:
        return None
    set_office_address(rule_set.applier, rule_set.home_id, address)
    return address


# Templates are the organisation's (5 Dec 2026): the home workspace holds them once, and loading or replacing one there
# gives every project of the organisation, existing and new, the same current version by the set-up account.

def load_sow_template(case):
    """PSL's SOW template (PSL's Scope of Work layout, version 1) on the organisation's home workspace; None when there."""
    from apps.pmo.sow_document import load_template

    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None or case.pk != rule_set.home_id:
        return None
    return load_template(rule_set.applier, case)


def _same(project_head, source):
    from apps.documents.models import TemplateFile

    if project_head is None or project_head.definition != source.definition:
        return False
    mine = TemplateFile.objects.filter(template=project_head).select_related('upload').first()
    theirs = TemplateFile.objects.filter(template=source).select_related('upload').first()
    return (mine is None and theirs is None) or (
        mine is not None and theirs is not None and mine.upload.sha256 == theirs.upload.sha256)


def _copy_template(applier, case, source):
    import uuid

    from django.core.files.uploadedfile import SimpleUploadedFile

    from adapters.case_uploads import read
    from apps.agents.upload_views import upload_file
    from apps.documents.controlled import register_template
    from apps.documents.models import Template, TemplateFile

    previous = Template.objects.filter(case=case, name=source.name).order_by('-version').first()
    case.refresh_from_db(fields=['revision'])
    proof = add_evidence(applier, case.pk, 'policy_decision',
                         f'{source.name}: the organisation’s template, version {source.version}, for every project.',
                         f'organisation-template:{source.pk}')
    case.refresh_from_db(fields=['revision'])
    template = register_template(applier, case.pk, source.name, source.definition, proof.pk, case.revision)
    attached = TemplateFile.objects.filter(template=source).select_related('upload').first()
    if attached is not None:
        upload = upload_file(applier, case, SimpleUploadedFile(attached.filename, read(attached.upload)))
        TemplateFile.objects.create(case=case, template=template, previous=previous, upload=upload,
                                    request_key=uuid.uuid4(), filename=attached.filename)
    return template


def copy_templates(case):
    """The organisation's current templates on this project where it lacks them; returns the templates registered."""
    from apps.documents.models import Template

    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None or case.kind != 'project' or case.pk == rule_set.home_id:
        return []
    home = Template.objects.filter(case_id=rule_set.home_id).order_by('name', '-version').distinct('name')
    made = []
    for source in home:
        head = Template.objects.filter(case=case, name=source.name).order_by('-version').first()
        if _same(head, source):
            continue
        _grant(rule_set.applier, case)
        made.append(_copy_template(rule_set.applier, case, source))
    for template in made:
        event(rule_set.applier, case, 'organisation.template_copied', template=template.pk)
    return made


def copy_templates_safely(case):
    """As copy_templates, for project creation: a set-up problem never stops the project being created."""
    try:
        with transaction.atomic():
            return copy_templates(case)
    except (ValidationError, PermissionDenied, OSError):
        return []


def apply_templates(tenant, synthetic):
    """The organisation's templates on every project that lacks them: [(case, templates registered or refusal text)]."""
    if current_set(tenant, synthetic) is None:
        return []
    out = []
    for case in Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').order_by('created_at', 'pk'):
        try:
            with transaction.atomic():
                made = copy_templates(case)
        except (ValidationError, PermissionDenied, OSError) as exc:
            out.append((case, '; '.join(getattr(exc, 'messages', [str(exc)]))))
            continue
        if made:
            out.append((case, made))
    return out


def apply_templates_from(case):
    """After a template is registered on the home workspace: give every project of the organisation the current one.

    Nothing for any other workspace. A project the copy refuses is recorded on the home and left as it was; running
    `manage.py load_psl_sow_template --tenant <key> --apply` copies again.
    """
    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None or rule_set.home_id != case.pk:
        return []
    results = apply_templates(case.tenant, case.synthetic)
    refused = [row.pk.hex for row, outcome in results if isinstance(outcome, str)]
    if refused:
        event(rule_set.applier, case, 'organisation.templates_not_applied', projects=refused)
    return results

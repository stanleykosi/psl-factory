from copy import copy
from apps.core.read_observation import observed_check, observed_value
from apps.identity.services import subject_scope
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from apps.core.evidence_access import public_evidence
from apps.core.services import lock_case, event, bump
from apps.core.read_observation import observed_fact
from apps.documents.controlled import baseline_manifest, create_version
from apps.documents.models import Publication, PublicationReceipt, Template
from apps.identity.services import require
from apps.policy.services import decision_authority, active_component, reference_values
from apps.workflows.models import HumanTask
from .models import (Baseline, CommercialCase, CommercialRevision, CommercialDecision,
    CommercialDocumentBinding, ClientResponse, BaselineAdoption)
from .services import subject

SOURCE_KINDS = ['requirements', 'engineering_estimate', 'security_estimate', 'plan', 'costing', 'sow']
# 5 Dec 2026 (design engineer): the commercial costing approval is four approvals in this order: PM, then PMO Lead, then
# Finance, then CEO last. It supersedes the three-approval chain of 3 Dec. Head of PMO and PMO Lead are one role (13 Nov);
# Finance is the D05 decision role the Finance Lead holds through her staff role. This is the one chain both the project
# costing line and a bid's commercial check use.
ROLES = ['PM', 'PMO Lead', 'Finance', 'CEO']
# 7 Dec 2026 (PSL decision): there is no separate Head of PMO title; PMO Lead is the single canonical title for
# both project and bid commercial chains. Legacy 'Head of PMO' records remain readable and subject to SoD.
PMO_STEP_ALIASES = ('PMO Lead', 'Head of PMO')
RFP_ROLES = list(ROLES)
# Approvals given before Finance joined the chain (see `required_roles`).
LEGACY_ROLES = {
    tuple(ROLES): ['PM', 'PMO Lead', 'CEO'],
    ('PM', 'Head of PMO', 'Finance', 'CEO'): ['PM', 'Head of PMO', 'CEO'],
}
# The migration that put the four-approval chain in force on this database; its applied time is the cut-over.
CUTOVER = ('workflows', '0116_commercial_finance_approval')
# Separation of duties: the approvals after the PM's need someone who neither prepared the proposal or its costing nor
# already approved it in another role (including legacy Head of PMO records).
INDEPENDENT_ROLES = ('PMO Lead', 'Head of PMO', 'Finance', 'CEO')


def note_required(note):
    if not isinstance(note, str) or not note.strip() or len(note) > 4000:
        raise ValidationError('An evidenced rationale of at most 4000 characters is required')


def current_revision(case, pk):
    return copy(observed_value(('commercial.current-revision', case.pk, pk),lambda:_current_revision(case, pk)))

def _current_revision(case, pk):
    revision = CommercialRevision.objects.select_related('dossier__case').filter(pk=pk, dossier__case=case).first()
    if not revision or revision.dossier.current_id != revision.pk:
        raise ValidationError('Select this case current commercial revision')
    if revision.base_manifest != baseline_manifest(case):
        raise ValidationError('Active baseline changed; prepare a new proposal')
    return revision


def latest_decisions(revision):
    return dict(observed_value(('commercial.decisions', revision.pk),lambda:_latest_decisions(revision)))

def _latest_decisions(revision):
    result = {}
    for decision in revision.decisions.order_by('pk'):
        result[decision.role] = decision
    return result


def decision_for_role(decisions, role):
    """Read the recorded decision, including the earlier name for the PMO step.

    Prefer the exact role on historical chains that recorded both titles. Authority
    is always rechecked on the original decision with its original role.
    """
    decision = decisions.get(role)
    if decision is not None or role not in PMO_STEP_ALIASES:
        return decision
    return next((decisions[key] for key in PMO_STEP_ALIASES if key in decisions), None)


def check_decision(decision):
    observed_check(('commercial.decision', decision.pk, subject_scope()),lambda:_check_decision(decision))

def _check_decision(decision):
    case = decision.revision.dossier.case
    from apps.identity.services import require
    require(decision.actor, case, 'commercial.decide')
    current = decision_authority(decision.actor, case, decision.role, decision.verdict, decision.delegated)
    # Inherited decisions retain both the current authority and the configured reuse lineage.
    actual = {k: v for k, v in decision.authority.items() if k != 'D05.revision_invalidation_rules'}
    if current != actual:
        raise ValidationError('Decision authority changed; record a current decision')
    if decision.inherited_id:
        rule = active_component('D05.revision_invalidation_rules', case)
        if decision.authority.get(rule.component) != rule.pk:
            raise ValidationError('Decision reuse policy changed; obtain a new direct decision')


_cutover = None


def cutover():
    """When the four-approval chain took effect here (the applied time of its migration), or None if unknown."""
    global _cutover
    if _cutover is None:
        from django.db.migrations.recorder import MigrationRecorder
        _cutover = MigrationRecorder.Migration.objects.filter(app=CUTOVER[0], name=CUTOVER[1]).values_list(
            'applied', flat=True).first()
    return _cutover


def _origin(decision):
    while decision.inherited_id:
        decision = decision.inherited
    return decision


def required_roles(revision, roles=ROLES, decisions=None):
    """The roles whose approval this revision needs, of the asked chain.

    5 Dec 2026: a revision the CEO approved under the earlier three-approval chain (PM, PMO Lead, CEO), before the
    Finance step took effect on this database, stays approved: it needs no Finance approval as long as that CEO approval
    stays current (not given before a later client discount) and no Finance decision was recorded on it. Every other
    revision, including one only partly approved before the change, needs Finance before the CEO. No approval is
    invented: the earlier chain is simply what that revision needed.
    """
    legacy = LEGACY_ROLES.get(tuple(roles))
    if not legacy:
        return list(roles)
    decisions = latest_decisions(revision) if decisions is None else decisions
    ceo, when = decisions.get('CEO'), cutover()
    if ('Finance' in decisions or not ceo or ceo.verdict != 'approve' or when is None
            or _origin(ceo).created_at >= when or stale_approval(revision, ceo)):
        return list(roles)
    return legacy


def valid_approvals(revision, roles=ROLES, *, check_authority=True, discount_hold=True, legacy=True):
    """The current approvals of these roles, in order; a ValidationError names what is missing.

    4 Dec 2026: an approval given before the client discount in force does not cover its price, and once the whole chain
    has approved, a below-floor discount still holds the proposal until the CEO's separate approval of it.
    5 Dec 2026: `legacy` accepts a revision fully approved under the earlier three-approval chain (`required_roles`);
    a new decision's turn is checked without it, so a CEO approval always follows Finance's.
    """
    from .proposal_discount import require_clear, stale_roles
    ids = _valid_approvals(revision.dossier, revision.pk, roles, check_authority=check_authority, legacy=legacy)
    stale = stale_roles(revision, ids)
    if stale:
        raise ValidationError('Current commercial approvals missing: ' + stale[0] + ' (given before the client discount)')
    if discount_hold and (set(required_roles(revision, ROLES)) <= set(roles) or set(required_roles(revision, ('PM', 'Head of PMO', 'Finance', 'CEO'))) <= set(roles)):
        require_clear(revision)
    return ids


def bound_approvals(binding):
    """The approvals a drafted statement recorded, checked again; None when they no longer cover the current chain.

    A statement drafted under the earlier four-approval chain keeps its recorded roles, each still current.
    """
    roles = dict(CommercialDecision.objects.filter(pk__in=binding.decision_ids, revision_id=binding.revision_id)
                 .values_list('pk', 'role'))
    recorded = [roles.get(pk) for pk in binding.decision_ids]
    if None in recorded or not set(required_roles(binding.revision)) <= set(recorded):
        return None
    return valid_approvals(binding.revision, recorded)


def independence(actor, revision, role):
    """No one approves their own preparation, and one person holds one approval of the chain.

    Applies to staff (anyone who holds or held a staff role), whose commercial authority now comes through their role.
    Accounts that never held a staff role keep the owner-configured D05 dual-role eligibility as their control.
    """
    from apps.identity.factory_access import role_managed
    if role not in INDEPENDENT_ROLES or not role_managed(actor):
        return
    from .models import CostingBinding
    prepared = {revision.actor_id, *CostingBinding.objects.filter(costing_id=revision.sources['costing'])
                .values_list('run__actor_id', flat=True)}
    if actor.pk in prepared:
        raise PermissionDenied(f'You prepared this proposal or its costing, so the {role} approval needs someone else.')
    for other, decision in latest_decisions(revision).items():
        if other != role and decision.verdict == 'approve' and decision.actor_id == actor.pk:
            raise PermissionDenied(f'You already approved this proposal as {other}. Each approval needs its own person.')


@observed_fact
def _valid_approvals(dossier, revision_id, roles, *, check_authority=True, legacy=True):
    revision = CommercialRevision.objects.select_related('dossier__case').get(pk=revision_id, dossier=dossier)
    from .costing import verify_costing
    verify_costing(subject(revision.dossier.case,revision.sources['costing'],'costing'),revision.sources['plan'])
    decisions = latest_decisions(revision)
    if legacy:
        roles = required_roles(revision, roles, decisions)
    matched = []
    for role in roles:
        d = decision_for_role(decisions, role)
        if not d or d.verdict != 'approve':
            raise ValidationError('Current commercial approvals missing: ' + role)
        if check_authority:check_decision(d)
        matched.append(d.pk)
    return matched


def stale_approval(revision, decision):
    """True when this approval was given before the client discount now in force (4 Dec 2026), so must be given again."""
    from .proposal_discount import approval_covers, current
    return not approval_covers(current(revision), decision)


def terminal(revision):
    return revision.decisions.filter(verdict__in=['return', 'reject', 'withdraw']).exists()


@transaction.atomic
def propose(actor, case_id, sources, context_id, reason, expected, reuse=False, _rfp=False):
    case = lock_case(actor, case_id, 'commercial.prepare', expected)
    if case.kind != 'project' or not isinstance(sources, dict) or set(sources) != set(SOURCE_KINDS):
        raise ValidationError('A project and all six versioned commercial sources are required')
    from .models import RFPCase,RFPDisposition,RFPResponse
    rfp=RFPCase.objects.filter(case=case).first()
    # 5 Dec 2026: on the Costing line in PSL's way of working the price is approved before the bid goes out.
    from .commercial_stations import uses_psl_line
    if rfp and not _rfp and not RFPDisposition.objects.filter(rfp=rfp,kind='route_a').exists() and not uses_psl_line(case):
        raise ValidationError('Prepare this pre-engagement proposal through the RFP response workflow')
    if _rfp and not rfp:raise ValidationError('RFP workspace required')
    if _rfp:
        from .rfp import ensure_open
        ensure_open(rfp)
    from .costing import verify_costing
    verify_costing(subject(case,sources['costing'],'costing'),sources['plan'])
    note_required(reason)
    source_ids = {kind: subject(case, pk, kind).pk for kind, pk in sources.items()}
    if rfp and not _rfp and any(x.commercial.sources['sow']==source_ids['sow'] for x in rfp.responses.select_related('commercial')):
        raise ValidationError('Prepare a fresh project SOW; the bid response is not a project contract')
    context = subject(case, context_id)
    if context.kind not in ['client_feedback', 'change_request', 'requirements', 'rfp_response']:
        raise ValidationError('Link requirements, captured client feedback or a change request')
    if context.kind=='rfp_response' and not _rfp:raise ValidationError('Use RFP response preparation')
    dossier, _ = CommercialCase.objects.get_or_create(case=case)
    previous = dossier.current
    base = baseline_manifest(case)
    if not previous and base and source_ids['plan'] != base['plan_id'] and source_ids['costing'] == base['costing_id']:
        raise ValidationError('A changed plan requires a new costing version')
    if previous and source_ids == previous.sources:
        raise ValidationError('A revised proposal must change an exact evidence version')
    if previous and source_ids['plan'] != previous.sources['plan'] and source_ids['costing'] == previous.sources['costing']:
        raise ValidationError('A changed plan requires a new costing version')
    revision = CommercialRevision.objects.create(dossier=dossier, number=dossier.revisions.count()+1,
        sources=source_ids, base_manifest=baseline_manifest(case), reason=reason, context=context,
        previous=previous, actor=actor)
    dossier.current = revision
    dossier.save(update_fields=['current'])
    if reuse:
        if previous and RFPResponse.objects.filter(commercial=previous).exists():raise ValidationError('RFP approvals cannot be inherited into a project SOW')
        if not previous:
            raise ValidationError('No prior proposal decisions to reuse')
        config = active_component('D05.revision_invalidation_rules', case)
        rules = reference_values(config)[0]
        allowed = rules['unchanged_subject_reuse_roles']
        unchanged = source_ids['costing'] == previous.sources['costing'] and source_ids['plan'] == previous.sources['plan']
        for role, decision in latest_decisions(previous).items():
            same_subject = unchanged
            if role in allowed and same_subject and decision.verdict == 'approve' and not terminal(previous):
                check_decision(decision)
                authority = dict(decision.authority, **{config.component: config.pk})
                CommercialDecision.objects.create(revision=revision, role=role, verdict='approve', note='Explicit configured reuse from decision '+str(decision.pk),
                    actor=decision.actor, authority=authority, delegated=decision.delegated, inherited=decision)
    event(actor, case, 'commercial.proposed', revision=revision.pk, sources=source_ids, previous=previous.pk if previous else None)
    bump(case)
    return revision


@transaction.atomic
def decide_proposal(actor, case_id, revision_id, role, verdict, note, expected, delegated=False):
    case = lock_case(actor, case_id, 'commercial.decide', expected)
    revision = current_revision(case, revision_id)
    from .costing import verify_costing
    if verdict=='approve':verify_costing(subject(case,revision.sources['costing'],'costing'),revision.sources['plan'])
    from .models import RFPResponse
    rfp=RFPResponse.objects.filter(commercial=revision).first()
    from .models import RFPCase,RFPDisposition
    workspace=RFPCase.objects.filter(case=case).first()
    from .commercial_stations import uses_psl_line
    if workspace and not rfp and not RFPDisposition.objects.filter(rfp=workspace,kind='route_a').exists() and not uses_psl_line(case):
        raise ValidationError('Prepare a bound RFP response before commercial decisions')
    roles = RFP_ROLES if rfp else ROLES
    if rfp:
        from .rfp import reviewed
        reviewed(rfp)
    note_required(note)
    allowed_roles = list(roles) + (['Head of PMO'] if rfp and 'Head of PMO' not in roles else [])
    if role not in allowed_roles or verdict not in ['approve', 'return', 'reject', 'withdraw']:
        raise ValidationError('Unsupported commercial role or action')
    if terminal(revision) or BaselineAdoption.objects.filter(revision=revision).exists():
        raise ValidationError('A closed proposal requires a new revision')
    if verdict == 'withdraw' and role != 'PM':
        raise ValidationError('Withdrawal is a configured PM action')
    try:
        authority = decision_authority(actor, case, role, verdict, delegated)
    except PermissionDenied:
        if rfp and role == 'PMO Lead':
            authority = decision_authority(actor, case, 'Head of PMO', verdict, delegated)
            role = 'Head of PMO'
        else:
            raise
    if verdict == 'approve':
        independence(actor, revision, role)
        # The approvals before this one, in order, on this revision (5 Dec 2026: Finance after PM and PMO Lead, CEO last).
        slot = 'PMO Lead' if (rfp and role == 'Head of PMO') else role
        valid_approvals(revision, roles[:roles.index(slot)], legacy=False)
        last = latest_decisions(revision).get(role)
        if last and last.verdict == verdict and last.authority == authority and not stale_approval(revision, last):
            raise ValidationError('This exact approval is already current')
    result = CommercialDecision.objects.create(revision=revision, role=role, verdict=verdict, note=note,
        actor=actor, authority=authority, delegated=delegated)
    event(actor, case, 'commercial.decision', revision=revision.pk, decision=result.pk, verdict=verdict, role=role)
    bump(case)
    return result


def sow_bindings(case):
    from .models import RFPResponse

    bids = RFPResponse.objects.filter(rfp__case=case, commercial_id__isnull=False).values('commercial_id')
    return CommercialDocumentBinding.objects.filter(revision__dossier__case=case, version__document__case=case,
        version__template__case=case, version__template__definition__document_type='sow', version__audience='client',
    ).exclude(revision_id__in=bids)


def returned_statement(version):
    return (HumanTask.objects.filter(version=version, status='returned').exists()
            and version.reviews.order_by('-pk').values_list('verdict', 'payload_sha256').first()
                == ('return', version.payload_sha256))


def _returned_predecessor(actor, case, revision, version_id):
    for action in ('case.read', 'commercial.read', 'document.read'):
        require(actor, case, action)
    prior = sow_bindings(case).filter(version_id=version_id).select_related('version__document').first()
    if (not prior or prior.revision_id != revision.previous_id or prior.version.document.current_id != version_id
            or sow_bindings(case).filter(revision=revision).exists()):
        raise ValidationError('Choose the current returned statement and its directly corrected commercial proposal.')
    version = prior.version
    if not returned_statement(version) or Publication.objects.filter(version__document_id=version.document_id).exists():
        raise ValidationError('Only a returned statement without a prior delivery reservation can continue here.')
    ids = {source['id'] for source in version.source_manifest}
    if set(public_evidence(case.evidence.filter(pk__in=ids)).values_list('pk', flat=True)) != ids:
        raise ValidationError('Authorized original statement sources are required.')
    return version


@transaction.atomic
def draft_submission(actor, case_id, revision_id, template_id, expected, *, template_scope_id=None,
                     replaces_version_id=None, redraft_of_version_id=None):
    case = lock_case(actor, case_id, 'commercial.submit', expected)
    require_project_conversion(case)
    revision = current_revision(case, revision_id)
    from .costing import verify_costing
    verify_costing(subject(case,revision.sources['costing'],'costing'),revision.sources['plan'])
    from .models import RFPResponse
    if RFPResponse.objects.filter(commercial=revision).exists():raise ValidationError('An RFP response cannot be adopted or submitted as a project SOW')
    if terminal(revision):
        raise ValidationError('Returned, rejected or withdrawn proposals need revision')
    decisions = valid_approvals(revision)
    template = Template.objects.filter(case=case, pk=template_id, definition__document_type='sow').first()
    from .coordinator_intake import accept
    accept(actor,case,revision,"P08","P09")
    if not template:
        raise ValidationError('Select this case controlled SOW template')
    # 5 Dec 2026: PSL's own Scope of Work layout drafts from the Costing line's records (apps/pmo/sow_document.py).
    from . import sow_document
    psl = sow_document.is_psl_layout(template)
    if psl:
        document = sow_document.build(case, revision)
        fields = sow_document.submission_fields(document, revision)
    else:
        from adapters.commercial import LocalCommercialAdapter
        fields = LocalCommercialAdapter().submission_fields(case, revision)
    previous = _returned_predecessor(actor, case, revision, replaces_version_id) if replaces_version_id is not None else None
    if redraft_of_version_id is not None:
        # 8 Dec 2026: the client asked for changes to this delivered version; its successor is a new version of the same document
        from .commercial_stations import changes_asked, document_of
        current = document_of(revision)
        if not psl or current is None or current.pk != redraft_of_version_id or changes_asked(revision, current) is None:
            raise ValidationError('Only the SOW version the client asked to change can be redrafted.')
        previous = current
    title = previous.document.title if previous else 'Commercial proposal '+str(revision.number)
    version = create_version(actor, case.pk, template.pk, title, 'client', fields, case.revision,
                             previous.document_id if previous else None, template_scope_id=template_scope_id)
    CommercialDocumentBinding.objects.create(version=version, revision=revision, decision_ids=decisions)
    if psl:
        sow_document.bind(version, revision, document)
    return version


def binding_findings(binding):
    try:
        revision = current_revision(binding.revision.dossier.case, binding.revision_id)
        if terminal(revision) or binding.decision_ids != bound_approvals(binding):
            return ['Commercial proposal decisions changed; draft and review a new outward version']
    except (ValidationError, PermissionDenied) as exc:
        return ['Commercial proposal is no longer publishable: '+str(exc)]
    return []


@transaction.atomic
def capture_response(actor, case_id, revision_id, receipt_id, kind, evidence_id, note, expected, sent_id=None):
    case = lock_case(actor, case_id, 'commercial.response', expected)
    revision = CommercialRevision.objects.filter(pk=revision_id, dossier__case=case).first()
    if not revision:
        raise ValidationError('Proposal must belong to this case')
    note_required(note)
    if kind not in ['feedback', 'signed', 'declined']:
        raise ValidationError('Choose feedback, signed or declined')
    receipt, sent = None, None
    if sent_id is not None:
        # 8 Dec 2026: the PM's record that this exact SOW version was sent stands in for the factory's delivery receipt
        from .sow_models import SowSentRecord
        if receipt_id is not None:
            raise ValidationError('Identify the delivery by its receipt or by the recorded send, not both')
        sent = SowSentRecord.objects.filter(pk=sent_id, revision=revision, case=case).first()
        if not sent:
            raise ValidationError('Response must identify the exact recorded send of this statement of work')
    else:
        receipt = PublicationReceipt.objects.filter(pk=receipt_id, publication__version__commercialdocumentbinding__revision=revision,
            publication__version__audience='client').first()
        if not receipt:
            raise ValidationError('Response must identify the exact delivered client proposal receipt')
    evidence = subject(case, evidence_id, 'signature' if kind == 'signed' else 'client_feedback')
    if ClientResponse.objects.filter(revision=revision, receipt=receipt, sent=sent, kind=kind, evidence=evidence).exists():
        raise ValidationError('Response evidence already captured')
    response = ClientResponse.objects.create(revision=revision, receipt=receipt, sent=sent, kind=kind, evidence=evidence, note=note, actor=actor)
    event(actor, case, 'commercial.client_response', revision=revision.pk, response=response.pk, kind=kind)
    if kind == 'signed':
        # 13 Dec 2026 (design engineer): the project's billing record is made by itself from the signed SOW and its approved split.
        from apps.finance.signed_billing import create as create_billing_record
        create_billing_record(case, response)
    bump(case)
    return response


@transaction.atomic
def adopt_signed(actor, case_id, revision_id, response_id, expected):
    case = lock_case(actor, case_id, 'baseline.sign', expected)
    require_project_conversion(case)
    revision = current_revision(case, revision_id)
    from .costing import verify_costing
    verify_costing(subject(case,revision.sources['costing'],'costing'),revision.sources['plan'])
    from .models import RFPResponse
    if RFPResponse.objects.filter(commercial=revision).exists():raise ValidationError('An RFP response cannot be adopted or submitted as a project SOW')
    if terminal(revision):
        raise ValidationError('Closed proposal cannot be signed')
    valid_approvals(revision)
    response = ClientResponse.objects.filter(pk=response_id, revision=revision, kind='signed').first()
    if not response or revision.responses.order_by('-pk').first().pk != response.pk:
        raise ValidationError('Current response must attest the exact delivered signed version')
    from .commercial_client_response import current_for_signature
    current_for_signature(actor, case, response.evidence, revision.pk)
    binding = CommercialDocumentBinding.objects.get(version=response.document_version)
    if binding_findings(binding):
        raise ValidationError(binding_findings(binding))
    if BaselineAdoption.objects.filter(response__evidence=response.evidence).exists() or Baseline.objects.filter(signed=response.evidence).exists():
        raise ValidationError('Signature evidence cannot be reused for another baseline')
    from .signatures import current_packet, record_use
    signature_packet = current_packet(case, response.evidence_id, revision)
    from .coordinator_intake import accept
    if response.receipt_id:  # the coordinator's advice follows the factory's delivery receipt; a PM-recorded send has none
        accept(actor,case,response.receipt,"P19")
    accept(actor,case,signature_packet,"P20")
    before = baseline_manifest(case)
    if before.get('signed_id'):
        # A signed scope change also needs the independently controlled change authorization.
        from .changes import require_change_for_adoption
        require_change_for_adoption(case, revision)
    after = {key+'_id': revision.sources[key] for key in ['plan', 'costing', 'sow']}
    after['signed_id'] = response.evidence_id
    adoption = BaselineAdoption.objects.create(revision=revision, response=response, before=before, after=after, actor=actor)
    record_use(actor, signature_packet, adoption)
    Baseline.objects.update_or_create(case=case, defaults=after)
    from adapters.signed_baselines import InternalSignedBaselineAdapter
    receipt = InternalSignedBaselineAdapter().deliver(adoption)
    event(actor, case, 'commercial.baseline_adopted', adoption=adoption.pk, before=before, after=after)
    event(actor, case, 'finance.signed_baseline_received', receipt=receipt.pk, operation_key=receipt.operation_key)
    bump(case)
    return adoption


def require_project_conversion(case):
    from .models import RFPCase,RFPDisposition
    r=RFPCase.objects.filter(case=case).first()
    if r and not RFPDisposition.objects.filter(rfp=r,kind='route_a').exists():
        raise ValidationError('RFP workspace needs an evidenced won Route A conversion before project SOW work')

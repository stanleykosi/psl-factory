"""A freshly logged bid in the PSL demo, set up so the presenter moves it forward live (psl-demo tenant only).

Synthetic demo data (D-216): the client, the bid, the contract amounts and every rule here are made-up demo values,
never PSL policy, real approvers or a real workspace. Run after `seed_psl_demo` and `seed_demo_lines`.

1. The PMO Lead (Kemi) logs the received bid through the received-bid service. When private upload storage is not
   configured for this process, the bid is recorded the way the seed records its bids (an evidence source instead of
   the uploaded file) and the command says so.
2. The new project gets the setup Kora and Lagoon run on: the people behind each role (Tunde PM, Kemi PMO Lead and
   Head of PMO, Folake CEO, Ada Finance, the D-214 placeholders), the decision matrix, each journey line's execution
   rules (evidence up to a month old), templates, the client recipient and bid route, the template costing rule
   (D-214), the client signature contract, the contract coverage and stage terms, and the invoice route.
3. Nothing is advanced: the PMO Lead assigns the PM, and everything after, live.

Two setup records depend on what happens live, so the presenter runs the command again between stages: after the bid
is won it records the PM's costing intake (no screen records it yet), and after the client's signature it binds the
contract version to the signed SOW. A step that cannot be done yet is reported and left for the next run.

Repeatable: a step whose result is already there is left alone, so a second run adds nothing.
"""
import json
from datetime import datetime, timedelta, timezone as dt_timezone
from uuid import NAMESPACE_URL, uuid5

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case, Evidence
from apps.identity.models import Grant
from apps.pmo.models import RFPCase

from ._psl_demo_complete import TENANT, activate_rules, active_value, admin, template_value

LABEL = 'Synthetic demo data (D-216)'
KEY = 'ikoyi'
CLIENT = 'Ikoyi Logistics'
PROJECT = 'Ikoyi Logistics · fleet app'
REFERENCE = 'IKL-RFP-2026-01'
FILENAME = 'ikoyi-logistics-rfp-2026-01.pdf'
SUBMIT_TO = 'bids@ikoyilogistics.test'
START_KEY = uuid5(NAMESPACE_URL, 'psl-demo/new-bid/' + REFERENCE)
# Contract 8,000,000 NGN gross including tax, in three stages split as Lagoon's (30 / 42.5 / 27.5 per cent).
CONTRACT_VALUE = '8000000.00'
STAGES = (('signed_sow', '2400000.00', '2026-12-31'), ('uat', '3400000.00', '2027-03-31'),
          ('completion', '2200000.00', '2027-05-31'))
GROSS = 'gross_including_tax'
# The journey lines the presenter runs on this project; each gets its demo execution rules with a month's evidence age.
LINES = ('rfp-response/v1', 'engagement/v1', 'commercial/v1', 'planning/v1', 'pmo-finance/v1', 'delivery-release/v1',
         'pmo-weekly-report/v1')
INVOICE_TEMPLATE = 'PSL Finance · invoice awaiting release'


def deadline():
    """Seventeen o'clock Lagos time, two weeks after today (the bid is still open on the day of the demo)."""
    day = (timezone.now() + timedelta(days=14)).date()
    return datetime(day.year, day.month, day.day, 16, 0, tzinfo=dt_timezone.utc)


def rfp_pdf(lines):
    """A one-page PDF with the given lines of text (Helvetica), readable by the bid upload's text check."""
    def escape(text):
        return text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    stream = 'BT /F1 11 Tf 56 780 Td 15 TL ' + ' '.join(f'({escape(line)}) Tj T*' for line in lines) + ' ET'
    objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R '
               '/Resources << /Font << /F1 5 0 R >> >> >>',
               f'<< /Length {len(stream.encode("latin-1"))} >>\nstream\n{stream}\nendstream',
               '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out, offsets = bytearray(b'%PDF-1.4\n'), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f'{number} 0 obj\n{body}\nendobj\n'.encode('latin-1')
    xref = len(out)
    out += f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode()
    out += ''.join(f'{offset:010d} 00000 n \n' for offset in offsets).encode()
    out += f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    return bytes(out)


def rfp_text(due):
    return [f'{CLIENT} - Request for Proposal {REFERENCE}', LABEL + '. Not a real client or request.', '',
            'Ikoyi Logistics runs 40 delivery vans in Lagos and wants a fleet app:',
            '- live van locations and delivery status for dispatchers;',
            '- a driver app for proof of delivery (photo and signature);',
            '- a weekly fleet report for operations managers.', '',
            f'Submission deadline: {due:%d %B %Y}, 17:00 Lagos time.', f'Submit by email to {SUBMIT_TO}.']


class Command(BaseCommand):
    help = f'Log a new received bid ({CLIENT}) in the psl-demo tenant and set it up for a live demo. {LABEL}.'

    def handle(self, *args, **options):
        users = get_user_model().objects
        if not Case.objects.filter(tenant=TENANT, synthetic=True).exists() or not users.filter(username='psl-demo-setup').exists():
            raise CommandError('The synthetic psl-demo projects are required; run seed_psl_demo and seed_demo_lines first')
        self.users = {key: users.get(username=f'{name}@psl-demo.test') for key, name in (
            ('tunde', 'tunde.bello'), ('kemi', 'kemi.adebayo'), ('ada', 'ada.okafor'), ('folake', 'folake.bello'))}
        case = self.log_bid()
        if not case.synthetic or case.tenant != TENANT:
            raise CommandError('The bid workspace is not a synthetic psl-demo project')
        with transaction.atomic():
            self.set_up(case)
        self.costing_rule(case)
        self.costing_intake(case)
        case.refresh_from_db()
        self.stdout.write(f'{case.title} ({CLIENT}): set up for the live demo, nothing advanced. Project {case.pk}. {LABEL}.')

    def log(self, text):
        self.stdout.write(f'new bid: {text}')

    # -- 1. the received bid -----------------------------------------------------------------------------------------

    def log_bid(self):
        bid = RFPCase.objects.filter(tenant=TENANT, reference=REFERENCE).select_related('case').first()
        if bid is not None:
            self.log(f'{REFERENCE} already logged; left as it is')
            return bid.case
        from adapters import case_uploads
        from apps.pmo import rfp_fresh_intake
        from apps.pmo.rfp_intake_context import SourceContext
        kemi = self.users['kemi']
        authority = rfp_fresh_intake.available(kemi).filter(tenant=TENANT).first()
        if authority is None:
            raise CommandError('The PMO Lead cannot log a received bid yet; run seed_demo_lines first')
        due = deadline()
        context = SourceContext(CLIENT, 'email', SUBMIT_TO)
        received = timezone.now() - timedelta(hours=2)
        note = f'{LABEL}: logged for the live demo by the PMO Lead.'
        try:
            case_uploads.bucket()
        except ValidationError:
            # No private upload storage for this process: record the bid as the seed does, with an evidence source.
            return self.register_bid(kemi, authority, context, received, due, note)
        data = rfp_pdf(rfp_text(due))
        intake = rfp_fresh_intake.record(kemi, authority.pk, START_KEY, REFERENCE, received, 'stated', due,
                                         SimpleUploadedFile(FILENAME, data, content_type='application/pdf'),
                                         source_context=context, context_attested=True, note=note)
        self.log(f'{REFERENCE} logged by the PMO Lead with its PDF through the received-bid service')
        return intake.rfp.case

    @transaction.atomic
    def register_bid(self, kemi, authority, context, received, due, note):
        from apps.core.services import add_evidence
        from apps.documents.contracts import digest
        from apps.identity import intake as identity
        from apps.pmo import rfp
        from apps.pmo.rfp_fresh_intake import DEADLINE_SOURCE

        reference = 'received-bid:' + digest([kemi.pk, START_KEY.hex])
        case = identity.create_case(kemi, authority.tenant, reference, 'Bid ' + REFERENCE, 'project')
        proof = add_evidence(kemi, case.pk, 'rfp_deadline', json.dumps({
            'schema': 'psl.rfp-upload-deadline-observation/v1', 'deadline': due.isoformat(), 'attachment_sha256': None,
        }, sort_keys=True), DEADLINE_SOURCE, case.revision)
        source = add_evidence(kemi, case.pk, 'rfp_intake', '\n'.join(rfp_text(due)), 'synthetic:psl-demo',
                              self.rev(case))
        rfp.intake(kemi, case.pk, REFERENCE, source.pk, received, 'stated', due, proof.pk, note, self.rev(case),
                   source_context=context, context_attested=True)
        self.log(f'{REFERENCE} logged by the PMO Lead with an evidence source: private upload storage is not configured '
                 'for this command, so no PDF was uploaded')
        return case

    # -- 2. the setup Kora and Lagoon run on -----------------------------------------------------------------------------

    def rev(self, case):
        case.refresh_from_db()
        return case.revision

    def seed(self, case):
        """The demo seed's own setup steps, pointed at this project."""
        from .seed_psl_demo import PLACEHOLDER_ENGINEERING_LEAD, PLACEHOLDER_PRODUCT_OWNER, Command as Seed
        seed = Seed()
        seed.admin, seed.cases, seed.templates, seed.recipients = admin(), {KEY: case}, {}, {}
        seed.projects = {KEY: {'title': PROJECT, 'client': CLIENT, 'pm': 'tunde'}}
        seed.report_definition = {}
        seed.users = dict(self.users, placeholder_eng=seed.technical_person(
            'psl-demo-placeholder-engineering-lead', PLACEHOLDER_ENGINEERING_LEAD), placeholder_po=seed.technical_person(
            'psl-demo-placeholder-product-owner', PLACEHOLDER_PRODUCT_OWNER))
        return seed

    def evidence(self, case):
        """The project's demo records, made once: requirements, estimates, plan, SOW, signature and policy decision, and the
        bid team's records (response, public terms, QA and product input, lessons, the client's award) the presenter picks."""
        from .seed_psl_demo import EVIDENCE_KINDS, PLACEHOLDERS
        from ._psl_demo_journey import RFP_KINDS
        from apps.core.services import add_evidence
        found = {}
        for kind in EVIDENCE_KINDS + [kind for kind in RFP_KINDS if kind != 'rfp_intake']:
            row = Evidence.objects.filter(case=case, kind=kind, source='synthetic:psl-demo').order_by('pk').first()
            found[kind] = row or add_evidence(
                admin(), case.pk, kind, f'{PROJECT}: {kind.replace("_", " ")} (demo record). {LABEL}.'
                + (PLACEHOLDERS if kind == 'policy_decision' else ''), 'synthetic:psl-demo')
        return found

    def set_up(self, case):
        from apps.identity.actions import ACTIONS
        from .seed_psl_demo import LEAD_REVIEW_ACTIONS, PM_ACTIONS
        from ._psl_demo_journey import JOURNEY_ADA, JOURNEY_FOLAKE, JOURNEY_PM, JOURNEY_PMO_LEAD
        setup = admin()
        # The set-up account configures the project as it does every demo project (`_psl_demo_lines.operate`).
        for action in ACTIONS:
            Grant.objects.get_or_create(case=case, user=setup, action=action, defaults={'active': True})
        seed = self.seed(case)
        seed.e = {KEY: self.evidence(case)}
        owner = seed.e[KEY]['policy_decision']
        # The PM also resumes their own held work (`factory.manage`, one of the PM project actions in `pm_projects`).
        for key, actions in (('tunde', PM_ACTIONS + JOURNEY_PM + ['factory.manage']), ('ada', ['case.read'] + JOURNEY_ADA),
                             ('kemi', LEAD_REVIEW_ACTIONS + JOURNEY_PMO_LEAD),
                             ('folake', ['case.read', 'decision.record'] + JOURNEY_FOLAKE)):
            self.grant(case, self.users[key], actions)
        if active_value('D05.role_principal_assignments', case) is None:
            seed.roles(case, owner, 'tunde')
            self.log('role assignments: Tunde PM, Kemi PMO Lead and Head of PMO, Folake CEO, Ada Finance, D-214 placeholders')
        if active_value('D05.decision_action_matrix', case) is None:
            self.matrix(case, owner)
        if active_value('D11.adapter_configuration_refs', case) is None:
            seed.documents_setup(KEY)
            self.log('templates, client recipient, storage and the client bid route')
        self.contact(case, seed.e[KEY])
        self.line_rules(case, seed, owner)
        self.signature_contract(case, seed, owner)
        self.billing_terms(case)
        self.invoice_rules(case)

    def grant(self, case, user, actions):
        from apps.identity import intake
        for action in dict.fromkeys(actions):
            if not Grant.objects.filter(case=case, user=user, action=action, active=True).exists():
                intake.change_access(admin(), case.pk, user.pk, action, True, f'{LABEL}: PSL demo access')

    def activate(self, case, draft, component, value, owner):
        from apps.policy.services import transition
        config = draft(admin(), case.pk, component, value, owner.pk, timezone.now() - timedelta(minutes=1))
        transition(admin(), config.pk, 'validated')
        transition(admin(), config.pk, 'active')

    def matrix(self, case, owner):
        """The repo fixture's synthetic matrix, as Kora and Lagoon hold it: the PMO Lead assigns the bid's PM (D-212)."""
        from django.conf import settings
        from pathlib import Path
        from apps.policy.change_drafts import draft_standard_policy
        matrix = json.loads(Path(settings.BASE_DIR, 'fixtures/rfp.json').read_text())['decision_matrix']
        matrix['rfp']['assignment_roles'] = ['PMO Lead']
        matrix['rules'] = [rule for rule in matrix['rules'] if rule['role'] == 'Engineering Lead']
        self.activate(case, draft_standard_policy, 'D05.decision_action_matrix', matrix, owner)
        self.log('decision matrix: the PMO Lead assigns the PM')

    def contact(self, case, e):
        from apps.core import client_contacts
        from apps.core.models import ClientContactRevision
        if ClientContactRevision.objects.filter(case=case, purpose='project').exists():
            return
        from apps.core.services import add_evidence
        proof = add_evidence(admin(), case.pk, 'engagement_source', f'{CLIENT} engagement source (demo record). {LABEL}.',
                             'synthetic:psl-demo')
        client_contacts.save(admin(), case, 'project', {
            'customer': '', 'client_name': CLIENT, 'name': f'{CLIENT} project contact', 'email': '', 'role': '',
            'evidence': proof, 'revision': self.rev(case)})
        self.log(f'client: {CLIENT}')

    def line_rules(self, case, seed, owner):
        """Each journey line's execution rules, the values its own demo project holds, with a month's evidence age."""
        from django.conf import settings
        from pathlib import Path
        from apps.policy.engagement_validators import ASSIGN, REGISTER
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.workflows.factory_definitions import DEFINITIONS
        from ._psl_demo_pmo_values import DEMO_MAX_AGE, reissue
        values = json.loads(Path(settings.BASE_DIR, 'fixtures/engagement-intake.json').read_text())
        # Demo value: the PM may also register the project identifier, as the PMO Lead's role does not hold
        # `engagement.register` (the PMO Lead still assigns the PM).
        registration = dict(values['registration'], registration_roles=['PMO Lead', 'PM'])
        for component, rules in ((ASSIGN, values['assignment']), (REGISTER, registration)):
            if active_value(component, case) is None:
                self.activate(case, draft_operator_policy, component, rules, owner)
        tunde, made = self.users['tunde'], []
        for definition in LINES:
            component = DEFINITIONS[definition]['component']
            if active_value(component, case) is None:
                if definition == 'rfp-response/v1':
                    seed.profile(case, component, 'factory-rfp.json', owner, executor_id=tunde.pk,
                                 template_id=seed.templates[KEY]['rfp'].pk if seed.templates else self.template(case, 'RFP response'),
                                 route_key='client_bid')
                elif definition == 'commercial/v1':
                    seed.profile(case, component, 'factory-commercial.json', owner, executor_id=tunde.pk)
                elif definition in ('engagement/v1', 'planning/v1'):
                    seed.profile(case, component, f'factory-{definition.split("/")[0]}.json', owner)
                elif activate_rules(admin(), case, definition, template_value(definition), self.log) is not True:
                    continue
                made.append(definition)
            if active_value(component, case).get('max_age_seconds', DEMO_MAX_AGE) < DEMO_MAX_AGE:
                reissue(case, definition, max_age_seconds=DEMO_MAX_AGE)
        if made:
            self.log('execution rules (evidence up to a month old): ' + ', '.join(made))
        self.planning_rules(case, seed, owner)

    def template(self, case, name):
        from apps.documents.models import Template
        return Template.objects.filter(case=case, name=name).order_by('-pk').values_list('pk', flat=True).first()

    def planning_rules(self, case, seed, owner):
        """Planning compares with the signed SOW (the PMO Lead reviews) and asks the placeholder owners for their decisions."""
        from django.conf import settings
        from pathlib import Path
        from apps.pmo import approvals, planning
        from apps.policy.approval_drafts import draft_approval_policy
        from apps.policy.approval_validators import CONTRACTS, ROUTES
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.planning_validators import COMPONENT as CRITERIA
        from apps.core.services import add_evidence
        from ._psl_demo_journey import PLANNING_SYSTEMS
        if active_value(ROUTES, case) is not None:
            return
        examples = json.loads(Path(settings.BASE_DIR, 'fixtures/planning-packet.json').read_text())
        approval = json.loads(Path(settings.BASE_DIR, 'fixtures/approval-routing.json').read_text())
        criteria = dict(examples['criteria'], comparison_reviewer_id=self.users['kemi'].pk,
                        comparison_reviewer_role='PMO Lead')
        reviewer = 'the PMO Lead compares the plan with the signed SOW'
        try:
            with transaction.atomic():
                self.activate(case, draft_operator_policy, CRITERIA, criteria, owner)
        except ValidationError:
            # The PMO Lead's role does not yet hold `planning.compare`: no comparison reviewer is named, so planning
            # stops at the signed-SOW comparison instead of naming someone who cannot record it.
            self.activate(case, draft_operator_policy, CRITERIA, examples['criteria'], owner)
            reviewer = ('planning held: the PMO Lead cannot yet compare the plan with the signed SOW (planning.compare), '
                        'so no comparison reviewer is named')
        owners = {'scope': seed.users['placeholder_po'], 'estimates': seed.users['placeholder_eng']}
        for person in owners.values():
            self.grant(case, person, ['case.read', 'approval.read', 'approval.contract', 'approval.verify',
                                      'approval.receive'])
        routes, contracts = approval['routes'], approval['contracts']
        route, contract = routes['routes'][0], contracts['contracts'][0]
        routes['routes'], contracts['contracts'] = [], []
        for name, kind in planning.SUBJECTS.items():
            routes['routes'].append(dict(
                route, kind=kind, gate_kind=None, source_owner=planning.OWNER_ROLES[name], owner_id=owners[name].pk,
                owner_role=planning.OWNER_ROLES[name], source_actor_ref=f'synthetic-{name}', system=PLANNING_SYSTEMS[name]))
            contracts['contracts'].append(dict(contract, kind=kind, contract_evidence_id=owner.pk, required_subject_fields=[]))
        for component, value in ((ROUTES, routes), (CONTRACTS, contracts)):
            self.activate(case, draft_approval_policy, component, value, owner)
        for name, person in owners.items():
            source_read = 'approval.source.read:' + PLANNING_SYSTEMS[name]
            for user in (person, admin(), self.users['tunde']):
                self.grant(case, user, [source_read])
            proof = add_evidence(admin(), case.pk, 'approval_contract_review',
                                 f'{planning.OWNER_ROLES[name]} accepts the evidence contract (placeholder owner). {LABEL}.',
                                 'synthetic:psl-demo')
            approvals.review_contract(person, case.pk, planning.SUBJECTS[name], proof.pk)
        self.log(f'planning: {reviewer}; department decisions come from the D-214 placeholder owners')

    def signature_contract(self, case, seed, owner):
        """How the client's SOW signature is recorded: a human-verified reference, recorded by staff."""
        from apps.core.services import add_evidence
        if active_value('D11.client_signature_contract', case) is not None:
            return
        # The product requirements document and its own signature, which staff record with the client's SOW signature.
        add_evidence(admin(), case.pk, 'prd', f'{PROJECT}: product requirements document (demo record). {LABEL}.',
                     'synthetic:psl-demo')
        add_evidence(admin(), case.pk, 'signature', f'{PROJECT}: the client signature on the PRD (demo record). {LABEL}.',
                     'synthetic:psl-demo')
        identity = add_evidence(admin(), case.pk, 'client_identity', f'{CLIENT} representative (synthetic). {LABEL}.',
                                'synthetic:psl-demo')
        seed.artifact(case, owner, 'D11.client_signature_contract', 'schema:psl/client-signature-contract/v1', {
            'parties': [{'party_ref': 'synthetic-client', 'display_name': f'{CLIENT} representative (demo)',
                         'identity_evidence_id': identity.pk, 'documents': ['sow', 'prd']}],
            'methods': ['synthetic-reviewed-file'], 'assurance': 'human_verified_reference_only',
            'unchanged_prd_signature_reuse': 'unconfigured', 'applicability': 'client_project',
            'signature_requirement': 'required', 'scope_evidence_id': None, 'allow_synthetic': True})
        self.log('client signature contract: staff record a human-verified signature reference')

    def billing_terms(self, case):
        """Contract coverage and three gross stages (8,000,000 NGN), billed at the signed SOW, UAT sign-off and go-live.

        The contract version binds the signed SOW, so it can only be set once the client has signed: run the command again
        after the signature is recorded and it adds that binding.
        """
        from apps.core.services import add_evidence
        from apps.finance import billing
        from apps.finance.models import BillingCoverage
        from apps.pmo.models import Baseline
        from apps.policy.finance_drafts import draft_finance_policy
        cover = BillingCoverage.objects.filter(case=case).order_by('-version', '-pk').first()
        if cover is None:
            proof = add_evidence(admin(), case.pk, 'billing_coverage', f'{PROJECT} contract coverage in gross Naira. {LABEL}.',
                                 'synthetic:psl-demo')
            start = timezone.now().date()
            cover = billing.register_coverage(admin(), case.pk, 'ikoyi-fleet-app', 'ikoyi-logistics', 'fleet-app',
                                              'sow-ikoyi-v1', 'NGN', GROSS, f'{start:%Y-%m}', f'{start.year + 1}-{start:%m}',
                                              'partial', proof.pk, self.rev(case))
        terms = [('D12.currency_amount_basis', {'coverage_id': cover.pk, 'currency': 'NGN', 'amount_basis': GROSS,
                                                'contract_value': CONTRACT_VALUE, 'decimal_places': 2}),
                 ('D12.stage_terms', [{'coverage_id': cover.pk, 'stage': stage, 'amount': amount, 'due_date': due}
                                      for stage, amount, due in STAGES]),
                 ('D12.uat_billing_predicate_ref', {'coverage_id': cover.pk, 'stage': 'uat',
                                                    'milestone_name': 'UAT sign-off'}),
                 ('D12.completion_billing_predicate_ref', {'coverage_id': cover.pk, 'stage': 'completion',
                                                           'milestone_name': 'Go-live'})]
        signed = Baseline.objects.filter(case=case, signed__isnull=False).select_related('signed').order_by('-pk').first()
        if signed is not None:
            terms.insert(0, ('D12.contract_version_ref', {'coverage_id': cover.pk, 'signed_evidence_id': signed.signed_id,
                                                          'signed_sha256': signed.signed.sha256}))
        terms = [(component, value) for component, value in terms if active_value(component, case) is None]
        if not terms:
            return
        owner = add_evidence(admin(), case.pk, 'policy_decision', f'Demo billing terms: an {CONTRACT_VALUE} NGN contract in '
                             f'three gross stages (30 / 42.5 / 27.5 per cent). {LABEL}, not PSL policy.', 'synthetic:psl-demo')
        for component, value in terms:
            self.activate(case, draft_finance_policy, component, value, owner)
        self.log('billing: ' + ', '.join(component for component, _ in terms) + f' ({CONTRACT_VALUE} NGN gross: '
                 + ' / '.join(amount for _, amount, _ in STAGES) + ')')
        if signed is None:
            self.log('billing: the contract version binds the signed SOW; run this command again once the client has signed')

    def invoice_rules(self, case):
        """The invoice route Lagoon's milestone invoices take: the register recipient, duplicate rule, Finance review
        route and the people accountable for it (Ada owns the process; the set-up account resolves governance)."""
        from apps.core.services import add_evidence
        from apps.policy.factory_routing_validators import COMPONENT as RESPONSIBILITY, OWNERS
        from apps.policy.finance_drafts import draft_finance_policy
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import active_component, reference_values
        from ._psl_demo_finance_values import RECIPIENT
        template = Case.objects.get(tenant=TENANT, synthetic=True, title=INVOICE_TEMPLATE)
        recipient = get_user_model().objects.get(username=RECIPIENT)
        if active_value(RESPONSIBILITY, case) is not None:
            return

        def current(component, project):
            return reference_values(active_component(component, project))

        self.grant(case, recipient, ['finance.invoice.receive'])
        owner = add_evidence(admin(), case.pk, 'policy_decision', 'Demo invoice route: drafted in gross Naira, reviewed by '
                             f'Finance, recorded in the invoice register. {LABEL}, not PSL policy.', 'synthetic:psl-demo')
        matrix = current('D05.decision_action_matrix', case)[0]
        for draft, component, value in (
                (draft_finance_policy, 'D08.adapter_contract_ref',
                 dict(current('D08.adapter_contract_ref', template)[0], recipient_id=recipient.pk)),
                (draft_finance_policy, 'D08.duplicate_correction_rules',
                 current('D08.duplicate_correction_rules', template)[0]),
                (draft_finance_policy, 'D05.decision_action_matrix',
                 dict(matrix, finance=current('D05.decision_action_matrix', template)[0]['finance'])),
                (draft_operator_policy, RESPONSIBILITY, {**current(RESPONSIBILITY, template)[0],
                                                         **{name: self.users['ada'].pk for name in OWNERS},
                                                         'governance_resolver_id': admin().pk})):
            self.activate(case, draft, component, value, owner)
        self.log('invoice route: as Lagoon (Finance review, invoice register, Ada accountable)')

    # -- the template costing rule (D-214) -------------------------------------------------------------------------------

    def costing_rule(self, case):
        """The template costing rule, confirmed by its named owners (Kemi the rule, Ada the price check).

        Its own step: when the owners' role does not yet count for the confirmation, it is reported and the rest of the
        setup stays; a later run adds it.
        """
        from apps.policy.costing_validators import COMPONENT
        from apps.policy.models import Configuration
        # Made once: the rule stays the project's even while its owners' role does not count for a current check.
        if Configuration.objects.filter(case=case, component=COMPONENT).exists():
            return
        seed = self.seed(case)
        seed.e = {KEY: self.evidence(case)}
        try:
            with transaction.atomic():
                seed.template_costing(KEY)
        except (PermissionDenied, ValidationError) as exc:
            self.log(f'costing rule held: {type(exc).__name__}: {str(exc)[:200]}. Run this command again once the '
                     'costing rule owners may confirm it.')
            return
        self.log('costing rule: the template rule (D-214), confirmed by Kemi (rule) and Ada (price check)')

    def costing_intake(self, case):
        """Once the bid is won and the costing rule is in place, the PM's costing intake: the sources the costing line starts
        from (the won bid's proposal, the estimates, plan, SOW template and the template rule's inputs).

        No screen records this intake yet, so a run of this command after the bid is won records it for the PM, as the seed
        does for Kora and Lagoon. It starts nothing: the PM starts the costing line from Start work.
        """
        from adapters.commercial_intake import FIELDS
        from apps.documents.models import Template
        from apps.pmo import commercial_intake
        from apps.pmo.models import CommercialCase, RFPDisposition
        from apps.policy.costing_validators import COMPONENT
        rule = active_value(COMPONENT, case)
        if (rule is None or commercial_intake.latest(case) is not None
                or not RFPDisposition.objects.filter(rfp__case=case, kind='route_a').exists()):
            return
        e = self.evidence(case)
        sources = dict.fromkeys(FIELDS)
        sources.update({name: e[name].pk for name in commercial_intake.PUBLIC})
        sources.update(
            predecessor_id=CommercialCase.objects.filter(case=case).values_list('current_id', flat=True).first(),
            inputs=Evidence.objects.filter(case=case, kind='p14_inputs').order_by('-pk').values_list('pk', flat=True).first(),
            rule_id=rule['rule_id'], oracle_id=rule['oracle_id'], context_id=e['requirements'].pk,
            template_id=Template.objects.filter(case=case, name='Project SOW').order_by('-pk').values_list('pk', flat=True).first())
        commercial_intake.capture(self.users['tunde'], case.pk, sources, None, self.rev(case))
        self.log('costing intake recorded for the PM (no screen yet): start the costing line from Start work')

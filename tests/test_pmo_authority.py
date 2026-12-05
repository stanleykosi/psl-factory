"""Design engineer decisions: the commercial approvals are PM, then PMO Lead, then Finance, then CEO (5 Dec 2026,
superseding the 3 Dec three-approval chain); the planning department owners, who cannot sign in, have their source
decisions recorded by the PM with proof.

Real services and PostgreSQL. The demo-level walks (Kora, Agege, the PSL leadership reports) are in test_seed_demo_lines.
"""
from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.pmo import approvals, commercial, staff_records
from apps.pmo.models import CommercialDecision, CommercialDocumentBinding
from apps.policy.services import decision_authority
from tests import planning_helpers
from tests import test_commercial_changes as ch
from tests.document_helpers import artifact
from tests.helpers import rev


class CommercialOrderTests(TestCase):
    """5 Dec 2026 (design engineer): PM, then PMO Lead, then Finance, then CEO last."""

    def setUp(self):
        self.actor, self.case, self.e, self.template = ch.fixture()
        self.proposal = ch.proposal(self.actor, self.case, self.e)

    def decide(self, role, verdict='approve', actor=None):
        return commercial.decide_proposal(actor or self.actor, self.case.pk, self.proposal.pk, role, verdict,
                                          f'{role} reviewed the exact costing', rev(self.case))

    def test_the_chain_is_pm_then_pmo_lead_then_finance_then_ceo(self):
        self.assertEqual(commercial.ROLES, ['PM', 'PMO Lead', 'Finance', 'CEO'])
        self.assertEqual(commercial.RFP_ROLES, ['PM', 'Head of PMO', 'Finance', 'CEO'])
        for early in ('PMO Lead', 'Finance', 'CEO'):
            with self.assertRaises(ValidationError):
                self.decide(early)
        self.decide('PM')
        for early in ('Finance', 'CEO'):
            with self.assertRaisesMessage(ValidationError, 'Current commercial approvals missing: PMO Lead'):
                self.decide(early)
        self.decide('PMO Lead')
        # The CEO decides only after Finance.
        with self.assertRaisesMessage(ValidationError, 'Current commercial approvals missing: Finance'):
            self.decide('CEO')
        self.decide('Finance')
        with self.assertRaises(ValidationError):
            commercial.draft_submission(self.actor, self.case.pk, self.proposal.pk, self.template.pk, rev(self.case))
        self.decide('CEO')
        self.assertEqual([row.role for row in self.proposal.decisions.order_by('pk')], commercial.ROLES)
        self.assertEqual(len(commercial.valid_approvals(self.proposal)), 4)
        version = commercial.draft_submission(self.actor, self.case.pk, self.proposal.pk, self.template.pk,
                                              rev(self.case))
        self.assertEqual(CommercialDocumentBinding.objects.get(version=version).decision_ids,
                         list(self.proposal.decisions.order_by('pk').values_list('pk', flat=True)))

    def test_finance_return_sends_the_revision_back_for_rework(self):
        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'Finance', 'actions': ['return', 'reject']}]}, self.e['policy_decision'])
        self.decide('PM')
        self.decide('PMO Lead')
        self.decide('Finance', 'return')
        self.assertTrue(commercial.terminal(self.proposal))
        with self.assertRaisesMessage(ValidationError, 'A closed proposal requires a new revision'):
            self.decide('CEO')
        with self.assertRaises(ValidationError):
            commercial.valid_approvals(self.proposal)

    def test_finance_needs_its_own_d05_authority(self):
        """Finance's authority is the D05 'Finance' assignment, like the other approvals."""
        from django.contrib.auth import get_user_model
        from apps.identity.models import Grant
        other = get_user_model().objects.create_user('finance-without-assignment')
        Grant.objects.bulk_create([Grant(case=self.case, user=other, action=action)
                                   for action in ('case.read', 'commercial.decide', 'commercial.read')])
        self.decide('PM')
        self.decide('PMO Lead')
        with self.assertRaises(PermissionDenied):
            self.decide('Finance', actor=other)
        self.assertFalse(self.proposal.decisions.filter(role='Finance').exists())

    def test_head_of_pmo_is_no_longer_a_project_commercial_role(self):
        self.decide('PM')
        with self.assertRaisesMessage(ValidationError, 'Unsupported commercial role'):
            self.decide('Head of PMO')

    def test_staff_never_approve_their_own_preparation_nor_twice(self):
        self.decide('PM')
        with patch('apps.identity.factory_access.role_managed', return_value=True):
            with self.assertRaisesMessage(PermissionDenied, 'You prepared this proposal or its costing'):
                self.decide('PMO Lead')
        self.assertEqual(self.proposal.decisions.count(), 1)
        # Someone who did not prepare it but already approved it in another role is refused too, Finance included.
        self.proposal.actor_id = None
        with patch('apps.identity.factory_access.role_managed', return_value=True):
            for role in ('PMO Lead', 'Finance', 'CEO'):
                with self.assertRaisesMessage(PermissionDenied, 'You already approved this proposal as PM'):
                    commercial.independence(self.actor, self.proposal, role)

    def test_the_finance_lead_reads_and_decides_commercial_proposals_through_her_role(self):
        from apps.identity.factory_access import LEAD_ACTIONS
        from apps.identity.services import require
        from tests.helpers import admit_department
        self.assertLessEqual({'commercial.read', 'commercial.decide', 'costing.read'}, LEAD_ACTIONS['finance-lead'])
        lead, _ = admit_department(self.actor, self.case, 'finance-lead')
        for action in ('commercial.read', 'commercial.decide', 'costing.read'):
            require(lead, self.case, action)

    def test_a_proposal_fully_approved_under_the_three_approval_chain_stays_approved(self):
        """Approved by PM, PMO Lead and CEO before the Finance step took effect: no Finance approval is invented."""
        self.decide('PM')
        self.decide('PMO Lead')
        authority = decision_authority(self.actor, self.case, 'CEO')
        ceo = CommercialDecision.objects.create(revision=self.proposal, role='CEO', verdict='approve',
                                                note='Approved under the earlier chain', actor=self.actor,
                                                authority=authority)
        pm, lead = (self.proposal.decisions.get(role=role).pk for role in ('PM', 'PMO Lead'))
        with self.assertRaisesMessage(ValidationError, 'Current commercial approvals missing: Finance'):
            commercial.valid_approvals(self.proposal)
        later = timezone.now() + timedelta(hours=1)
        with patch('apps.pmo.commercial.cutover', return_value=later):
            self.assertEqual(commercial.required_roles(self.proposal), ['PM', 'PMO Lead', 'CEO'])
            self.assertEqual(commercial.valid_approvals(self.proposal), [pm, lead, ceo.pk])
            version = commercial.draft_submission(self.actor, self.case.pk, self.proposal.pk, self.template.pk,
                                                  rev(self.case))
            binding = CommercialDocumentBinding.objects.get(version=version)
            self.assertEqual(binding.decision_ids, [pm, lead, ceo.pk])
            self.assertEqual(commercial.bound_approvals(binding), [pm, lead, ceo.pk])
            self.assertFalse(self.proposal.decisions.filter(role='Finance').exists())

    def test_a_proposal_only_partly_approved_before_the_change_now_needs_finance_before_the_ceo(self):
        self.decide('PM')
        self.decide('PMO Lead')
        with patch('apps.pmo.commercial.cutover', return_value=timezone.now() + timedelta(hours=1)):
            self.assertEqual(commercial.required_roles(self.proposal), commercial.ROLES)
            with self.assertRaisesMessage(ValidationError, 'Current commercial approvals missing: Finance'):
                self.decide('CEO')
            self.decide('Finance')
            self.decide('CEO')
            self.assertEqual(len(commercial.valid_approvals(self.proposal)), 4)

    def test_a_statement_drafted_under_the_earlier_four_approval_chain_stays_current(self):
        """Delta and Lagoon were signed under PM, Head of PMO, CEO, PMO Lead; their recorded approvals keep counting."""
        self.decide('PM')
        authority = decision_authority(self.actor, self.case, 'Head of PMO')
        head = CommercialDecision.objects.create(revision=self.proposal, role='Head of PMO', verdict='approve',
                                                 note='Approved under the earlier chain', actor=self.actor,
                                                 authority=authority)
        ceo = CommercialDecision.objects.create(revision=self.proposal, role='CEO', verdict='approve',
                                                note='Approved under the earlier chain', actor=self.actor,
                                                authority=decision_authority(self.actor, self.case, 'CEO'))
        self.decide('PMO Lead')
        pm, lead = (self.proposal.decisions.get(role=role).pk for role in ('PM', 'PMO Lead'))
        with patch('apps.pmo.commercial.cutover', return_value=timezone.now() + timedelta(hours=1)):
            version = commercial.draft_submission(self.actor, self.case.pk, self.proposal.pk, self.template.pk,
                                                  rev(self.case))
            binding = CommercialDocumentBinding.objects.get(version=version)
            self.assertEqual(binding.decision_ids, [pm, lead, ceo.pk])
            legacy = CommercialDocumentBinding(version=version, revision=self.proposal,
                                               decision_ids=[pm, head.pk, ceo.pk, lead])
            self.assertEqual(commercial.bound_approvals(legacy), legacy.decision_ids)
            # A recorded set that misses a current role does not count.
            partial = CommercialDocumentBinding(version=version, revision=self.proposal,
                                                decision_ids=[pm, head.pk, ceo.pk])
            self.assertIsNone(commercial.bound_approvals(partial))
        # After the change the same recorded set lacks the Finance approval.
        self.assertIsNone(commercial.bound_approvals(legacy))


class PlanningStaffRecordTests(TestCase):
    """The PM records what a department owner with no sign-in decided, with proof; it reads "Recorded by X for Y"."""

    def setUp(self):
        self.f = planning_helpers.fixture(configured=True)
        self.pm, self.case = self.f['a'], self.f['c']
        self.proof = add_evidence(self.pm, self.case.pk, 'client_feedback', 'Email from the Product Owner',
                                  'synthetic:staff-record')

    def record(self, key='scope', **changes):
        values = {'verdict': 'accepted', 'reported_by': 'Bola Ade', 'received_via': 'email',
                  'reported_at': timezone.now().isoformat(), 'evidence_id': self.proof.pk,
                  'note': 'The Product Owner accepted the scope by email.', **changes}
        return staff_records.record_department_decision(self.pm, self.case.pk, self.f['pair']['requests'][key],
                                                        expected=rev(self.case), **values)

    def test_the_pm_records_the_owner_decision_and_it_counts_as_the_owner_source(self):
        observation = self.record()
        self.assertEqual((observation.actor_id, observation.status), (self.pm.pk, 'referenced'))
        data = staff_records.observation_facts(observation)
        self.assertEqual((data['for_role'], data['reported_by'], data['received_via'], data['evidence_id']),
                         ('Product Owner', 'Bola Ade', 'email', self.proof.pk))
        self.assertEqual(approvals.current_observation(observation).pk, observation.pk)
        receipt = observation.receipt
        self.assertEqual((receipt.payload['decision'], receipt.payload['source_owner']), ('accepted', 'Product Owner'))
        rows = staff_records.department_records(self.case, [receipt.request])
        self.assertEqual(rows[0]['label'], f'Recorded by {staff_records.person_name(self.pm)} for Product Owner')
        # The database guard (workflows 0112) accepts the recorded decision as the department's current source.
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_progress_department(%s,%s,%s)', [observation.pk, self.pm.pk, 'Product Owner'])
            self.assertIs(cursor.fetchone()[0], True)
            cursor.execute('SELECT psl_progress_department(%s,%s,%s)', [observation.pk, self.pm.pk, 'Engineering Lead'])
            self.assertIs(cursor.fetchone()[0], False)

    def test_refusals(self):
        with self.assertRaisesMessage(ValidationError, 'You cannot record yourself'):
            self.record(reported_by=staff_records.person_name(self.pm))
        with self.assertRaisesMessage(ValidationError, 'Choose the decision that was reported'):
            self.record(verdict='approve')
        with self.assertRaises(ValidationError):
            self.record(reported_at=(timezone.now() + timedelta(hours=1)).isoformat())
        with self.assertRaisesMessage(ValidationError, 'Attach the proof'):
            self.record(evidence_id=0)
        owner = self.f['owners']['scope']
        owner.set_password('can-sign-in-now')
        owner.save()
        with self.assertRaisesMessage(ValidationError, 'The Product Owner can sign in'):
            self.record()
        owner.set_unusable_password()
        owner.save()
        # The owner never records on their own behalf through this path.
        with self.assertRaises(PermissionDenied):
            staff_records.record_department_decision(
                owner, self.case.pk, self.f['pair']['requests']['scope'], 'accepted', 'Bola Ade',
                timezone.now().isoformat(), 'email', self.proof.pk, 'Owner as recorder', rev(self.case))
        self.assertFalse(approvals.ApprovalObservation.objects.filter(receipt__request__case=self.case).exists())

    def test_a_recorded_decision_stops_counting_when_the_recorder_loses_the_pm_role(self):
        observation = self.record()
        from apps.policy.models import RegisteredReference
        from tests.helpers import activate
        refs = list(RegisteredReference.objects.filter(case=self.case, schema_ref='schema:psl/role-assignment/v1')
                    .exclude(content__role='PM').values_list('ref', flat=True))
        activate(self.pm, self.case, 'D05.role_principal_assignments', refs, self.f['e']['policy_decision'])
        with self.assertRaises((PermissionDenied, ValidationError)):
            approvals.current_observation(observation)

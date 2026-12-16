from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.test import TestCase

from apps.core.services import add_evidence
from apps.finance.models import BillingPreparation, Invoice
from apps.identity.models import Grant
from apps.pmo.change_execution import record_execution
from apps.pmo.change_stage_links import record
from apps.pmo.changes import log_change
from apps.pmo.models import ChangeMilestoneLink
from tests.billing_helpers import coverage, policy, stage_policy
from tests.helpers import rev
from tests import test_commercial_changes as native


class ChangeMilestoneLinkTests(TestCase):
    assessments = native.ControlledChangeTests.assessments

    def setUp(self):
        native.ControlledChangeTests.setUp(self)
        self.coverage = coverage(self.actor, self.case)
        stage_policy(self.actor, self.case, self.coverage, self.e['signature'])
        self.terms = policy(self.actor, self.case, 'D12.stage_terms', [
            {'coverage_id': self.coverage.pk, 'stage': 'uat', 'amount': '17.25', 'due_date': None},
            {'coverage_id': self.coverage.pk, 'stage': 'completion', 'amount': '42.50', 'due_date': None},
        ])
        policy(self.actor, self.case, 'D12.completion_billing_predicate_ref', {
            'coverage_id': self.coverage.pk, 'stage': 'completion', 'milestone_name': 'Go-live',
        })
        self.authorization = native.ChangeExecutionTests.authorized(self)
        self.source_plan = add_evidence(self.actor, self.case.pk, 'plan', 'Owner plan records sample added scope',
                                        'synthetic:milestone-link')
        self.plan = record_execution(self.actor, self.case.pk, self.authorization.pk, 'plan_updated',
                                     self.source_plan.pk, 'Captured exact scope', rev(self.case))
        self.project = f'/api/v1/projects/{self.case.pk}'
        self.milestones = f'{self.project}/money?figure=completion'
        self.link_url = f'{self.project}/change-milestone-link'
        self.client.force_login(self.actor)

    def post(self, stage='completion', expected=None):
        return self.client.post(self.link_url, {
            'stage': stage, 'plan_event_id': self.plan.pk, 'scope_note': 'Sample SMS reminders',
            'revision': rev(self.case) if expected is None else expected,
        }, content_type='application/json')

    def completion(self):
        result = self.client.get(self.milestones)
        self.assertEqual(result.status_code, 200, result.content)
        [stage] = result.json()['items']
        self.assertEqual((stage['key'], stage['currency'], stage['amount']), ('completion', 'NGN', '42.50'))
        return stage

    def reader(self, *actions):
        reader = get_user_model().objects.create_user(username='milestone-reader')
        Grant.objects.bulk_create(Grant(user=reader, case=self.case, action=action)
                                  for action in ('case.read', *actions))
        self.client.force_login(reader)
        return reader

    def test_api_links_signed_stage_and_retains_native_evidence(self):
        url = self.link_url
        options = self.client.get(url).json()
        self.assertTrue(options['can_link'])
        self.assertEqual(options['plans'][0]['id'], self.plan.pk)
        body = {'revision': options['revision'], 'stage': 'completion', 'plan_event_id': self.plan.pk,
                'scope_note': 'Exact sample scope'}
        result = self.client.post(url, body, content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content)
        link = ChangeMilestoneLink.objects.get(pk=result.json()['id'])
        self.assertEqual(link.signed_id, self.e['signature'].pk)
        money = self.client.get(f'/api/v1/projects/{self.case.pk}/money', {'figure': 'completion'})
        self.assertEqual(money.status_code, 200, money.content)
        figure = money.json()['items'][0]
        self.assertEqual(figure['amount'], '42.50')
        self.assertEqual(figure['changes'][0]['link_id'], link.pk)
        self.assertEqual(figure['changes'][0]['note'], 'Exact sample scope')
        self.assertIsNone(figure['changes'][0]['additional_amount'])
        exact = self.client.get(figure['changes'][0]['api_url'])
        self.assertEqual(exact.status_code, 200, exact.content)
        self.assertEqual(exact.json()['id'], self.cv.pk)
        self.assertEqual(self.client.post(url, body, content_type='application/json').status_code, 409)
        self.reader('finance.read', 'change.read')
        self.assertFalse(self.client.get(url).json()['can_link'])
        self.assertEqual(self.client.post(url, {**body, 'revision': rev(self.case)},
                                          content_type='application/json').status_code, 403)

    def test_signed_amount_and_exact_source_survive_native_link_and_are_scoped(self):
        options = self.client.get(self.link_url).json()
        self.assertIn({'value': 'completion', 'label': 'Go-live'}, options['stages'])
        self.assertIn({'id': self.plan.pk, 'label': 'CR-001 · version 1'}, options['plans'])
        self.assertEqual(self.completion()['changes'], [])
        self.assertEqual(self.post().status_code, 200)
        [saved] = ChangeMilestoneLink.objects.filter(case=self.case)
        self.assertEqual((saved.version_id, saved.plan_event_id, saved.original_plan_id, saved.signed_id, saved.terms_id),
                         (self.cv.pk, self.plan.pk, self.source_plan.pk, self.e['signature'].pk, self.terms.pk))
        completion = self.completion()
        [change] = completion['changes']
        self.assertEqual(change['note'], 'Sample SMS reminders')
        self.assertEqual(change['plan_id'], self.source_plan.pk)
        self.assertIsNone(change['additional_amount'])
        self.assertFalse(completion['invoices'])
        self.assertFalse(BillingPreparation.objects.filter(coverage=self.coverage).exists())
        self.assertFalse(Invoice.objects.filter(case=self.case).exists())

        reader = self.reader('finance.read')
        self.assertEqual(self.completion()['changes'], [])
        self.assertEqual(self.client.get(f'{self.project}/milestones/completions').status_code, 403)
        self.assertEqual(self.client.get(self.link_url).status_code, 403)
        self.assertEqual(self.post().status_code, 403)
        Grant.objects.create(user=reader, case=self.case, action='change.read')
        self.assertEqual(self.completion()['changes'], [change])
        self.assertFalse(self.client.get(self.link_url).json()['can_link'])
        self.assertEqual(self.post().status_code, 403)
        Grant.objects.filter(user=reader, case=self.case, action='finance.read').update(active=False)
        self.assertEqual(self.client.get(self.milestones).status_code, 404)

    def test_stale_revision_plan_and_wrong_original_proof_cannot_repoint_history(self):
        old_revision = rev(self.case) - 1
        self.assertEqual(self.post(expected=old_revision).status_code, 409)
        self.assertFalse(ChangeMilestoneLink.objects.filter(case=self.case).exists())
        incorrect = add_evidence(self.actor, self.case.pk, 'plan', 'Another unbound project plan', 'synthetic:unbound')
        with self.assertRaises(DatabaseError), transaction.atomic():
            ChangeMilestoneLink.objects.create(case=self.case, version=self.cv, plan_event=self.plan,
                original_plan=incorrect, signed=self.e['signature'], coverage=self.coverage, terms=self.terms,
                stage='completion', scope_note='Wrong proof', actor=self.actor)
        self.assertEqual(self.post().status_code, 200)
        [saved] = ChangeMilestoneLink.objects.filter(case=self.case)
        with self.assertRaisesMessage(ValidationError, 'already has a milestone link'):
            record(self.actor, self.case.pk, stage='uat', plan_id=self.plan.pk, scope_note='Move', expected=rev(self.case))
        with self.assertRaises(DatabaseError), transaction.atomic():
            ChangeMilestoneLink.objects.filter(pk=saved.pk).update(stage='uat')

        log_change(self.actor, self.case.pk, self.cv.change.reference, 'Normal', 'Delivery', 'New exact scope',
                   'New owner version', self.source.pk, rev(self.case))
        with self.assertRaisesMessage(ValidationError, 'latest plan for a current change'):
            record(self.actor, self.case.pk, stage='completion', plan_id=self.plan.pk,
                   scope_note='Use the old plan anyway', expected=rev(self.case))
        self.assertEqual(self.completion()['changes'], [])
        self.assertEqual(ChangeMilestoneLink.objects.get(pk=saved.pk).stage, 'completion')

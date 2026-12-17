"""An independent named resolver opens the next native Finance decision without approving it."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Case
from apps.finance.models import InvoiceIssue, InvoiceJob, InvoiceReview
from apps.identity import staff
from apps.identity.models import Grant
from apps.policy.models import Configuration
from apps.policy.services import active_component
from apps.workflows import factory
from apps.workflows.models import FactoryWork, HumanTask, TaskEvent
from tests import railway_admitted_schedule_seed as admissions
from tests import railway_invoice_owner_needed_seed as seed
from tests.helpers import rev
from tests.test_staff_profiles import configured


@patch.object(admissions, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admissions, 'ADMISSION_PROFILE', 'sample-reader')
class InvoiceOwnerNeededSeedTests(TestCase):
    def test_governed_nomination_and_recheck_keep_invoice_decision_separate(self):
        self.assertEqual(connection.vendor, 'postgresql')
        existing = configured()
        origin = existing['scopes'][0]['case']
        resolver = get_user_model().objects.create_user(seed.TRIAL)
        invitation, token = staff.invite(existing['actor'], origin.pk, 'sample-invited-owner-needed-reader',
            'Sample project reader', 'sample-owner-needed-reader@example.invalid', ['case.read'],
            rev(origin), profile_key='sample-reader')
        reader = staff.accept(token, 'Synthetic!invoice.owner.629')
        previous = set(Grant.objects.filter(user=reader).values_list('case_id', 'action', 'active'))
        with self.assertRaisesMessage(RuntimeError, 'No exact matching accepted synthetic invitation'):
            seed.prepare(invitation.pk + 1_000, reader.pk)
        self.assertFalse(Case.objects.filter(pk=seed.CASE_ID).exists())
        sample = seed.prepare(invitation.pk, reader.pk)
        self.assertEqual(seed.prepare(invitation.pk, reader.pk), dict(sample, preserved=True))
        case = Case.objects.get(pk=sample['case'])
        work = FactoryWork.objects.get(pk=sample['work'], case=case)
        task = HumanTask.objects.get(pk=sample['task'], case=case)
        self.assertEqual((work.status, work.actor_id, task.claimed_by_id), ('owner_needed', sample['worker'], None))
        self.assertFalse(work.actor.has_usable_password())
        self.assertEqual(set(Grant.objects.filter(user=reader).exclude(case=case)
                             .values_list('case_id', 'action', 'active')), previous)
        from django.utils import timezone
        from apps.policy.factory_routing_validators import METHOD_V3
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import reference_values
        from tests import current_factory_checks as api
        path = f'work/{work.pk}/information/{task.pk}'
        claim = {'action': 'claim', 'task_revision': task.revision}

        self.client.force_login(reader)
        self.assertEqual(api.read(self, f'work/{work.pk}')['state'], 'owner_needed')
        self.assertFalse(api.read(self, path)['can_claim'])
        config_path = f'setup/{case.pk}/policy-configurations'
        api.read(self, config_path, status=403)
        self.client.force_login(resolver)
        self.assertFalse(api.read(self, path)['can_claim'])
        api.send(self, path, claim, status=403)
        routing = dict(reference_values(active_component(seed.COMPONENT, case))[0])
        fields = dict(sample['nomination_fields'])
        evidence_id = fields.pop('evidence')
        routing.update(method=METHOD_V3, **fields)
        draft_operator_policy(resolver, case.pk, seed.COMPONENT, routing, evidence_id, timezone.now())
        current = Configuration.objects.filter(case=case, component=seed.COMPONENT).latest('pk')
        self.assertNotEqual(current.pk, sample['initial_configuration'])
        for state in ('validated', 'active'):
            api.policy_review(self, case, current, state)
        self.assertEqual(active_component(seed.COMPONENT, case).pk, current.pk)
        self.assertTrue(api.read(self, path)['can_claim'])
        api.send(self, path, claim)
        task.refresh_from_db()
        recheck = {'action': 'recheck', 'task_revision': task.revision, 'reason': sample['recheck_reason']}
        review_grant = Grant.objects.filter(case=case, user=resolver, action='finance.invoice.review')
        review_grant.update(active=False)
        api.send(self, path, recheck, status=422)
        task.refresh_from_db()
        self.assertEqual(task.status, 'open')
        review_grant.update(active=True)
        api.send(self, path, recheck)
        event = TaskEvent.objects.get(task=task, actor=resolver, action='factory.owners_rechecked')
        self.assertFalse(event.data['approval_granted'])
        work.refresh_from_db()
        self.assertEqual((work.status, work.invoice_id, work.invoice.sha256),
                         ('ready', sample['invoice'], sample['invoice_sha256']))
        self.assertEqual(seed.prepare(invitation.pk, reader.pk)['task_status'], 'completed')
        factory.run_until_wait(work.pk)
        fresh = HumanTask.objects.get(case=case, context__work=work.pk, kind='factory_review', status='open')
        self.assertEqual(fresh.context['packet']['invoice'], sample['invoice'])
        self.assertIsNone(fresh.claimed_by_id)
        self.assertFalse(InvoiceReview.objects.filter(invoice__case=case).exists())
        self.assertFalse(InvoiceJob.objects.filter(invoice__case=case).exists())
        self.assertFalse(InvoiceIssue.objects.filter(invoice__case=case).exists())

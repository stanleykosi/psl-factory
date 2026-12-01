"""An HR staff member the payroll access rule names reaches the payroll source endpoints without a raw case grant."""
from django.test import TestCase

from apps.identity.models import Grant
from apps.policy.payroll_validators import ACCESS
from tests.payroll_helpers import fixture, policy
from tests.process_role_helpers import role_accounts


class PayrollReaderWorkspaceTests(TestCase):
    def setUp(self):
        self.f = fixture()
        self.hr = role_accounts(self.f['case'])['hr']
        Grant.objects.filter(user=self.hr).delete()
        f = self.f
        self.urls = [f'/api/v1/projects/{f["case"].pk}/payroll/requests',
                     f'/api/v1/projects/{f["case"].pk}/payroll/requests/{f["request"].pk}/start-choices']

    def statuses(self):
        self.client.force_login(self.hr)
        return [self.client.get(url).status_code for url in self.urls]

    def test_an_unnamed_hr_member_still_gets_not_found(self):
        self.assertEqual(self.statuses(), [404, 404])

    def test_a_named_hr_reader_with_no_raw_grants_reads_both_endpoints(self):
        access = dict(self.f['config']['access'], reader_ids=[*self.f['config']['access']['reader_ids'], self.hr.pk])
        policy(self.f, ACCESS, access)
        self.assertFalse(Grant.objects.filter(user=self.hr).exists())
        self.assertEqual(self.statuses(), [200, 200])

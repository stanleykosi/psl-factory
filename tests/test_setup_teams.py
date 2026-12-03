from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from apps.core.factory_api.urls import contract
from apps.identity.team_models import StaffTeam
from jsonschema import Draft202012Validator, FormatChecker

from tests.test_primary_roles import fixture


class SetupTeamTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root, cls.admin, cls.authority, cls.case, cls.other, cls.people = fixture()

    def call(self, user, url, data=None):
        self.client.force_login(user)
        full = f'/api/v1/setup/{self.case.pk}{url}'
        return (self.client.post(full, data, content_type='application/json') if data is not None else self.client.get(full))

    def valid(self, response, method, status):
        self.assertEqual(response.status_code, status, response.content[:500])
        schema = contract()['paths']['/api/v1/setup/{case_id}/teams'][method]['responses'][str(status)]['content']['application/json']['schema']
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(response.json())
        return response.json()

    def test_admin_creates_and_reads_teams_by_department(self):
        made = self.valid(self.call(self.admin, '/teams', {'role': 'pmo-lead', 'name': 'Delivery north'}), 'post', 201)
        self.assertEqual((made['department'], made['name'], made['members']), ('Project management', 'Delivery north', []))
        self.assertTrue(StaffTeam.objects.filter(case=self.case, pk=made['id'], actor=self.admin).exists())
        read = self.valid(self.call(self.admin, '/teams'), 'get', 200)
        self.assertEqual([t['name'] for t in read['teams']], ['Delivery north'])
        self.assertEqual([d['role'] for d in read['departments']], ['pmo-lead', 'finance-lead', 'hr', 'admin'])

    def test_duplicate_name_and_unknown_department_are_refused(self):
        self.call(self.admin, '/teams', {'role': 'hr', 'name': 'People'})
        again = self.call(self.admin, '/teams', {'role': 'hr', 'name': 'people'})
        self.assertEqual(again.status_code, 422)
        self.assertEqual(self.call(self.admin, '/teams', {'role': 'ceo', 'name': 'Board'}).status_code, 422)
        self.assertEqual(StaffTeam.objects.filter(case=self.case).count(), 1)

    def test_someone_without_admin_authority_can_neither_read_nor_create(self):
        outsider = self.people['pmo-lead']
        self.assertEqual(self.call(outsider, '/teams').status_code, 403)
        self.assertEqual(self.call(outsider, '/teams', {'role': 'hr', 'name': 'Sneaky'}).status_code, 403)
        self.assertFalse(StaffTeam.objects.filter(case=self.case).exists())

    def test_invitation_returns_a_frontend_join_path_for_a_new_team_lead(self):
        team = self.valid(self.call(self.admin, '/teams', {'role': 'finance-lead', 'name': 'Billing'}), 'post', 201)
        options = self.call(self.admin, '/invitations').json()
        sent = self.call(self.admin, '/invitations', {
            'revision': options['revision'], 'name': 'New Lead', 'username': 'new-lead', 'email': 'new.lead@example.test',
            'authority_id': options['authority_id'], 'membership_id': None, 'role': 'finance-lead', 'mode': 'lead',
            'team_id': team['id'], 'preceding_id': None})
        self.assertEqual(sent.status_code, 201, sent.content[:500])
        link = sent.json()['join_url']
        self.assertRegex(link, r'^/staff/join#[A-Za-z0-9_-]{43}$')
        self.assertIn('Billing', sent.json()['invitation']['access'])

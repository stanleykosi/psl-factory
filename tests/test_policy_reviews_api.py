from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.role_assignments import COMPONENT
from apps.policy.services import decision_authority, resolve
from tests.helpers import admit_department, rev, setup_case


class PolicyReviewApiTests(TestCase):
    def test_scoped_appointment_draft_review_and_revocation(self):
        preparer, case = setup_case(username='sample-appointment-preparer')
        reviewer = get_user_model().objects.create_user('sample-appointment-reviewer')
        nominee = get_user_model().objects.create_user('sample-planning-nominee')
        outsider = get_user_model().objects.create_user('sample-appointment-outsider')
        for action in ('case.read', 'policy.read', 'policy.activate'):
            Grant.objects.create(user=reviewer, case=case, action=action)
        Grant.objects.create(user=nominee, case=case, action='case.read')
        decision = add_evidence(preparer, case.pk, 'policy_decision', 'Synthetic named Planning appointment', 'synthetic:policy-review-api')
        url = f'/api/v1/setup/{case.pk}'
        self.client.force_login(preparer)
        opened = self.client.get(url + '/decision-appointments')
        self.assertEqual(opened.status_code, 200, opened.content)
        self.assertIsNone(opened.json()['latest_id'])
        self.assertIn(nominee.pk, [row['id'] for row in opened.json()['people']])
        draft = {'case_revision': rev(case), 'latest_id': None, 'evidence_id': decision.pk,
                 'effective_from': (timezone.now() - timedelta(seconds=1)).isoformat(),
                 'assignments': [{'user_id': nominee.pk, 'role': 'PMO Lead'}]}
        rejected = self.client.post(url + '/decision-appointments', draft | {
            'assignments': [{'user_id': outsider.pk, 'role': 'PMO Lead'}]}, content_type='application/json')
        self.assertEqual(rejected.status_code, 422, rejected.content)
        response = self.client.post(url + '/decision-appointments', draft, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        version = response.json()
        self.assertEqual(version['state'], 'draft')
        self.assertEqual(resolve(COMPONENT, case).status, 'MISSING')
        self.assertEqual(self.client.post(url + '/decision-appointments', draft, content_type='application/json').status_code, 409)
        review_url = f"{url}/policy-configurations/{version['id']}/review"

        def review(record, action):
            return self.client.post(review_url, {'case_revision': rev(case), 'state_id': record['state_id'],
                'transition': action}, content_type='application/json')

        Grant.objects.filter(case=case, user=preparer, action='policy.activate').update(active=False)
        checked = review(version, 'validated')
        self.assertEqual(checked.status_code, 200, checked.content)
        self.assertEqual(review(checked.json(), 'active').status_code, 403)
        self.client.force_login(reviewer)
        options = self.client.get(url + '/policy-configurations', {'component': COMPONENT}).json()
        self.assertEqual(options['items'][0]['actions'], ['active'])
        self.assertEqual(review(version, 'active').status_code, 409)
        active = review(checked.json(), 'active')
        self.assertEqual(active.status_code, 200, active.content)
        self.assertEqual(decision_authority(nominee, case, 'PMO Lead')[COMPONENT], version['id'])
        self.assertFalse(Grant.objects.filter(case=case, user=nominee, action='delivery.planning_decide').exists())
        self.assertEqual(self.client.get(url + '/decision-appointments').json()['active_id'], version['id'])
        self.assertEqual(review(active.json(), 'revoked').status_code, 200)
        self.assertEqual(resolve(COMPONENT, case).status, 'REVOKED')


class AppointmentPeopleTests(TestCase):
    def setUp(self):
        self.owner, self.case = setup_case(username='sample-who-does-what-owner')
        self.pmo, _ = admit_department(self.owner, self.case, 'pmo-lead')
        self.finance, _ = admit_department(self.owner, self.case, 'finance-lead')
        for person in (self.pmo, self.finance):
            Grant.objects.filter(user=person, case=self.case).delete()
        self.outsider = get_user_model().objects.create_user('sample-who-does-what-outsider')
        self.evidence = add_evidence(self.owner, self.case.pk, 'policy_decision', 'Synthetic named appointment', 'synthetic:who-does-what')
        self.url = f'/api/v1/setup/{self.case.pk}/decision-appointments'

    def body(self, *people):
        return {'case_revision': rev(self.case), 'latest_id': None, 'evidence_id': self.evidence.pk,
                'effective_from': (timezone.now() - timedelta(seconds=1)).isoformat(),
                'assignments': [{'user_id': user.pk, 'role': role} for user, role in people]}

    def test_role_managed_leads_are_offered_and_can_be_appointed_but_an_outsider_cannot(self):
        self.client.force_login(self.owner)
        opened = self.client.get(self.url).json()
        offered = {row['id'] for row in opened['people']}
        self.assertTrue(opened['can_draft'])
        self.assertLessEqual({self.pmo.pk, self.finance.pk}, offered)
        self.assertNotIn(self.outsider.pk, offered)
        refused = self.client.post(self.url, self.body((self.outsider, 'PMO Lead')), content_type='application/json')
        self.assertEqual(refused.status_code, 422, refused.content)
        done = self.client.post(self.url, self.body((self.pmo, 'PMO Lead'), (self.finance, 'Finance')), content_type='application/json')
        self.assertEqual(done.status_code, 201, done.content)

    def test_someone_without_policy_configure_sees_no_people_and_cannot_draft(self):
        reader = get_user_model().objects.create_user('sample-who-does-what-reader')
        for action in ('case.read', 'policy.read'):
            Grant.objects.create(user=reader, case=self.case, action=action)
        self.client.force_login(reader)
        opened = self.client.get(self.url)
        self.assertEqual(opened.status_code, 200, opened.content)
        self.assertFalse(opened.json()['can_draft'])
        self.assertEqual(opened.json()['people'], [])
        refused = self.client.post(self.url, self.body((self.pmo, 'PMO Lead')), content_type='application/json')
        self.assertEqual(refused.status_code, 403, refused.content)

    def test_a_reader_sees_the_names_of_the_people_named(self):
        # 4 Dec 2026: read-only viewers see who is named, not only people who may edit.
        from django.utils import timezone

        from apps.policy.role_assignments import draft
        from apps.policy.services import transition

        config = draft(self.owner, self.case.pk, [{'role': 'PMO Lead', 'user_id': self.pmo.pk}], self.evidence.pk,
                       timezone.now())
        transition(self.owner, config.pk, 'validated')
        transition(self.owner, config.pk, 'active')
        reader = get_user_model().objects.create_user('sample-who-does-what-reader-names')
        for action in ('case.read', 'policy.read'):
            Grant.objects.create(user=reader, case=self.case, action=action)
        self.client.force_login(reader)
        rows = self.client.get(self.url).json()['appointments']
        self.assertEqual([(r['user_id'], r['name']) for r in rows],
                         [(self.pmo.pk, self.pmo.get_full_name() or self.pmo.username)])

    def test_a_two_role_person_returns_their_window_and_a_single_role_person_returns_nulls(self):
        from apps.policy.role_assignments import draft
        from apps.policy.services import transition

        start, end = timezone.now() - timedelta(days=1), timezone.now() + timedelta(days=365)
        window = {'roles': ['PMO Lead', 'Head of PMO'], 'valid_from': start.isoformat(), 'valid_until': end.isoformat()}
        config = draft(self.owner, self.case.pk, [
            {'role': 'PMO Lead', 'user_id': self.pmo.pk, 'eligibility': window},
            {'role': 'Head of PMO', 'user_id': self.pmo.pk, 'eligibility': window},
            {'role': 'Finance', 'user_id': self.finance.pk}], self.evidence.pk, timezone.now())
        transition(self.owner, config.pk, 'validated')
        transition(self.owner, config.pk, 'active')
        self.client.force_login(self.owner)
        rows = {r['user_id']: r for r in self.client.get(self.url).json()['appointments']}
        from django.utils.dateparse import parse_datetime
        both = rows[self.pmo.pk]
        self.assertEqual(both['eligibility'], 'explicit_current')
        self.assertEqual((parse_datetime(both['valid_from']), parse_datetime(both['valid_until'])), (start, end))
        self.assertEqual((rows[self.finance.pk]['valid_from'], rows[self.finance.pk]['valid_until']), (None, None))

    def test_a_team_lead_reads_the_appointments_but_cannot_draft(self):
        # 4 Dec 2026: department leads read the organisation's rules (read-only); drafting still needs policy.configure.
        self.client.force_login(self.pmo)
        opened = self.client.get(self.url)
        self.assertEqual(opened.status_code, 200, opened.content)
        self.assertFalse(opened.json()['can_draft'])
        self.assertEqual(opened.json()['people'], [])
        refused = self.client.post(self.url, self.body((self.pmo, 'PMO Lead')), content_type='application/json')
        self.assertEqual(refused.status_code, 403, refused.content)

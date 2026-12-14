import copy
from django.test import TestCase,Client
from tests.helpers import rev
from apps.identity.models import Grant
from apps.core.models import Audit
from apps.pmo import planning
from tests import planning_helpers as h
from tests.helpers import setup_case

class PlanningCaptureTests(TestCase):
    @classmethod
    def setUpTestData(cls):cls.f=h.fixture()

    def values(self, questions=None):
        f = self.f
        packet = copy.deepcopy(f['payload'])
        packet['questions'] = questions or []
        return dict(action='capture', revision=rev(f['c']), previous_id=f['packet'].pk, packet=packet)

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.f['a'])
        self.url = f"/api/v1/projects/{self.f['c'].pk}/planning"
        self.client.get('/api/v1/session')

    def submit(self, values):
        return self.client.post(self.url, values, content_type='application/json',
                                HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value)

    def test_actual_source_and_contact_selectors_capture_unknowns_without_owner_defaults(self):
        f = self.f
        values = self.values()
        values['packet']['prd_id'] = None
        values['packet']['stakeholders'][0].update(contact_id=f['owners']['scope'].pk, evidence_id=f['e']['requirements'].pk)
        self.assertEqual(self.client.post(self.url, values, content_type='application/json').status_code, 403)
        self.assertEqual(self.submit(values).status_code, 200)
        item,data=planning.packet(f['c']);self.assertNotEqual(item.pk,f['packet'].pk)
        self.assertIsNone(data['payload']['prd_id']);self.assertEqual(data['payload']['stakeholders'][0]['contact_id'],f['owners']['scope'].pk)
        self.assertTrue(all(x['contact_id'] is None for x in data['payload']['stakeholders'][1:]));self.assertEqual(data['payload']['questions'],[])
        self.assertEqual(planning.report(f['a'],f['c'].pk)['status'],'dependent_readiness_held')

    def test_invalid_questions_write_nothing_then_capture_all_questions(self):
        f = self.f
        question={'key':'Q-UI','detail':'Actual typed UI question','state':'unresolved','action_id':None,'evidence_id':f['e']['requirements'].pk}
        values = self.values([question, question])
        before=(f['c'].evidence.count(),Audit.objects.count())
        self.assertEqual(self.submit(values).status_code, 422)
        self.assertEqual(before,(f['c'].evidence.count(),Audit.objects.count()))
        values['packet']['questions'][1] = dict(question, key='Q-SECOND', detail='Second clarification', state='deferred')
        self.assertEqual(self.submit(values).status_code, 200)
        self.assertEqual([x['key'] for x in planning.packet(f['c'])[1]['payload']['questions']],['Q-UI','Q-SECOND'])

    def test_foreign_sources_contacts_private_records_and_invalid_counts_are_held(self):
        from django.contrib.auth import get_user_model
        from apps.core.services import add_evidence
        f = self.f
        other_actor, other = setup_case(username='foreign-form')
        foreign=add_evidence(other_actor,other.pk,'requirements','Foreign source must not appear','synthetic:foreign')
        private=f['packet'];unassigned=get_user_model().objects.create_user('unassigned-form-contact')
        packet = self.values()['packet']
        for changes in [
            {'prd_id': foreign.pk}, {'prd_id': private.pk},
            {'stakeholders': [dict(packet['stakeholders'][0], contact_id=unassigned.pk), *packet['stakeholders'][1:]]},
            {'stakeholders': [dict(packet['stakeholders'][0], team='Unapproved team'), *packet['stakeholders'][1:]]},
            {'stakeholders': []}]:
            values = self.values()
            values['packet'].update(changes)
            count = f['c'].evidence.count()
            response = self.submit(values)
            self.assertIn(response.status_code, (403, 422), response.content)
            self.assertEqual(f['c'].evidence.count(), count)
            self.assertNotIn(b'Foreign source must not appear', response.content)

    def test_stale_predecessor_current_contact_and_coordination_permission_cannot_be_bypassed(self):
        f = self.f
        successor=planning.capture(f['a'],f['c'].pk,copy.deepcopy(f['payload']),f['packet'].pk)
        values = self.values()
        count = f['c'].evidence.count()
        self.assertIn(self.submit(values).status_code, (409, 422))
        self.assertEqual(f['c'].evidence.count(),count)
        values['previous_id'] = successor.pk
        values['packet']['stakeholders'][0]['contact_id'] = f['owners']['scope'].pk
        Grant.objects.filter(case=f['c'],user=f['owners']['scope'],action='planning.participate').update(active=False)
        self.assertIn(self.submit(values).status_code, (403, 422))
        self.assertEqual(f['c'].evidence.count(), count)
        Grant.objects.filter(case=f['c'],user=f['a'],action='planning.coordinate').update(active=False)
        self.assertEqual(self.submit(values).status_code, 403)
        self.assertEqual(f['c'].evidence.count(),count)

    def test_question_limit_and_omission_preserve_old_packet_history(self):
        f = self.f
        values=self.values([{'key':'Q-HISTORY','detail':'Retained in immutable prior packet','state':'unresolved','action_id':None,'evidence_id':None}])
        self.assertEqual(self.submit(values).status_code, 200)
        old, data = planning.packet(f['c'])
        self.assertEqual(self.submit(dict(self.values(), previous_id=old.pk)).status_code, 200)
        self.assertEqual(planning.packet(f['c'])[1]['payload']['questions'],[])
        self.assertIn('Q-HISTORY',f['c'].evidence.get(pk=old.pk).body)
        count = f['c'].evidence.count()
        questions = [dict(values['packet']['questions'][0], key=f'Q-{i}') for i in range(101)]
        self.assertEqual(self.submit(dict(self.values(questions), previous_id=planning.packet(f['c'])[0].pk)).status_code, 422)
        self.assertEqual(f['c'].evidence.count(),count)

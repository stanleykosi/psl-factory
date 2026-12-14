from tests import current_factory_checks as factory_api
from django.test import TestCase
from django.utils import timezone
from apps.policy import impact
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import reference_values
from apps.workflows.factory_views import responsibility_names
from apps.workflows import factory_routing
from tests.helpers import rev
from django.contrib.auth import get_user_model
from apps.identity.models import Grant
from apps.policy.factory_routing_validators import COMPONENT
from apps.policy.models import Configuration
from apps.policy.services import save_draft
from apps.finance.models import InvoiceReview,InvoiceJob
from apps.workflows import factory
from tests.factory_helpers import fixture
from tests.test_factory_routing import configure
from tests.helpers import setup_case

class ResponsibilityReviewTests(TestCase):
    def versions(self, case):
        return factory_api.read(self, f'setup/{case.pk}/policy-configurations',
                                query={'component': COMPONENT})['items']

    def people(self, case):
        return factory_api.read(self, f'setup/{case.pk}/decision-appointments')['people']

    def test_http_draft_validate_activate_preserves_work_and_filters_with_named_versions(self):
        f=fixture();a=f['actor'];a.first_name='Synthetic';a.last_name='Accountable Owner';a.save()
        w, case = f['work'], f['case']
        self.client.force_login(a)
        self.assertIn({'id': a.pk, 'label': 'Synthetic Accountable Owner'}, self.people(case))
        previous = factory_routing.binding(w)
        names = responsibility_names(case, previous['value'])
        self.assertEqual([item['status'] for item in names], ['Current workspace access'] * 4)
        self.assertEqual([item['name'] for item in names], ['Synthetic Accountable Owner'] * 4)
        self.assertTrue(all(previous['value'][key] == a.pk for key in
                            ('process_owner_id', 'activity_owner_id', 'policy_owner_id', 'governance_resolver_id')))
        config = draft_operator_policy(a, case.pk, COMPONENT, dict(previous['value'], policy_owner_id=None),
                                       f['evidence']['policy_decision'].pk, timezone.now())
        draft = self.versions(case)[0]
        self.assertEqual((draft['version'], draft['state']), (2, 'draft'))
        self.assertIsNone(reference_values(config)[0]['policy_owner_id'])
        vacancy = responsibility_names(case, reference_values(config)[0])[2]
        self.assertEqual((vacancy['name'], vacancy['status']), ('Not assigned', 'Unknown'))
        for state in ('validated', 'active'):
            self.assertEqual(factory_api.policy_review(self, case, config, state)['state'], state)
        self.assertEqual([(item['version'], item['state']) for item in self.versions(case)],
                         [(2, 'active'), (1, 'superseded')])
        self.assertIn('policy_owner_id', factory_routing.evaluate(w)['missing'])
        self.assertFalse(InvoiceReview.objects.exists());self.assertFalse(InvoiceJob.objects.exists())
        w.refresh_from_db();self.assertEqual(w.budget_used,0)
        factory_api.policy_review(self, case, config, 'revoked')
        self.assertEqual(self.versions(case)[0]['state'], 'revoked')

    def test_visible_foreign_work_and_tampered_context_cannot_select_another_workspace(self):
        f, other = fixture(), fixture(username='other-factory-owner')
        a = f['actor']
        self.client.force_login(a)
        for action in ['case.read','finance.read','factory.read']:Grant.objects.create(case=other['case'],user=a,action=action)
        foreign = Configuration.objects.get(case=other['case'], component=COMPONENT)
        before = list(foreign.states.values_list('pk', flat=True))
        self.assertNotIn(foreign.pk, [item['id'] for item in self.versions(f['case'])])
        with self.assertRaises(Configuration.DoesNotExist):
            impact.configuration(a, f['case'].pk, foreign.pk)
        factory_api.read(self, f"setup/{other['case'].pk}/policy-configurations", status=403)
        self.assertEqual(before, list(foreign.states.values_list('pk', flat=True)))
        for key in ('True', '0', '-1', '99999999999999999999999999999', '9223372036854775808'):
            with self.subTest(key=key):
                factory_api.read(self, f"setup/{f['case'].pk}/policy-configurations",
                                 query={'page': key}, status=422)

    def test_revoked_nominee_access_stays_visible_without_granting_invoice_authority(self):
        f=fixture();owner=get_user_model().objects.create_user(username='nominated-only',first_name='Named',last_name='Owner')
        for action in ['case.read','finance.read','factory.read']:Grant.objects.create(case=f['case'],user=owner,action=action)
        configure(f,process_owner_id=owner.pk,activity_owner_id=owner.pk,policy_owner_id=owner.pk)
        self.client.force_login(f['actor'])
        self.assertIn({'id': owner.pk, 'label': 'Named Owner'}, self.people(f['case']))
        Grant.objects.filter(case=f['case'],user=owner,action='finance.read').update(active=False)
        self.assertIn({'id': owner.pk, 'label': 'Named Owner'}, self.people(f['case']))
        names = responsibility_names(f['case'], factory_routing.binding(f['work'])['value'])
        self.assertEqual([item['status'] for item in names[:3]], ['Access needs review'] * 3)
        missing = factory_routing.evaluate(f['work'])['missing']
        self.assertTrue({'process_owner_id', 'activity_owner_id', 'policy_owner_id'} <= set(missing))
        self.assertFalse(Grant.objects.filter(user=owner,action='finance.invoice.review').exists())
        self.assertFalse(InvoiceReview.objects.exists());self.assertFalse(InvoiceJob.objects.exists())

    def test_historical_nomination_does_not_disclose_account_after_it_leaves_workspace(self):
        f=fixture();owner,foreign=setup_case(username='foreign-secret');owner.first_name='Other Workspace Secret';owner.save()
        for action in ['case.read','finance.read','factory.read']:Grant.objects.create(case=f['case'],user=owner,action=action)
        configure(f,process_owner_id=owner.pk)
        Grant.objects.filter(case=f['case'],user=owner).delete()
        self.client.force_login(f['actor'])
        self.assertNotIn(owner.pk, [item['id'] for item in self.people(f['case'])])
        names = responsibility_names(f['case'], factory_routing.binding(f['work'])['value'])
        self.assertEqual(names[0]['name'], 'Account unavailable in this workspace')
        history = self.versions(f['case'])
        self.assertNotIn('Other Workspace Secret', str(history))
        self.assertNotIn('foreign-secret', str(history))

    def test_unknown_null_draft_is_readable_and_standalone_configuration_remains_available(self):
        f=fixture(responsibility=False)
        save_draft(f['actor'],f['case'].pk,{'component_id':COMPONENT,'value':None})
        self.client.force_login(f['actor'])
        draft = self.versions(f['case'])[0]
        self.assertEqual((draft['version'], draft['state']), (1, 'draft'))
        self.assertIsNone(factory_routing.binding(f['work'])['value'])
        self.assertTrue(all(row['name'] == 'Not assigned' for row in responsibility_names(f['case'], None)))

    def test_configuration_and_context_do_not_bypass_current_permission_or_csrf(self):
        f = fixture()
        a, case = f['actor'], f['case']
        config = Configuration.objects.get(case=case, component=COMPONENT)
        url = f'setup/{case.pk}/policy-configurations/{config.pk}/review'
        factory_api.csrf_denied(self, a, url, {
            'case_revision': rev(case), 'state_id': config.states.latest('pk').pk, 'transition': 'revoked',
        })
        Grant.objects.filter(case=f['case'],user=a,action='policy.configure').update(active=False)
        self.client.force_login(a)
        self.assertFalse(factory_api.read(self, f'setup/{case.pk}/decision-appointments')['can_draft'])
        self.assertFalse(factory_api.read(self, f'setup/{case.pk}/decision-appointments')['people'])

    def test_work_detail_link_preserves_selected_decision_search_and_shows_named_owners(self):
        f = fixture()
        factory.run_until_wait(f['work'].pk)
        self.client.force_login(f['actor'])
        rows = factory_api.queue(self, 'decisions', q='FACTORY')
        self.assertEqual([item['id'] for item in rows], [f['work'].pk])
        self.assertEqual(factory_api.queue(self, 'decisions', q='Needs & review'), [])
        owners = factory_routing.binding(f['work'])['value']
        people = {item['id']: item['label'] for item in self.people(f['case'])}
        self.assertEqual(people[owners['process_owner_id']], f['actor'].username)

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Evidence
from apps.identity.models import Grant
from apps.pmo import delivery
from apps.pmo.delivery_ui import MissingDesignSignoff
from apps.pmo.models import DeliveryDossier
from apps.workflows.models import FactoryWork
from tests import railway_design_signoff_hold_seed as seed
from tests.helpers import rev


class DesignSignoffHoldFixtureTests(TestCase):
    def test_exact_ui_signoff_hold_preserves_original_inputs_and_links_scoped_setup(self):
        self.assertEqual(connection.vendor, 'postgresql')
        trial = get_user_model().objects.create_user(seed.TRIAL)
        data = seed.prepare()
        self.assertEqual(seed.prepare(), {**data, 'preserved': True})
        work = FactoryWork.objects.get(pk=data['work'])
        dossier = DeliveryDossier.objects.get(pk=data['dossier'])
        inputs = {e.pk: e.sha256 for e in Evidence.objects.filter(pk__in=(data['requirements'], data['estimate']))}
        self.assertEqual(len(inputs), 2)
        self.assertEqual((work.actor_id, work.policy_id, work.status), (trial.pk, data['profile'], 'waiting'))
        author = get_user_model().objects.get(username=seed.AUTHOR)
        with self.assertRaises(MissingDesignSignoff):
            delivery.decide_planning(author, dossier.case_id, dossier.pk, 'approve', dossier.evidence_id,
                                     'Exact sample Planning exit', rev(dossier.case))

        self.client.force_login(trial)
        from apps.workflows import factory_delivery
        from tests import current_factory_checks as api
        def hold():
            return factory_delivery.projection(trial, work)['design_signoff_hold']

        details = hold()
        self.assertEqual(details['requirements'].version, data['requirements_version'])
        self.assertEqual(details['estimate'].version, data['estimate_version'])
        self.assertTrue(details['can_read_setup'])
        self.assertEqual(data['setup'], f'/setup/who-does-what?workspace={dossier.case_id}')
        self.assertNotIn('approve', api.read(self, f'work/{work.pk}/planning-exit')['verdicts'])
        self.assertFalse(dossier.records.exists())
        self.assertFalse(dossier.sources.filter(kind='ui_design').exists())

        Grant.objects.filter(user=trial, case=dossier.case, action='planning.read').update(active=False)
        self.assertIsNone(hold()['estimate'])
        self.assertTrue(hold()['can_read_setup'])
        Grant.objects.filter(user=trial, case=dossier.case, action='policy.read').update(active=False)
        self.assertFalse(hold()['can_read_setup'])
        api.read(self, f'setup/{dossier.case_id}/policy-configurations', status=403)
        self.assertEqual(inputs, {e.pk: e.sha256 for e in Evidence.objects.filter(pk__in=inputs)})

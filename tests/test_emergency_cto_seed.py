import json
from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit, Case
from apps.documents.models import Publication, PublicationReceipt
from apps.identity.models import Grant
from apps.pmo import emergencies as native
from apps.pmo.models import EmergencyAuthorization, EmergencyDecision, EmergencyOutcome, EmergencyProfile
from apps.workflows.models import FactoryWork
from tests import railway_emergency_cto_seed as seed


class EmergencyCTOWalkthroughSeedTests(TestCase):
    def test_exact_third_approver_refuses_current_request_without_authorizing_or_attesting(self):
        self.assertEqual(connection.vendor, 'postgresql')
        trial = get_user_model().objects.create_user('psl-agent-trial')
        environment = {'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                       'PGDATABASE': 'isolated-preview', seed.GUARD: '1'}
        with patch.dict('os.environ', environment | {seed.GUARD: '0'}):
            with self.assertRaisesMessage(RuntimeError, 'emergency technology fixture guard'):
                seed.run()
        self.assertFalse(Case.objects.filter(pk=seed.CASE_ID).exists())
        with patch.dict('os.environ', environment), redirect_stdout(StringIO()) as output:
            seed.run()
        prefix, raw = output.getvalue().strip().split('=', 1)
        self.assertEqual(prefix, seed.GUARD)
        sample = json.loads(raw)
        case = Case.objects.get(pk=sample['case'])
        work = FactoryWork.objects.get(pk=sample['work'])
        profile = EmergencyProfile.objects.get(pk=sample['profile'])
        self.assertEqual((profile.version.incident_id, profile.candidate_id), (sample['incident'], sample['candidate']))
        self.assertEqual(list(profile.decisions.order_by('pk').values_list('actor_id', flat=True)), sample['approvers'])
        self.assertEqual(len({trial.pk, sample['owner'], *sample['approvers']}), 4)
        self.assertEqual(native.glpi_snapshot(case, profile.candidate), sample['glpi'])
        with self.assertRaisesMessage(ValidationError, 'Current prescribed emergency approval required: CTO'):
            native.preauthorization_inputs(case, profile)

        self.client.force_login(trial)
        from tests import current_factory_checks as api
        path = f'work/{work.pk}/emergency'
        page = api.read(self, path)
        self.assertEqual({row['role'] for row in page['decisions']}, {'Incident Lead', 'Engineering Lead'})
        options = {row['role']: row['verdicts'] for row in page['options']}
        self.assertIn('reject', options['CTO'])
        self.assertNotIn('return', options['CTO'])
        self.assertNotIn('Incident Lead', options)
        self.assertNotIn('authorize', page['actions'])
        self.assertNotIn('capture_outcome', page['actions'])
        fields = {'action': 'preauthorization_decision', 'role': 'CTO', 'authority_role': 'CTO', 'verdict': 'reject',
                  **api.versions(work), 'profile_id': profile.pk, 'evidence_id': sample['evidence'],
                  'note': 'The synthetic rollback rehearsal was not evidenced.'}
        for change in ({'role': 'Engineering Lead', 'authority_role': 'Engineering Lead'}, {'verdict': 'return'}):
            api.send(self, path, {**fields, **change}, status=422)
        self.assertEqual(profile.decisions.count(), 2)
        grant = Grant.objects.get(user=trial, case=case, action='emergency.decide')
        Grant.objects.filter(pk=grant.pk).update(active=False)
        self.assertNotIn('preauthorization_decision', api.read(self, path)['actions'])
        api.send(self, path, fields, status=403)
        Grant.objects.filter(pk=grant.pk).update(active=True)
        api.send(self, path, fields, status=201)
        refusal = EmergencyDecision.objects.get(profile=profile, role='CTO')
        self.assertEqual((refusal.actor_id, refusal.evidence_id, refusal.verdict), (trial.pk, sample['evidence'], 'reject'))
        page = api.read(self, path)
        self.assertIn(refusal.pk, [record['id'] for record in page['decisions']])
        self.assertNotIn('preauthorization_decision', page['actions'])
        scope = {**api.versions(work), 'profile_id': profile.pk}
        api.send(self, path, {**fields, **scope}, status=422)
        api.send(self, path, {**scope, 'action': 'authorize'}, status=403)
        actual = timezone.now() - timedelta(minutes=1)
        api.send(self, path, {**scope, 'action': 'capture_outcome', 'implemented_at': actual.isoformat(),
                              'note': 'Implementation is a separate permission.',
                              'evidence_id': sample['implementation_evidence']}, status=403)
        self.assertFalse(EmergencyAuthorization.objects.filter(profile=profile).exists())
        self.assertFalse(EmergencyOutcome.objects.filter(profile=profile).exists())
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=work).exists())
        self.assertFalse(Audit.objects.filter(case=case, action='emergency.preauthorized').exists())
        self.assertEqual(seed.prepare(trial), sample | {'preserved': True})

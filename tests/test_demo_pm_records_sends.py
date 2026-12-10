"""The demo's PM records every client send: no PSL user stands in as the client recipient (psl-demo only)."""
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.core.management.commands._psl_demo_complete import admin
from apps.core.management.commands.seed_psl_demo import PROJECTS, Command as Seed
from apps.core.models import Case, Evidence
from apps.identity.models import Grant
from apps.pmo import sow_sent
from apps.policy.models import Configuration
from apps.policy.services import register_reference, resolve
from apps.workflows import factory_escalation_sent, factory_minutes, factory_reporting_sent
from tests.test_seed_psl_demo import slow_clock

COMPONENT = 'D11.recipient_grant_refs'


class DemoPmRecordsSendsTests(TestCase):
    def setUp(self):
        slow_clock(self)
        self.case = Case.objects.get(synthetic=True, title=PROJECTS['lagoon']['title'])

    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as folder:
            call_command('seed_psl_demo', credentials_file=str(Path(folder) / 'people.txt'), stdout=StringIO())

    def states(self):
        return [(c.revision, c.states.order_by('-pk').first().state)
                for c in Configuration.objects.filter(case=self.case, component=COMPONENT).order_by('revision')]

    def old_demo(self):
        """The earlier demo: a PSL user named as the client recipient next to an internal one."""
        case, setup = self.case, admin()
        seed, owner = Seed(), Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
        seed.admin = setup
        refs = []
        for audience in ('internal', 'client'):
            user = get_user_model().objects.create(username=f'old-{audience}')
            Grant.objects.create(case=case, user=user, action='document.receive:' + audience, active=True)
            refs.append(register_reference(setup, case.pk, f'old:{audience}', 'schema:psl/document-recipient/v1',
                                           {'audience': audience, 'user_id': user.pk}, owner.pk).ref)
        seed.activate(case, owner, COMPONENT, refs)

    def run_command(self, *args, env='development'):
        out = StringIO()
        with patch.dict('os.environ', {'PSL_ENV': env}):
            call_command('demo_pm_records_sends', *args, stdout=out)
        return out.getvalue()

    def test_a_fresh_demo_names_no_client_recipient(self):
        self.assertFalse(sow_sent.sending_set_up(self.case))

    def test_the_old_demo_is_fixed_and_the_pm_records_every_send(self):
        self.old_demo()
        self.assertTrue(sow_sent.sending_set_up(self.case))
        output = self.run_command('--case', str(self.case.pk))
        self.assertIn('removed 1 client-audience recipient', output)
        self.assertFalse(sow_sent.sending_set_up(self.case))
        for station in (factory_minutes, factory_reporting_sent, factory_escalation_sent):
            self.assertTrue(station.by_record(self.case))
        self.assertEqual(resolve(COMPONENT, self.case).status, 'ACTIVE')

    def test_the_old_version_stays_in_history(self):
        self.old_demo()
        before = self.states()
        self.run_command('--all-demo')
        after = self.states()
        self.assertEqual(after[:len(before) - 1], before[:-1])
        self.assertEqual(after[len(before) - 1], (before[-1][0], 'superseded'))
        self.assertEqual(after[-1][1], 'active')
        old = Configuration.objects.get(case=self.case, component=COMPONENT, revision=before[-1][0])
        self.assertEqual(len(old.envelope['value']), 2)

    def test_a_second_run_changes_nothing(self):
        self.old_demo()
        self.run_command('--all-demo')
        states = self.states()
        evidence = Evidence.objects.filter(case=self.case).count()
        self.assertIn('unchanged', self.run_command('--all-demo'))
        self.assertEqual((self.states(), Evidence.objects.filter(case=self.case).count()), (states, evidence))

    def test_it_refuses_outside_development_or_demo(self):
        self.old_demo()
        before = self.states()
        for env in ('production', 'staging'):
            with self.assertRaises(CommandError):
                self.run_command('--all-demo', env=env)
        self.assertEqual(self.states(), before)
        self.assertTrue(sow_sent.sending_set_up(self.case))
        self.run_command('--all-demo', env='demo')
        self.assertFalse(sow_sent.sending_set_up(self.case))

    def test_one_named_project_needs_a_reason_and_keeps_history(self):
        self.old_demo()
        with self.assertRaises(CommandError):
            self.run_command('--project', str(self.case.pk))
        before = self.states()
        output = self.run_command('--project', str(self.case.pk), '--reason', 'Design engineer: the PM records client sends.')
        self.assertIn('removed 1 client-audience recipient', output)
        self.assertFalse(sow_sent.sending_set_up(self.case))
        self.assertEqual(self.states()[len(before) - 1], (before[-1][0], 'superseded'))
        decision = Evidence.objects.filter(case=self.case, kind='policy_decision').order_by('-pk').first()
        self.assertIn('the PM records client sends', decision.body)

    def test_a_named_project_that_does_not_exist_is_refused(self):
        with self.assertRaises(CommandError):
            self.run_command('--project', '00000000-0000-0000-0000-000000000000', '--reason', 'x')

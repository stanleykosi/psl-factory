"""24 Dec 2026 (finding P69): a line works from a record for 31 days, not 24 hours, and `raise_record_age` brings an
existing organisation there, work already started included (audited, repeatable, a project's own setting kept).

Real services and PostgreSQL. The 24-hour settings are put in force first, as they are on production. Time is moved
forward only where a line reads the age of its record; no model call is made.
"""
from contextlib import contextmanager
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit, Evidence
from apps.core.services import add_evidence
from apps.policy import execution_settings as settings_
from apps.policy.models import Configuration
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import reference_values, resolve, transition
from apps.workflows import factory, native_stations, record_age
from apps.workflows.models import FactoryWork, HumanTask
from tests import test_execution_allowance as allowance

DAY, MONTH = 86400, 31 * 86400
HANDOFF = allowance.HANDOFF
COMMERCIAL = 'OPS.factory_commercial_execution'


def old_value_for(line, original=settings_.value_for):
    return dict(original(line), max_age_seconds=DAY)


@contextmanager
def days_later(days):
    """The line reads its record as `days` old."""
    later = timezone.now() + timedelta(days=days)
    with mock.patch.object(native_stations, 'timezone', mock.Mock(wraps=timezone, now=lambda: later)):
        yield


class RaiseRecordAgeTests(TestCase):
    for _name in ('setUp_organisation', 'url', 'read', 'send', 'draft', 'review', 'in_force_rules', 'setUp', 'fresh',
                  'screen', 'post', 'command', 'value', 'enrol', 'lines'):
        locals()[_name] = allowance.RaiseExecutionAllowanceTests.__dict__[_name]
    del _name

    def run_command(self, *flags, tenant='acme'):
        out = StringIO()
        call_command('raise_record_age', '--tenant', tenant, *flags, stdout=out)
        return out.getvalue()

    def old_settings(self):
        with mock.patch.object(settings_, 'value_for', old_value_for):
            self.command('--apply')
        self.assertEqual(self.value(HANDOFF, self.project)['max_age_seconds'], DAY)

    def started(self):
        work = self.enrol()
        self.assertIsNotNone(factory.claim(work.pk))
        FactoryWork.objects.filter(pk=work.pk).update(lease_until=None)    # the run is over
        return FactoryWork.objects.get(pk=work.pk)

    def stopped_by_age(self):
        work = self.started()
        with days_later(2):
            self.assertFalse(factory.run_once(work.pk))
        work.refresh_from_db()
        self.assertEqual(work.status, 'blocked', work.finding)
        return work

    def stale(self, work, days):
        work = FactoryWork.objects.select_related('case', 'actor').get(pk=work.pk)
        _, value = factory.profile(work)
        with days_later(days):
            return factory.snapshot(work, value)[3]

    @staticmethod
    def kept_facts(work):
        row = FactoryWork.objects.filter(pk=work.pk).values().get()
        for moved in ('policy_id', 'status', 'finding', 'revision', 'updated_at', 'status_changed_at'):
            row.pop(moved, None)
        return row

    def test_the_default_and_every_fixture_are_31_days(self):
        self.assertEqual(settings_.RECORD_AGE_SECONDS, MONTH)
        for _, line, value in settings_.settings_list():
            if line:
                self.assertEqual(value['max_age_seconds'], MONTH, line)

    def test_a_record_2_days_old_no_longer_stops_a_line_and_one_32_days_old_does(self):
        self.command('--apply')
        work = self.started()
        self.assertEqual(self.stale(work, 2), [])
        self.assertTrue(self.stale(work, 32))

    def test_listing_changes_nothing_and_a_stopped_work_follows_and_carries_on(self):
        self.old_settings()
        work = self.stopped_by_age()
        before = (Configuration.objects.count(), Evidence.objects.count(), Audit.objects.count(),
                  FactoryWork.objects.filter(pk=work.pk).values().get())
        out = self.run_command()
        self.assertIn(f'Organisation settings below 31 days: {len(self.lines())}.', out)
        self.assertIn(f'Would move work {work.pk} ', out)
        self.assertIn('Nothing was changed', out)
        self.assertEqual((Configuration.objects.count(), Evidence.objects.count(), Audit.objects.count(),
                          FactoryWork.objects.filter(pk=work.pk).values().get()), before)

        task = factory.task(work, 'factory_information', {'work': work.pk, 'missing': ['x'], 'profile': work.policy_id})
        facts, pinned, evidence = self.kept_facts(work), work.policy_id, list(
            Evidence.objects.filter(case=work.case).exclude(kind='policy_decision').values_list('pk', 'sha256'))
        out = self.run_command('--apply')
        self.assertIn(f'Moved work {work.pk} ', out)
        self.assertIn('refused: 0', out)
        for case in (self.home, self.earlier, self.project):
            for name in self.lines():
                self.assertEqual(self.value(name, case)['max_age_seconds'], MONTH, (case.title, name))
        work.refresh_from_db()
        self.assertNotEqual(work.policy_id, pinned)
        self.assertEqual(work.policy_id, resolve(HANDOFF, work.case).configuration.pk)
        self.assertEqual((work.status, work.finding), ('ready', ''))
        self.assertEqual(self.kept_facts(work), facts)
        self.assertEqual(list(Evidence.objects.filter(case=work.case).exclude(kind='policy_decision')
                              .values_list('pk', 'sha256')), evidence)
        self.assertEqual(HumanTask.objects.get(pk=task.pk).status, 'returned')
        row = Audit.objects.get(case=work.case, action='factory.record_age_raised', data__work=work.pk)
        self.assertEqual((row.data['previous'], row.data['current'], row.data['status_before'], row.data['reason']),
                         (pinned, work.policy_id, 'blocked', record_age.REASON))
        self.assertEqual(self.stale(work, 2), [])

    def test_running_it_twice_changes_nothing(self):
        self.old_settings()
        self.stopped_by_age()
        self.run_command('--apply')
        before = (Configuration.objects.count(), Evidence.objects.count(), Audit.objects.count())
        out = self.run_command('--apply')
        self.assertIn('Raised on the home: 0. Projects changed: 0; refused: 0', out)
        self.assertIn('Started work: moved 0; skipped 0.', out)
        self.assertEqual((Configuration.objects.count(), Evidence.objects.count(), Audit.objects.count()), before)
        self.assertIn('Projects behind: 0.', self.run_command())

    def test_a_project_with_its_own_setting_keeps_it_and_so_does_its_work(self):
        self.old_settings()
        applier = settings_.organisation_rules.current_set('acme', False).applier
        own = dict(self.value(HANDOFF, self.project), max_age_seconds=7200)
        proof = add_evidence(applier, self.project.pk, 'policy_decision', 'The project chose its own.', 'synthetic:test')
        config = draft_operator_policy(applier, self.project.pk, HANDOFF, own, proof.pk, timezone.now())
        transition(applier, config.pk, 'validated')
        transition(applier, config.pk, 'active')
        work = self.started()
        out = self.run_command('--apply')
        self.assertIn(f'Skipped work {work.pk} ', out)
        self.assertIn('own setting', out)
        work.refresh_from_db()
        self.assertEqual(work.policy_id, config.pk)
        self.assertEqual(self.value(HANDOFF, self.project)['max_age_seconds'], 7200)
        self.assertEqual(self.value(HANDOFF, self.earlier)['max_age_seconds'], MONTH)
        self.assertEqual(self.value(COMMERCIAL, self.project)['max_age_seconds'], MONTH)

    def test_running_work_is_skipped_its_line_is_kept_and_a_later_run_moves_it(self):
        self.old_settings()
        work = self.enrol()
        self.assertIsNotNone(factory.claim(work.pk))      # a live lease
        work.refresh_from_db()
        pinned = work.policy_id
        self.assertIn('kept for now', self.run_command())
        out = self.run_command('--apply')
        self.assertIn(f'Skipped work {work.pk} ', out)
        self.assertIn('being run right now', out)
        work.refresh_from_db()
        self.assertEqual(work.policy_id, pinned)
        self.assertEqual(resolve(HANDOFF, self.project).configuration.pk, pinned)    # not broken
        self.assertEqual(self.value(COMMERCIAL, self.project)['max_age_seconds'], MONTH)
        factory.profile(work)
        FactoryWork.objects.filter(pk=work.pk).update(lease_until=None)
        self.assertIn(f'Moved work {work.pk} ', self.run_command('--apply'))
        self.assertEqual(self.value(HANDOFF, self.project)['max_age_seconds'], MONTH)

    def test_work_that_already_sent_something_stays(self):
        self.old_settings()
        work = self.stopped_by_age()
        with mock.patch.object(factory, 'cancellation_status', return_value='followup_needed'):
            out = self.run_command('--apply')
        self.assertIn('could send it again', out)
        before = work.policy_id
        work.refresh_from_db()
        self.assertEqual((work.policy_id, work.status), (before, 'blocked'))
        self.assertEqual(self.value(HANDOFF, self.project)['max_age_seconds'], DAY)

    def test_cancelled_work_is_untouched_and_still_reads_under_its_setting(self):
        self.old_settings()
        work = self.started()
        FactoryWork.objects.filter(pk=work.pk).update(status='cancelled', cancel_requested=True)
        before = FactoryWork.objects.filter(pk=work.pk).values().get()
        out = self.run_command('--apply')
        self.assertIn(f'Skipped work {work.pk} ', out)
        self.assertIn('it was cancelled', out)
        self.assertEqual(FactoryWork.objects.filter(pk=work.pk).values().get(), before)
        work = FactoryWork.objects.select_related('case', 'actor', 'policy').get(pk=work.pk)
        config, value = factory.profile(work, recovery=True)
        self.assertEqual((config.pk, value['max_age_seconds']), (work.policy_id, MONTH))
        with self.assertRaisesMessage(Exception, 'policy_changed'):
            factory.profile(work)

    def test_an_organisation_without_a_home_is_refused(self):
        with self.assertRaisesMessage(CommandError, 'nothing was changed'):
            self.run_command('--apply', tenant='nobody')

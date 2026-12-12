"""11 Dec 2026: every line's AI work allowance is the platform maximum, and `raise_execution_allowance` brings an
existing organisation there (audited, idempotent, history kept, project copies follow, new work gets the new limit).

Real services and PostgreSQL. The old limits are put in force first (the earlier fixtures' 16,000 for the department
review), as they are on production today. No agent step runs here (no model call).
"""
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.core.models import Evidence
from apps.policy import execution_settings as settings_
from apps.policy import role_sync
from apps.policy.models import Configuration
from apps.policy.services import reference_values, resolve
from apps.workflows import factory
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryWork
from tests import test_bid_assignment_work as bid
from tests import test_execution_settings as base

OLD = 16000
HANDOFF = DEFINITIONS['process-handoff/v1']['component']
DECISION = ('Design engineer decision, 11 Dec 2026: AI work allowance raised to the platform maximum (1,000,000 tokens) '
            'on every line; engineering default, not PSL business policy.')


def old_value_for(line, original=settings_.value_for):
    return dict(original(line), max_tokens=OLD)


class RaiseExecutionAllowanceTests(TestCase):
    setUp_organisation = bid.BidAssignmentWorkTests.setUp_organisation
    url = bid.BidAssignmentWorkTests.url
    read = bid.BidAssignmentWorkTests.read
    send = bid.BidAssignmentWorkTests.send
    draft = bid.BidAssignmentWorkTests.draft
    review = bid.BidAssignmentWorkTests.review
    in_force_rules = bid.BidAssignmentWorkTests.in_force_rules
    setUp = bid.BidAssignmentWorkTests.setUp
    fresh = bid.BidAssignmentWorkTests.fresh
    screen = bid.BidAssignmentWorkTests.screen
    post = bid.BidAssignmentWorkTests.post
    command = base.ExecutionSettingsTests.command
    value = base.ExecutionSettingsTests.value

    def run_command(self, *flags, tenant='acme'):
        out = StringIO()
        call_command('raise_execution_allowance', '--tenant', tenant, *flags, stdout=out)
        return out.getvalue()

    def old_settings(self):
        with mock.patch.object(settings_, 'value_for', old_value_for):
            self.command('--apply')
        for case in (self.home, self.earlier, self.project):
            self.assertEqual(self.value(HANDOFF, case)['max_tokens'], OLD)

    def lines(self):
        return [name for name, line, _ in settings_.settings_list() if line]

    def test_the_fixtures_and_defaults_are_the_platform_maximum_and_every_schema_accepts_it(self):
        for name, line, value in settings_.settings_list():
            if line:
                self.assertEqual(value['max_tokens'], 1000000, line)
        self.assertEqual(settings_.LIMITS['max_tokens'], 1000000)
        self.command('--apply')            # validated by every line's own validator
        for name in self.lines():
            self.assertEqual(self.value(name, self.project)['max_tokens'], 1000000, name)

    def test_the_listing_changes_nothing_and_apply_raises_every_line_on_the_home_and_existing_projects(self):
        self.old_settings()
        before = Configuration.objects.count()
        out = self.run_command()
        self.assertIn(f'Settings below 1,000,000 tokens: {len(self.lines())}.', out)
        self.assertIn('Nothing was changed', out)
        self.assertEqual(Configuration.objects.count(), before)
        out = self.run_command('--apply')
        self.assertIn('Projects changed: 2; refused: 0', out)
        for case in (self.home, self.earlier, self.project):
            for name in self.lines():
                value = self.value(name, case)
                self.assertEqual((value['max_tokens'], value['provider'], value['enabled']),
                                 (1000000, 'governed_factory_v1', True), (case.title, name))
                self.assertEqual(resolve(name, case).status, 'ACTIVE')
        # nothing else moved: the coordinator (no allowance) and the people fields are as they were
        self.assertEqual(self.value(settings_.COORDINATOR, self.project)['planner_id'], None)
        self.assertIsNone(self.value(HANDOFF, self.project)['information_resolver_id'])
        self.assertEqual(self.value(HANDOFF, self.project)['tokens_per_call'], 650)

    def test_running_it_twice_changes_nothing(self):
        self.old_settings()
        self.run_command('--apply')
        before = (Configuration.objects.count(), Evidence.objects.count())
        out = self.run_command('--apply')
        self.assertIn('Settings below 1,000,000 tokens: 0.', out)
        self.assertIn('Raised on the home: 0. Projects changed: 0; refused: 0', out)
        self.assertEqual((Configuration.objects.count(), Evidence.objects.count()), before)

    def test_the_decision_is_recorded_and_the_old_versions_stay_in_history(self):
        self.old_settings()
        self.run_command('--apply')
        proof = Evidence.objects.filter(case=self.home, kind='policy_decision', body__startswith=DECISION)
        self.assertEqual(proof.count(), 1)
        for case in (self.home, self.project):
            versions = Configuration.objects.filter(case=case, component=HANDOFF).order_by('revision')
            self.assertGreaterEqual(versions.count(), 2, case.title)
            self.assertEqual(reference_values(versions.first())[0]['max_tokens'], OLD)
            self.assertEqual(reference_values(versions.last())[0]['max_tokens'], 1000000)
            self.assertEqual(versions.first().states.order_by('-pk').first().state, 'superseded')

    def test_a_project_with_its_own_version_keeps_it(self):
        from django.utils import timezone

        from apps.core.services import add_evidence
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import transition

        self.old_settings()
        applier = settings_.organisation_rules.current_set('acme', False).applier
        own = dict(self.value(HANDOFF, self.project), max_tokens=12000)
        proof = add_evidence(applier, self.project.pk, 'policy_decision', 'The project chose its own.', 'synthetic:test')
        config = draft_operator_policy(applier, self.project.pk, HANDOFF, own, proof.pk, timezone.now())
        transition(applier, config.pk, 'validated')
        transition(applier, config.pk, 'active')
        self.run_command('--apply')
        self.assertEqual(self.value(HANDOFF, self.project)['max_tokens'], 12000)
        self.assertEqual(self.value(HANDOFF, self.earlier)['max_tokens'], 1000000)

    def enrol(self):
        from apps.workflows import native_stations
        from apps.workflows.models import NativeStation

        # As on production: the organisation's specialist-source policy (every process, P45 included) reaches the project.
        call_command('activate_specialist_reading', tenant='acme', model='test-model', apply=True, stdout=StringIO())
        # Bid intake itself no longer hands off (11 Dec 2026); the allowance applies to any handoff, so use P45's route as the vehicle.
        with mock.patch.object(native_stations, "no_handoff_processes", new=lambda: frozenset()):
            station = NativeStation.objects.create(process='P45', subject_model='pmo.rfpintake', subject_pk=str(self.bid.pk))
            work = native_stations.enroll(station.pk)
        # The review's questions go to the PM, so one is named (the bid itself is assigned without this handoff).
        role_sync.name_pm(self.pat, self.project, self.camala, {'intake': self.bid.pk, 'assignment_evidence': None})
        return work

    def test_work_started_before_keeps_the_allowance_it_started_with(self):
        self.old_settings()
        started = self.enrol()
        factory.claim(started.pk)
        started.refresh_from_db()
        self.assertEqual(started.budget_limit, OLD)
        self.run_command('--apply')
        started.refresh_from_db()
        self.assertEqual(started.budget_limit, OLD)           # by design: work keeps the allowance it started with

    def test_new_work_claimed_afterwards_gets_the_raised_limit(self):
        self.old_settings()
        self.run_command('--apply')
        fresh = self.enrol()
        factory.claim(fresh.pk)
        fresh.refresh_from_db()
        self.assertEqual((fresh.definition, fresh.budget_limit), ('process-handoff/v1', 1000000))

    def test_an_organisation_without_a_home_is_refused(self):
        with self.assertRaisesMessage(CommandError, 'nothing was changed'):
            self.run_command('--apply', tenant='nobody')

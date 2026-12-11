"""6 Dec 2026 (D-218): execution settings are the organisation's, for every line, and people are resolved by role.

Real services and PostgreSQL. An operational organisation had no execution settings, so a bid's costing work read
"Execution rules need review". `manage.py apply_execution_settings --tenant <key> --apply` puts every line's setting (the
governed coordinator, the platform's engineering-default limits, nobody named) in force on the home and on every existing
project; new projects get them when created; the PM from Who does what is the commercial work's resolver and publisher
at each run; no PM is a plain wait. No agent step runs here (no model call).
"""
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.identity import intake
from apps.policy import execution_settings as settings_
from apps.policy import role_sync
from apps.policy.models import Configuration
from apps.policy.role_assignments import COMPONENT as WHO, draft as draft_roles
from apps.policy.services import reference_values, resolve, transition
from apps.workflows import factory, factory_views
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryWork
from tests import test_bid_assignment_work as bid

COMMERCIAL = 'commercial/v1'


class ExecutionSettingsTests(TestCase):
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

    def command(self, *flags, tenant='acme'):
        out = StringIO()
        call_command('apply_execution_settings', '--tenant', tenant, *flags, stdout=out)
        return out.getvalue()

    def statuses(self, case):
        return {name: resolve(name, case).status for name in settings_.COMPONENTS}

    def value(self, name, case):
        return reference_values(resolve(name, case).configuration)[0]

    def work(self):
        return FactoryWork.objects.select_related('case', 'actor').get(case=self.project, definition=COMMERCIAL)

    def state(self, user=None):
        return factory_views.presentation(user or self.camala, self.work())

    def who_does_what(self, keep):
        """A new version of the project's Who does what with only the rows `keep` accepts, as an edit in Setup."""
        applier = settings_.organisation_rules.current_set('acme', False).applier
        rows = reference_values(resolve(WHO, self.project).configuration)
        proof = add_evidence(applier, self.project.pk, 'policy_decision', 'Who does what edited.', 'synthetic:test')
        kept = [row for row in rows if keep(row)]
        for row in kept:   # a person's eligibility window lists exactly the roles they keep
            if 'eligibility' in row:
                row['eligibility'] = dict(row['eligibility'], roles=sorted({r['role'] for r in kept if r['user_id'] == row['user_id']}))
        config = draft_roles(applier, self.project.pk, kept, proof.pk, timezone.now())
        transition(applier, config.pk, 'validated')
        transition(applier, config.pk, 'active')

    def test_the_listing_changes_nothing_and_apply_puts_every_line_in_force_on_the_home_and_existing_projects(self):
        self.assertEqual(len(settings_.COMPONENTS), len(DEFINITIONS) + 1)
        self.assertEqual(set(self.statuses(self.home).values()), {'MISSING'})
        before = Configuration.objects.count()
        out = self.command()
        self.assertIn(f'0 already in force, {len(settings_.COMPONENTS)} to put in force', out)
        self.assertIn('Bvndle App', out)
        self.assertIn('Nothing was changed', out)
        self.assertEqual(Configuration.objects.count(), before)
        self.command('--apply')
        for case in (self.home, self.earlier, self.project):
            self.assertEqual(set(self.statuses(case).values()), {'ACTIVE'}, case.title)

    def test_running_it_twice_changes_nothing(self):
        self.command('--apply')
        before = (Configuration.objects.count(), self.fresh_revision(self.project))
        out = self.command('--apply')
        self.assertIn(f'{len(settings_.COMPONENTS)} already in force, 0 to put in force', out)
        self.assertIn('Projects changed: 0; refused: 0', out)
        self.assertEqual((Configuration.objects.count(), self.fresh_revision(self.project)), before)
        self.assertIn('Projects that would get the settings: 0', self.command())

    def fresh_revision(self, case):
        case.refresh_from_db(fields=['revision'])
        return case.revision

    def test_a_project_created_afterwards_starts_with_them(self):
        self.command('--apply')
        later = intake.create_case(self.ada, 'acme', 'ACME-NEW', 'Anchoria', 'project')
        self.assertEqual(set(self.statuses(later).values()), {'ACTIVE'})

    def test_real_organisations_get_the_governed_coordinator_engineering_limits_and_no_named_person(self):
        self.command('--apply')
        for line, (fixture, _) in settings_.LINES.items():
            value = self.value(DEFINITIONS[line]['component'], self.project)
            self.assertEqual((value['definition'], value['provider'], value['enabled']), (line, 'governed_factory_v1', True))
            self.assertEqual([value[f] for f in settings_.FIELDS if f in value], [None] * sum(f in value for f in settings_.FIELDS))
        accounting = self.value('OPS.factory_accounting_execution', self.project)
        self.assertEqual((accounting['allocation_mode'], accounting['audience']), (None, None))  # Finance's to choose
        coordinator = self.value(settings_.COORDINATOR, self.project)
        self.assertEqual((coordinator['mode'], coordinator['planner_id']), ('openrouter_coordination_v1', None))

    def test_before_the_command_the_bid_work_needs_execution_rules_and_after_it_the_pm_resolves_it(self):
        self.post(self.camala)
        self.assertEqual(self.state()['state'], 'Execution rules need review')
        self.command('--apply')
        row = self.state()
        self.assertNotEqual(row['state'], 'Execution rules need review')
        self.assertNotIn('Execution configuration', row['blocker'])
        _, value = factory.profile(self.work())
        self.assertEqual((value['information_resolver_id'], value['executor_id']), (self.camala.pk, self.camala.pk))
        self.assertEqual(value['provider'], 'governed_factory_v1')

    def test_reassigning_the_pm_changes_the_resolver_at_the_next_run_without_changing_the_bound_settings(self):
        self.command('--apply')
        self.post(self.camala)
        kofi = get_user_model().objects.create_user('kofi@acme.example', first_name='Kofi')
        role_sync.name_pm(self.pat, self.project, kofi, {'intake': self.bid.pk, 'assignment_evidence': None})
        _, value = factory.profile(self.work(), recovery=True)
        self.assertEqual((value['information_resolver_id'], value['executor_id']), (kofi.pk, kofi.pk))
        # A Who does what edit that keeps only Camala makes her the PM again.
        self.who_does_what(lambda row: not (row['role'] == 'PM' and row['user_id'] == kofi.pk))
        _, value = factory.profile(self.work(), recovery=True)
        self.assertEqual(value['information_resolver_id'], self.camala.pk)

    def test_with_no_pm_the_work_waits_with_a_plain_message_and_carries_on_once_one_is_named(self):
        # The PMO Lead took the bid himself, then Who does what was edited to name no PM: he still reads and runs it.
        self.command('--apply')
        self.post(self.pat)
        self.who_does_what(lambda row: row['role'] != 'PM')
        with self.assertRaisesMessage(settings_.RoleMissing, 'Who does what names no project manager'):
            factory.profile(self.work())
        row = self.state(self.pat)
        self.assertEqual(row['state'], 'Owner needed')
        self.assertTrue(row['blocker'].startswith('Waiting for a project manager'), row['blocker'])
        self.assertFalse(factory.run_once(self.work().pk))
        work = self.work()
        self.assertEqual(work.status, 'waiting')
        self.assertIn('names no project manager', work.finding)
        revision = work.revision
        self.assertFalse(factory.run_once(work.pk))
        self.assertEqual(self.work().revision, revision)   # waiting again writes nothing
        # Nobody stands in, not even the PMO Lead who started the work.
        self.assertIsNone(factory.profile(self.work(), recovery=True)[1]['executor_id'])
        role_sync.name_pm(self.pat, self.project, self.camala, {'intake': self.bid.pk, 'assignment_evidence': None})
        self.assertEqual(factory.profile(self.work())[1]['executor_id'], self.camala.pk)

    def test_the_governed_coordinators_accountable_person_is_who_the_work_runs_as(self):
        from apps.agents.factory_coordinator import configured

        self.command('--apply')
        self.post(self.camala)
        _, value = configured(self.work())
        self.assertEqual(value['planner_id'], self.camala.pk)

    def test_synthetic_organisations_are_left_as_they_are(self):
        before = Configuration.objects.count()
        with self.assertRaisesMessage(CommandError, 'not an operational organisation'):
            self.command('--apply', tenant='psl-demo')
        self.assertEqual(Configuration.objects.count(), before)
        self.command('--apply')
        self.assertFalse(Configuration.objects.filter(case__synthetic=True, component__in=settings_.COMPONENTS).exists())

    def test_setup_shows_every_line_in_force_read_only(self):
        self.client.force_login(self.ada)
        path = f'/api/v1/setup/{self.home.pk}/execution-settings'
        before = self.client.get(path).json()
        self.assertEqual({row['in_force'] for row in before['items']}, {False})
        self.command('--apply')
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(len(body['items']), len(settings_.COMPONENTS))
        self.assertEqual({row['in_force'] for row in body['items']}, {True})
        commercial = next(row for row in body['items'] if row['line'] == COMMERCIAL)
        self.assertEqual(commercial['coordinator'], 'Governed coordinator')
        self.assertEqual(commercial['people'], [{'field': 'Information resolver', 'role': 'PM'},
                                                {'field': 'Publisher', 'role': 'PM'}])
        self.assertEqual(commercial['limits']['max_steps'], 60)
        self.assertEqual(self.client.post(path, {}, content_type='application/json').status_code, 405)


class RfpReviewBeforeProjectManagerTests(TestCase):
    """11 Dec 2026 (finding 51): a new bid's department review waited for a PM that only its own result lets the PMO Lead
    assign. Production-like: a real bid, the specialist-source policy in force with P45, the review's work enrolled."""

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
    command = ExecutionSettingsTests.command

    def enrolled(self):
        from apps.agents import specialist_memory
        from apps.workflows import native_stations
        from apps.workflows.models import NativeStation

        self.command('--apply')
        self.assertFalse(self.project.synthetic)
        # As on production: the organisation's specialist-source policy (every process, P45 included) reaches the project.
        call_command('activate_specialist_reading', tenant='acme', model='test-model', apply=True, stdout=StringIO())
        self.assertEqual(resolve(specialist_memory.COMPONENT, self.project).status, 'ACTIVE')
        station = NativeStation.objects.get(process='P45', subject_pk=str(self.bid.pk))
        return native_stations.enroll(station.pk)

    def test_the_review_of_a_new_bid_goes_to_the_pmo_lead_who_assigns_bids_not_to_a_pm_it_cannot_have_yet(self):
        work = self.enrolled()
        _, value = factory.profile(work)
        self.assertEqual(value['information_resolver_id'], self.pat.pk)
        factory.run_once(work.pk)
        work.refresh_from_db()
        self.assertNotIn('project manager', work.finding)
        self.assertNotEqual(work.status, 'waiting')

    def test_once_a_pm_is_named_the_review_goes_to_the_pm_again(self):
        work = self.enrolled()
        role_sync.name_pm(self.pat, self.project, self.camala, {'intake': self.bid.pk, 'assignment_evidence': None})
        _, value = factory.profile(FactoryWork.objects.get(pk=work.pk))
        self.assertEqual(value['information_resolver_id'], self.camala.pk)

    def test_the_fallback_is_only_for_the_rfp_review_and_changes_nobody_s_authority(self):
        from types import SimpleNamespace

        work = self.enrolled()
        config = resolve(DEFINITIONS['process-handoff/v1']['component'], self.project).configuration
        value = {'information_resolver_id': None}
        other = SimpleNamespace(definition='process-handoff/v1', case=self.project, native_station=SimpleNamespace(process='P46'))
        with self.assertRaisesMessage(settings_.RoleMissing, 'names no project manager'):
            settings_.people(other, config, value)          # another process still waits for its PM
        self.assertEqual(settings_.people(work, config, value)['information_resolver_id'], self.pat.pk)
        # Camala is not the bid assigner: she still cannot assign, and nobody gained the right to.
        self.post(self.pat, user=self.camala, status=404)

    def test_a_review_that_waited_for_a_pm_resumes_after_the_fix_with_no_manual_change(self):
        from apps.workflows import factory_progress
        from apps.workflows.models import FactoryProgress

        work = self.enrolled()
        old = ('owner_needed: Waiting for a project manager: Who does what names no project manager for this project. '
               'Name one in Setup, Who does what; the work carries on the next time it runs.')
        FactoryWork.objects.filter(pk=work.pk).update(status='waiting', finding=old)
        FactoryProgress.objects.filter(work=work).update(status='held')
        from importlib import import_module
        from django.apps import apps as django_apps
        import_module('apps.workflows.migrations.0131_wake_rfp_review_waiting_for_pm').wake(django_apps, None)
        job = FactoryProgress.objects.get(work=work)
        self.assertEqual(job.status, 'waiting')
        factory_progress.run_once(work_id=work.pk)
        work.refresh_from_db()
        self.assertNotIn('project manager', work.finding)
        self.assertNotEqual(FactoryProgress.objects.get(work=work).status, 'held')

    def test_the_assignment_read_says_whether_the_review_has_reached_the_department(self):
        self.assertTrue(self.screen()['review_reached'])      # no specialist review in force for this bid: nothing to wait for
        self.enrolled()
        self.assertFalse(self.screen()['review_reached'])
        self.post(self.camala, status=422)                   # the same check the assignment itself makes
        self.assertTrue(self.screen()['review_reached'] is False)

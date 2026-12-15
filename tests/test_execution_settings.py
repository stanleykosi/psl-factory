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
        from apps.core.read_observation import observation_scope
        from apps.policy.role_assignments import COMPONENT
        from apps.policy.services import reference_values, resolve

        with observation_scope():
            original = settings_.holder(self.project, 'PM')
            assignment = resolve(COMPONENT, self.project).configuration
            rows = reference_values(assignment)
            rows[0]['user_id'] = -99
            with self.assertNumQueries(0):
                self.assertEqual(settings_.holder(self.project, 'PM'), original)
                self.assertNotEqual(reference_values(assignment)[0]['user_id'], -99)
        kofi = get_user_model().objects.create_user('kofi@acme.example', first_name='Kofi')
        role_sync.name_pm(self.pat, self.project, kofi, {'intake': self.bid.pk, 'assignment_evidence': None})
        with observation_scope():
            self.assertEqual(settings_.holder(self.project, 'PM'), kofi.pk)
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


class RfpHasNoReviewBeforeProjectManagerTests(TestCase):
    """11 Dec 2026 (design engineer: "remove the review"): a logged RFP goes straight to the PMO Lead to assign the PM.
    Production-like: a real bid and the real specialist-source policy in force with P45 in it."""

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

    def policy(self):
        from apps.agents import specialist_memory

        self.command('--apply')
        self.assertFalse(self.project.synthetic)
        call_command('activate_specialist_reading', tenant='acme', model='test-model', apply=True, stdout=StringIO())
        value = resolve(specialist_memory.COMPONENT, self.project)
        self.assertEqual(value.status, 'ACTIVE')
        self.assertIn('P45', value.configuration.envelope['value']['processes'])

    def test_logging_an_rfp_makes_no_department_handoff_and_the_pmo_lead_assigns_at_once(self):
        from apps.workflows import native_stations
        from apps.workflows.models import NativeStation

        self.policy()
        self.assertFalse(NativeStation.objects.filter(process='P45').exists())
        self.assertFalse(native_stations.enabled_for(self.project, 'P45'))
        self.assertFalse(FactoryWork.objects.filter(case=self.project, definition='process-handoff/v1').exists())
        self.assertNotIn('review_reached', self.screen())
        self.post(self.camala)
        self.assertEqual(FactoryWork.objects.filter(case=self.project, definition=COMMERCIAL).count(), 1)

    def test_assignment_does_not_consult_a_p45_station_even_if_one_was_enrolled_before(self):
        from apps.workflows import native_stations
        from apps.workflows.models import NativeStation

        self.policy()
        old = NativeStation.objects.create(process='P45', subject_model='pmo.rfpintake', subject_pk=str(self.bid.pk))
        native_stations.enroll_next()
        old.refresh_from_db()
        self.assertIsNone(old.work_id)                      # the worker never enrols a P45 handoff
        self.assertIsNone(native_stations.receive_advice('P45', self.bid, self.pat, case=self.project))
        self.post(self.camala)

    def test_the_migration_stops_a_waiting_or_blocked_p45_handoff_and_assignment_then_works(self):
        from importlib import import_module
        from django.apps import apps as django_apps
        from apps.workflows.models import FactoryProgress, NativeStation

        self.policy()
        from apps.core.models import Evidence

        source = Evidence.objects.filter(case=self.project).first()

        def handoff(process, status, tag):
            station = NativeStation.objects.create(process=process, subject_model='pmo.rfpintake', subject_pk=str(self.bid.pk) + tag)
            work = FactoryWork.objects.create(
                definition='process-handoff/v1', actor=self.pat, case=self.project, key='k-' + tag, business_key='b-' + tag,
                request={'process': process, 'station': station.pk}, request_hash='h', source_head=source, status=status,
                finding='The specialist findings have not reached this department yet.')
            station.work = work
            station.save(update_fields=['work'])
            FactoryProgress.objects.create(work=work, requested_by=self.pat, status='held', available_at=timezone.now())
            return work

        stopped = [handoff('P45', 'waiting', 'w'), handoff('P45', 'blocked', 'b')]
        done = handoff('P45', 'followup_needed', 'v')
        other = handoff('P51', 'waiting', 'o')

        import_module('apps.workflows.migrations.0132_stop_rfp_review_handoffs').stop(django_apps, None)

        for work in stopped:
            work.refresh_from_db()
            self.assertEqual((work.status, work.cancel_requested), ('cancelled', True))
            self.assertIn('Not needed: bid review removed (11 Dec 2026)', work.finding)
            self.assertEqual(FactoryProgress.objects.get(work=work).status, 'paused')
        other.refresh_from_db()
        self.assertEqual((other.status, other.cancel_requested), ('waiting', False))   # another process's handoff is untouched
        done.refresh_from_db()
        self.assertEqual(done.status, 'followup_needed')
        self.post(self.camala)

    def test_another_process_s_handoff_still_runs_as_before(self):
        from apps.workflows import native_stations

        self.policy()
        exempt = native_stations.no_handoff_processes()
        self.assertTrue({'P09', 'P11', 'P45', 'P51'} <= exempt)    # every PMO-department step (12 Dec 2026)
        self.assertTrue({'F02', 'F40'} <= exempt)    # every Finance step too (13 Dec 2026, "Yes, all Finance")
        self.assertFalse(native_stations.enabled_for(self.project, 'P51'))
        self.assertFalse(native_stations.enabled_for(self.project, 'P11'))
        self.assertFalse(native_stations.enabled_for(self.project, 'F02'))

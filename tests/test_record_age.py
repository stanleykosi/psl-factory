"""24 Dec 2026 (finding P69): a line works from a record for 31 days, not 24 hours, and `raise_record_age` brings an
existing organisation there, work already started included (audited, repeatable, a project's own setting kept).

Real services and PostgreSQL. The 24-hour settings are put in force first, as they are on production. Time is moved
forward only where a line reads the age of its record; no model call is made.
"""
import os
import tempfile
import uuid
from contextlib import contextmanager
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from adapters.factory_invoices import MockFactoryInvoiceAdapter
from apps.core.models import Audit, Case, Evidence
from apps.core.services import add_evidence
from apps.identity import intake
from apps.identity.actions import ACTIONS
from apps.policy import execution_settings as settings_
from apps.policy import organisation_rules, scopes
from apps.policy.models import Configuration
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import reference_values, resolve, transition
from apps.workflows import factory, native_stations, record_age
from apps.workflows.models import FactoryWork, HumanTask
from tests import factory_rfp_helpers as rfp_helpers
from tests import test_execution_allowance as allowance
from tests import test_finance_month_books as books
from tests import test_finance_schedules_finish as schedules_finish
from tests import test_intuit_connection as grants
from tests import test_minutes_transcript as transcript
from tests.helpers import rev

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

    def test_bulk_assessment_refuses_an_unrelated_execution_change(self):
        self.old_settings()
        work = self.started()
        rules = settings_.organisation_rules.current_set('acme', False)
        sources = {s.configuration.component: s for s in settings_.organisation_rules.active_sources('acme', False)}
        target = sources[HANDOFF].configuration
        original = record_age.reference_values

        def values(config):
            if config.pk == target.pk:
                return [dict(original(config)[0], max_steps=999)]
            return original(config)

        with mock.patch.object(record_age, 'reference_values', side_effect=values):
            self.assertEqual(record_age._assess(rules, sources, work, False), record_age.OTHER_CHANGES)
        self.assertEqual(FactoryWork.objects.get(pk=work.pk).policy_id, work.policy_id)

    def test_revoked_copy_is_not_missing_during_preview_or_rollout(self):
        self.old_settings()
        rule_set = organisation_rules.current_set('acme', False)
        prior = resolve(HANDOFF, self.project).configuration
        transition(rule_set.applier, prior.pk, 'revoked')
        _, projects, _ = record_age.preview(rule_set)
        for project, changing, _ in projects:
            if project == self.project:
                self.assertNotIn(HANDOFF, changing)
        self.run_command('--apply')
        self.assertEqual(resolve(HANDOFF, self.project).status, 'REVOKED')
        self.assertEqual(self.value(HANDOFF, self.earlier)['max_age_seconds'], MONTH)
        self.assertEqual(self.value(COMMERCIAL, self.project)['max_age_seconds'], MONTH)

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

    def test_empty_refusal_still_fails_the_rollout(self):
        with mock.patch.object(record_age, 'apply', return_value=([], [(self.project, [], [], '')], {})):
            with self.assertRaisesMessage(CommandError, 'Projects refused: 1'):
                self.run_command('--apply')

    def test_an_organisation_without_a_home_is_refused(self):
        with self.assertRaisesMessage(CommandError, 'nothing was changed'):
            self.run_command('--apply', tenant='nobody')


def borrow(namespace, source, *names):
    """Take another test class's helpers without also running its tests."""
    for name in names:
        namespace[name] = next(k.__dict__[name] for k in source.__mro__ if name in k.__dict__)


@contextmanager
def later(days):
    """Every clock read is `days` on."""
    at = timezone.now() + timedelta(days=days)
    with mock.patch('django.utils.timezone.now', return_value=at):
        yield


@contextmanager
def the_fixture_is_the_organisation():
    """The raise is for real (operational) organisations only. The Finance and RFP fixtures are built on sample projects
    with sample providers, so here the command is pointed at the sample organisation; everything else is unchanged."""
    current, sources, copy = (organisation_rules.current_set, organisation_rules.active_sources,
                              organisation_rules.apply_to_existing_projects)

    def setting(config):
        return config.component in settings_.COMPONENTS and Audit.objects.filter(
            case_id=config.case_id, action__in=(settings_.IN_FORCE, settings_.COPIED), data__configuration=config.pk).exists()

    with mock.patch.object(organisation_rules, 'current_set', lambda tenant, synthetic: current(tenant, True)), \
            mock.patch.object(organisation_rules, 'active_sources', lambda tenant, synthetic, **kw: sources(tenant, True, **kw)), \
            mock.patch.object(organisation_rules, 'apply_to_existing_projects',
                              lambda tenant, synthetic, *a, **kw: copy(tenant, True, *a, **kw)), \
            mock.patch.object(settings_, 'organisation_setting', setting), \
            mock.patch.object(record_age, '_projects', lambda rows: Case.objects.filter(
                tenant=rows.tenant, synthetic=True, kind='project').exclude(pk=rows.home_id).order_by('pk')):
        yield


class Organisation:
    """The fixture's project becomes its organisation's home, and its line setting the organisation's (as put_in_force
    leaves a home: its own version in force, and the same values published for the organisation). Projects that are not
    the home are covered by the real-organisation cases."""

    def as_the_organisations(self, actor, case, component):
        try:                                    # the RFP and invoice fixtures have no organisation set-up account yet
            intake.current(actor, case.tenant, 'manage_access')
        except PermissionDenied:
            root = get_user_model().objects.create_superuser('record-age-root')
            intake.provision(root, actor, case.tenant, {
                'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True, 'kinds': ['project'],
                'allowed_actions': sorted(set(ACTIONS)), 'initial_actions': sorted(set(ACTIONS)), 'classification': 'synthetic',
                'staff_lifecycle': {'invite_minutes': 30, 'allow_invite': True, 'allow_deactivation': True,
                                    'allow_profile_edit': True, 'allow_roster': True}},
                timezone.now() + timedelta(days=1), True, 'Synthetic organisation set-up')
        if organisation_rules.current_set(case.tenant, True) is None:
            organisation_rules.register(actor, case, actor)
        registered = organisation_rules.current_set(case.tenant, True)
        self.assertEqual(registered.home_id, case.pk)
        applier = registered.applier
        organisation_rules._grant(applier, case)
        proof = add_evidence(applier, case.pk, 'policy_decision', 'The organisation’s line settings.', 'synthetic:test')
        current = resolve(component, case).configuration
        twin = draft_operator_policy(applier, case.pk, component, reference_values(current)[0], proof.pk, timezone.now())
        transition(applier, twin.pk, 'validated')
        source = scopes.create(applier, twin.pk, 'organization', case.tenant, [])
        scopes.transition(applier, source.pk, 'validated')
        scopes.transition(applier, source.pk, 'active')
        Audit.objects.create(case=case, actor=applier, action=settings_.IN_FORCE,
                             data={'configuration': current.pk, 'component': component})

    def raise_(self, *flags, refused_project=None):
        out = StringIO()
        with the_fixture_is_the_organisation():
            if refused_project is None:
                call_command('raise_record_age', '--tenant', self.tenant, *flags, stdout=out)
            else:
                with self.assertRaisesMessage(CommandError, 'Projects refused: 1'):
                    call_command('raise_record_age', '--tenant', self.tenant, *flags, stdout=out)
                self.assertIn(f'{refused_project}: not applied (', out.getvalue())
        return out.getvalue()

    def age(self, component, case):
        return reference_values(resolve(component, case).configuration)[0]['max_age_seconds']

    @staticmethod
    def row(work):
        return FactoryWork.objects.filter(pk=work.pk).values().get()

    def assert_stays(self, work, component, why, *, refused_project=None):
        """Skipped with its reason; the work is untouched and the project keeps that line's old setting."""
        before = self.row(work)
        out = self.raise_('--apply', refused_project=refused_project)
        self.assertIn(f'Skipped work {work.pk} ', out)
        self.assertIn(why, out)
        self.assertEqual(self.row(work), before)
        self.assertEqual(self.age(component, work.case), DAY)
        self.assertEqual(resolve(component, work.case).configuration.pk, work.policy_id)
        self.assertFalse(Audit.objects.filter(action='factory.record_age_raised', data__work=work.pk).exists())


SCHEDULES = 'OPS.factory_schedules_execution'
LEDGER = 'OPS.factory_ledger_execution'


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class SchedulesFollowTests(Organisation, TestCase):
    """Like production work 51: started from the QuickBooks read, its station records written, stopped on a 2 day old source."""
    borrow(locals(), schedules_finish.SchedulesFinishTests, 'base', 'setup', 'read', 'url', 'hub', 'post', 'page', 'save', 'draft',
           'map_rows', 'set_maps', 'api', 'read_later', 'review_rules', 'setUp', 'unset_controls', 'prepared', 'confirm', 'quiet_books',
           'parent', 'offered', 'press', 'recorded', 'set_check', 'set_all_maps', 'started', 'draw', 'year_to_date_books')

    def test_it_follows_the_raise_and_runs_its_next_step(self):
        from apps.workflows import factory_schedules
        from apps.workflows.models import FactoryActivity, FactoryAttempt

        work, api = self.started(self.year_to_date_books())     # balances to zero, so nothing holds the schedule
        self.tenant = self.case.tenant
        self.as_the_organisations(self.f['actor'], self.case, SCHEDULES)
        self.assertEqual(self.age(SCHEDULES, self.case), DAY)
        factory.run_once(work.pk)                       # the first step: investigate
        with later(2):
            factory.run_once(work.pk)
        work.refresh_from_db()
        self.assertEqual((work.status, work.finding), ('blocked', 'Current configured intake evidence required'))
        self.assertIsNone(factory_schedules.schedule(work))
        pinned, facts = work.policy_id, self.row(work)
        records = list(FactoryAttempt.objects.filter(activity__work=work).order_by('pk').values_list('pk', flat=True))
        self.assertTrue(records)

        self.assertIn(f'Moved work {work.pk} ', self.raise_('--apply'))
        work.refresh_from_db()
        self.assertNotEqual(work.policy_id, pinned)
        self.assertEqual((work.status, self.age(SCHEDULES, self.case)), ('ready', MONTH))
        for kept in ('actor_id', 'source_head_id', 'request', 'budget_used', 'budget_limit', 'plan_revision', 'business_key'):
            self.assertEqual(self.row(work)[kept], facts[kept], kept)
        self.assertEqual(list(FactoryAttempt.objects.filter(activity__work=work).order_by('pk').values_list('pk', flat=True)), records)

        with later(2):                                  # still 2 days on: the same source now serves
            factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertNotIn('policy_changed', work.finding)
        self.assertIsNotNone(factory_schedules.schedule(work), work.finding)     # its next step: the schedule is prepared
        self.assertGreater(work.budget_used, facts['budget_used'])


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class VerifiedMonthTests(Organisation, TestCase):
    """A month the Finance Lead approved stays finished through the raise (#481), and can still be checked again."""
    borrow(locals(), books.MonthBooksTests, 'setUp', 'read', 'ledger_rules', 'url', 'hub', 'post', 'chidi', 'month_line',
           'review_rules', 'confirmer', 'detail', 'command', 'finished_month', 'state', 'later')

    def approved(self):
        work = self.finished_month()
        self.tenant = self.case.tenant
        self.as_the_organisations(self.f['actor'], self.case, LEDGER)
        return work

    def test_the_approved_month_is_untouched_and_still_reads_as_finished(self):
        from apps.finance.month_hub import ledger_checked
        from apps.finance.report_models import ReportLedgerReading
        from apps.workflows import factory_ledger

        work = self.approved()
        before = self.row(work)
        out = self.raise_('--apply')
        self.assertIn(f'Skipped work {work.pk} ', out)
        self.assertIn('it is finished', out)
        self.assertEqual(self.row(work), before)
        self.assertEqual(self.age(LEDGER, self.case), MONTH)
        work = FactoryWork.objects.select_related('case', 'actor', 'policy', 'source_head').get(pk=work.pk)
        self.assertEqual(self.state()[0], 'ready')
        self.assertTrue(ledger_checked(self.lead, self.case, books.PERIOD, ReportLedgerReading.objects.get()))
        panel = factory_ledger.projection(self.lead, work)
        self.assertEqual((panel['native']['stage'], panel['readiness_changed']), ('complete', False), panel['finding'])

    def test_checking_it_again_after_the_raise_runs_under_the_new_setting(self):
        work = self.approved()
        pinned = work.policy_id
        self.raise_('--apply')
        changed = books.books(changed=True)
        changed['accounts'][0]['closing'] = '-1200.00'
        self.read(changed)
        self.assertEqual(self.state()[2], 'Check the new figures')
        with the_fixture_is_the_organisation():
            self.assertEqual(self.post('ledger/start').status_code, 200)
            factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertNotIn('policy_changed', work.finding)
        self.assertNotEqual(work.status, 'blocked', work.finding)
        self.assertNotEqual(work.policy_id, pinned)
        self.assertEqual(work.policy_id, resolve(LEDGER, self.case).configuration.pk)
        self.assertTrue(Audit.objects.filter(action='factory.record_age_raised', data__work=work.pk).exists())


class InvoiceStaysTests(Organisation, TestCase):
    """An accepted milestone proof, then Finance's review: each keeps the invoice on its setting."""

    def test_proof_and_review_each_keep_the_work_and_the_setting(self):
        from apps.finance.models import InvoiceIssue, InvoiceReview
        from tests import test_invoice_milestone_proof as proof

        kept = {}
        real = proof.factory_progress.run_once
        case = self

        def watch(*args, **kwargs):
            done = real(*args, **kwargs)
            if not kept:
                from apps.workflows.models import InvoiceMilestoneProof
                row = InvoiceMilestoneProof.objects.order_by('-pk').first()
                task = row and HumanTask.objects.filter(kind='factory_review', status='open', context__work=row.work_id).first()
                if task:                                  # the proof is accepted and the invoice waits for Finance
                    work = FactoryWork.objects.select_related('case', 'actor').get(pk=row.work_id)
                    FactoryWork.objects.filter(pk=work.pk).update(lease_until=None)
                    work.refresh_from_db()
                    case.tenant = work.case.tenant
                    case.as_the_organisations(work.actor, work.case, 'OPS.factory_execution')
                    case.assertFalse(InvoiceReview.objects.exists())
                    # The proof fixture also creates a same-tenant project without rollout grants.
                    case.assert_stays(work, 'OPS.factory_execution', 'milestone proof was accepted', refused_project='Separate sample')
                    kept['work'] = work.pk
            return done

        with mock.patch.object(proof.factory_progress, 'run_once', watch):
            proof.InvoiceMilestoneProofTests.test_private_pdf_and_successor_unlock_only_exact_draft_and_finance_review(self)
        work = FactoryWork.objects.select_related('case', 'actor').get(pk=kept['work'])

        self.assertEqual(InvoiceReview.objects.filter(invoice=work.invoice).count(), 1)
        self.assert_stays(work, 'OPS.factory_execution', 'Finance has already reviewed its invoice', refused_project='Separate sample')



class IssuedInvoiceStaysTests(Organisation, TransactionTestCase):
    def test_an_issued_invoice_keeps_the_work_and_the_setting(self):
        from apps.finance.models import InvoiceIssue
        from tests import factory_helpers
        from tests.obligation_helpers import factory_approve_identified

        data = factory_helpers.fixture()
        work = data['work']
        factory.run_until_wait(work.pk)
        factory_approve_identified(data)          # the invoice's identity is bound, as issuing requires, then Finance approves
        with tempfile.TemporaryDirectory() as directory:
            adapter = MockFactoryInvoiceAdapter(directory)
            for _ in range(20):
                factory.run_once(work.pk, adapter=adapter)
                if InvoiceIssue.objects.exists():
                    break
        FactoryWork.objects.filter(pk=work.pk).update(lease_until=None)
        work = FactoryWork.objects.select_related('case', 'actor').get(pk=work.pk)
        self.assertTrue(InvoiceIssue.objects.exists(), work.finding)
        self.assertNotIn(work.status, record_age.OVER, work.finding)
        self.tenant = work.case.tenant
        self.as_the_organisations(data['actor'], work.case, 'OPS.factory_execution')
        self.assert_stays(work, 'OPS.factory_execution', 'already sent or recorded something')


class RfpSentStaysTests(Organisation, TestCase):
    def test_a_sent_bid_keeps_the_work_and_the_setting(self):
        from apps.documents.models import PublicationReceipt

        data = rfp_helpers.configured()
        actor, case = data['actor'], data['case']
        value = dict(data['value'], max_age_seconds=DAY)
        config = draft_operator_policy(actor, case.pk, 'OPS.factory_rfp_execution', value, data['evidence']['policy_decision'].pk,
                                       timezone.now())
        transition(actor, config.pk, 'validated')
        transition(actor, config.pk, 'active')
        data['value'] = value
        work = rfp_helpers.start(data)
        rfp_helpers.reviewed_document(data, work)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertTrue(PublicationReceipt.objects.filter(publication__factory_work=work).exists(), work.finding)
        self.assertNotIn(work.status, record_age.OVER, work.finding)
        self.tenant = case.tenant
        self.as_the_organisations(actor, case, 'OPS.factory_rfp_execution')
        self.assert_stays(work, 'OPS.factory_rfp_execution', 'already sent or recorded something')


class ClientMinutesTests(TestCase):
    """The real organisation path, like production work 12: the PM uploads the transcript, Tola reads it (mocked), the PM
    confirms, and two days later the line says the notes are too old."""
    borrow(locals(), RaiseRecordAgeTests, 'setUp_organisation', 'url', 'read', 'send', 'draft', 'review', 'in_force_rules', 'fresh',
           'screen', 'post', 'command', 'value', 'lines', 'old_settings', 'run_command', 'kept_facts')
    set_up_organisation = allowance.RaiseExecutionAllowanceTests.__dict__['setUp']
    MINUTES = 'OPS.factory_minutes_execution'

    def setUp(self):
        self.set_up_organisation()
        self.old_settings()
        out = StringIO()
        call_command('apply_minutes_reading', '--tenant', 'acme', '--apply', stdout=out)
        self.assertEqual(self.value(self.MINUTES, self.project)['max_age_seconds'], DAY)
        self.post(self.camala)                                  # the bid assignment makes her the project's PM
        self.actor = self.camala
        self.client.force_login(self.camala)

    def api(self, suffix=''):
        return f'/api/v1/work/{self.work.pk}/minutes{suffix}'

    def minutes_read(self):
        return self.client.get(self.api()).json()

    def minutes_post(self, suffix, body):
        read = self.minutes_read()
        response = self.client.post(self.api(suffix), {'expected_revision': read['expected_revision'],
                                                       'case_revision': read['case_revision'], **body}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)

    def advance(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()

    def confirmed(self):
        from apps.pmo import minutes_template

        template = minutes_template.ensure(self.project)
        reading = transcript.TranscriptMinutesTests.reading(self)
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), mock.patch('adapters.case_uploads.put'), \
                mock.patch('adapters.openrouter.completion', return_value=(reading, 'gen-1', 'test/model')):
            response = self.client.post(f'/api/v1/projects/{self.project.pk}/minutes/intake', {
                'idempotency_key': 'age-1', 'case_revision': rev(self.project), 'audience': 'client', 'template_id': template.pk,
                'background': 'false',
                # a text file: the sample PDF can exceed the reader's memory limit on a developer's Mac
                'notes_file': SimpleUploadedFile('kickoff.txt', '\n'.join(
                    (transcript.DECISION, transcript.CLIENT_SENDS, transcript.PSL_PLAN, transcript.PSL_REPORT)).encode(), 'text/plain')})
            self.assertEqual(response.status_code, 200, response.content)
            self.work = FactoryWork.objects.get(key='age-1')
            self.advance()
        read = self.minutes_read()
        self.minutes_post('/confirmation', {'minutes': {
            'kind': 'status', 'occurred_at': (timezone.now() - timedelta(hours=1)).isoformat(), 'purpose': 'Kick-off',
            'summary': 'The plan was agreed.', 'participant_ids': [self.camala.pk], 'existing_action_ids': [], 'actions': [],
            'decisions': [{'text': 'Start from the signed scope.', 'evidence_id': read['notes_evidence_id'], 'change_evidence_id': None}],
        }, 'extraction_id': read['extraction_id']})

    def test_it_follows_the_raise_and_the_minutes_are_drafted(self):
        from apps.workflows import factory_minutes

        self.confirmed()
        with later(2):
            self.advance()
            self.assertTrue(self.minutes_read()['notes']['too_old'])
        self.assertIsNone(factory_minutes.document(self.work))
        pinned, facts = self.work.policy_id, self.kept_facts(self.work)
        evidence = list(Evidence.objects.filter(case=self.project).exclude(kind='policy_decision').order_by('pk')
                        .values_list('pk', 'sha256'))

        self.assertIn(f'Moved work {self.work.pk} ', self.run_command('--apply'))
        self.work.refresh_from_db()
        self.assertNotEqual(self.work.policy_id, pinned)
        self.assertEqual(self.kept_facts(self.work), facts)
        self.assertEqual(list(Evidence.objects.filter(case=self.project).exclude(kind='policy_decision').order_by('pk')
                              .values_list('pk', 'sha256')), evidence)

        with later(2):
            self.advance()
            read = self.minutes_read()
        self.assertNotIn('policy_changed', self.work.finding)
        self.assertFalse(read['notes']['too_old'])
        self.assertIsNotNone(factory_minutes.document(self.work), self.work.finding)      # its next step: the draft
        self.assertGreater(self.work.budget_used, facts['budget_used'])

    def test_finished_minutes_the_pm_recorded_as_sent_stay_finished(self):
        from apps.pmo.models import MinutesSentRecord

        self.confirmed()
        self.advance()
        version = self.minutes_read()['document']['version_id']
        self.minutes_post('/review-request', {'version_id': version})
        self.advance()
        self.client.force_login(self.pat)                       # the PMO Lead reviews client minutes, not their PM
        self.minutes_post_review(self.minutes_read(), version)
        self.client.force_login(self.camala)
        self.advance()
        self.minutes_post('/sent', {'sent_to': 'Client lead', 'how': 'email', 'sent_on': timezone.localdate().isoformat(),
                                    'operation_key': str(uuid.uuid4())})
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)     # the PM's record finishes the line
        before = FactoryWork.objects.filter(pk=self.work.pk).values().get()
        out = self.run_command('--apply')
        self.assertIn(f'Skipped work {self.work.pk} ', out)
        self.assertIn('it is finished', out)
        self.assertEqual(FactoryWork.objects.filter(pk=self.work.pk).values().get(), before)
        self.assertEqual(MinutesSentRecord.objects.count(), 1)
        read = self.minutes_read()
        self.assertEqual((read['stage'], read['document']['version_id']), ('complete', version))

    def minutes_post_review(self, read, version):
        response = self.client.post(f'/api/v1/work/{self.work.pk}/reviews', {
            'kind': 'document', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
            'version_id': version, 'verdict': 'approve', 'note': 'Reviewed.'}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)


class RefusedByTheDatabaseTests(TestCase):
    borrow(locals(), RaiseRecordAgeTests, 'setUp_organisation', 'url', 'read', 'send', 'draft', 'review', 'in_force_rules', 'setUp',
           'fresh', 'screen', 'post', 'command', 'value', 'enrol', 'lines', 'old_settings', 'run_command', 'started')

    def test_one_refusal_undoes_that_project_and_leaves_the_others_raised(self):
        self.old_settings()
        work = self.started()
        before = FactoryWork.objects.filter(pk=work.pk).values().get()
        with connection.cursor() as cursor:       # a real database refusal for this project's work; the test rolls it back
            cursor.execute(
                'CREATE FUNCTION test_refuse_move() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN '
                f"IF NEW.case_id = '{work.case_id}' AND NEW.policy_id <> OLD.policy_id THEN RAISE EXCEPTION 'refused for the test'; "
                'END IF; RETURN NEW; END $$')
            cursor.execute(f'CREATE TRIGGER test_refuse_move BEFORE UPDATE ON {FactoryWork._meta.db_table} '
                           'FOR EACH ROW EXECUTE FUNCTION test_refuse_move()')
        output = StringIO()
        with self.assertRaisesMessage(CommandError, 'Projects refused: 1'):
            call_command('raise_record_age', '--tenant', 'acme', '--apply', stdout=output)
        out = output.getvalue()
        self.assertIn(f'{self.project.title}: not applied (The record check refused a started work (', out)
        self.assertIn('refused for the test', out)
        self.assertIn('refused: 1', out)
        self.assertIn('Started work: moved 0; skipped 0.', out)
        self.assertEqual(FactoryWork.objects.filter(pk=work.pk).values().get(), before)
        for name in self.lines():
            self.assertEqual(self.value(name, self.project)['max_age_seconds'], DAY, name)
            for case in (self.home, self.earlier):
                self.assertEqual(self.value(name, case)['max_age_seconds'], MONTH, (case.title, name))

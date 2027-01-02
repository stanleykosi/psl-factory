"""2 Jan 2027: finished work that is opened again carries on by itself.

Every case goes through the real background runner (`factory_progress.run_once`), never `factory.run_until_wait`, which goes
round the background request and hid this fault. Real services and PostgreSQL, made-up records; QuickBooks is never called.
"""
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.finance.forecast_models import ForecastRun
from apps.policy.services import resolve
from apps.workflows import factory, factory_archive, factory_ledger, factory_progress, factory_schedules
from apps.workflows.models import FactoryProgress, FactoryWork
from tests import test_factory_archive as archive
from tests import test_factory_schedules as schedules
from tests import test_finance_month_books as books
from tests import test_forecast_approval as approval
from tests import test_intuit_connection as grants
from tests import test_record_age as age
from tests.helpers import rev


def without_tests(namespace, source):
    """Use another test class's set-up and helpers without running its tests again."""
    for name in dir(source):
        if name.startswith('test_'):
            namespace[name] = None


def run(work, steps=60):
    """The background worker, until it has nothing to do for this work or the request stops being due."""
    for _ in range(steps):
        if factory_progress.run_once(work_id=work.pk) is None:
            break
        if FactoryProgress.objects.get(work=work).status != 'queued':
            break
    work.refresh_from_db()
    job = FactoryProgress.objects.filter(work=work).first()
    return job and job.status


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class ReopenedMonthTests(age.Organisation, TestCase):
    """The ledger month of the live site: approved and finished, then QuickBooks' figures change."""
    age.borrow(locals(), books.MonthBooksTests, 'setUp', 'read', 'ledger_rules', 'url', 'hub', 'post', 'chidi', 'review_rules',
               'confirmer', 'detail', 'command', 'state')

    def approved(self):
        self.review_rules(self.lead)
        self.ledger_rules()
        self.read()
        work = FactoryWork.objects.get(pk=self.post('ledger/start').json()['work_id'])
        self.assertEqual(run(work), 'waiting', work.finding)
        self.person = self.confirmer()
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        run(work)
        check = factory_ledger.lineage(work).checks.get()
        done = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': self.f['e']['policy_decision'].pk,
                                   'verdict': 'approve', 'reason': ''}, self.lead)
        self.assertEqual(done.status_code, 201, done.content[:400])
        self.assertEqual(run(work), 'finished', work.finding)
        self.assertEqual(work.status, 'verified', work.finding)
        return work

    def moved(self):
        data = books.books()
        data['accounts'][0]['closing'], data['accounts'][1]['closing'] = '-1100.00', '300.00'
        return self.read(data)

    def reopen_without_queuing(self, work):
        """What the live site did: the work went back to ready and nothing queued its finished request."""
        before = factory_ledger.lineage(work)
        self.moved()
        source = books.month_books.prepare(self.lead, self.case, books.PERIOD, 'ledger', books.month_books.newest_to_check(
            self.lead, self.case, books.PERIOD))['ledger_source']
        self.case.refresh_from_db()
        factory_ledger.correct(self.lead, work.pk, work.revision, self.case.revision, source.pk, before.pk, 'Checked again.', reopened=True)
        work.refresh_from_db()
        self.assertEqual((work.status, work.background_progress.status), ('ready', 'finished'))

    def card(self, who=None):
        return books.item(self.hub(who or self.lead), 'ledger')

    def assert_read_again(self, work):
        self.assertEqual(run(work), 'waiting', work.finding)
        lineage = factory_ledger.lineage(work)
        self.assertIsNotNone(lineage.predecessor_id)
        self.assertEqual(self.detail(work, self.lead)['stage'], 'observation')

    def test_checking_the_new_figures_carries_on_and_the_press_takes_over_the_request(self):
        work = self.approved()
        first = FactoryProgress.objects.get(work=work)
        first.requested_by = self.confirmer_without_the_work()
        first.save(update_fields=['requested_by'])
        self.moved()
        pressed = self.post('ledger/start')
        self.assertEqual(pressed.status_code, 200, pressed.content[:600])
        self.assertEqual(FactoryProgress.objects.get(work=work).requested_by, self.lead)
        self.assert_read_again(work)
        # someone with nothing to press reads who it waits for, not the engine's words
        self.assertEqual(self.card(self.member)['text'], 'Chidi has read the books. Waiting for the Finance Lead to check them.')

    def confirmer_without_the_work(self):
        from django.contrib.auth import get_user_model
        return get_user_model().objects.create_user('month-first-asker', is_active=False)

    def test_work_already_left_this_way_carries_on(self):
        work = self.approved()
        self.reopen_without_queuing(work)
        self.assert_read_again(work)

    def test_a_first_asker_who_has_left_is_still_refused(self):
        work = self.approved()
        FactoryProgress.objects.filter(work=work).update(requested_by=self.confirmer_without_the_work())
        self.reopen_without_queuing(work)
        self.assertEqual(run(work), 'held')
        self.assertEqual(work.status, 'ready')
        # nothing will run by itself, so the page says so and how to start it
        self.assertIn('Continue background work', self.detail(work, self.lead)['finding'])
        line = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
        self.assertIn('Continue background work', line['next_step']['text'])
        self.assertEqual(self.card()['state'], 'attention')

    def open_month_held(self):
        """A month read but not approved, whose request is held because the person who first asked has left."""
        self.review_rules(self.lead)
        self.ledger_rules()
        self.read()
        work = FactoryWork.objects.get(pk=self.post('ledger/start').json()['work_id'])
        self.assertEqual(run(work), 'waiting', work.finding)
        FactoryProgress.objects.filter(work=work).update(requested_by=self.confirmer_without_the_work(), status='queued',
                                                          available_at=timezone.now(), observation='')
        self.assertEqual(run(work), 'held')
        return work

    def test_checking_new_figures_on_an_open_month_takes_over_a_held_request(self):
        work = self.open_month_held()
        self.moved()
        pressed = self.post('ledger/start')
        self.assertEqual(pressed.status_code, 200, pressed.content[:600])
        self.assertEqual(FactoryProgress.objects.get(work=work).requested_by, self.lead)
        self.assert_read_again(work)

    def reading_fails(self):
        work = self.approved()
        self.moved()
        self.assertEqual(self.post('ledger/start').status_code, 200)
        with mock.patch.object(factory_ledger, 'act', side_effect=ValidationError('The books file could not be opened')):
            self.assertEqual(run(work), 'held')
        self.assertEqual(work.status, 'blocked', work.finding)
        return work

    def test_a_reading_stopped_by_a_fault_says_why_and_names_only_an_offered_action(self):
        work = self.reading_fails()
        finding = self.detail(work, self.lead)['finding']
        self.assertNotIn('Continue background work', finding)
        self.assertIn('The books file could not be opened.', finding)
        control = self.client.get(f'/api/v1/work/{work.pk}').json()['available_control']
        self.assertEqual('choose Resume' in finding, 'resume' in control, (finding, control))
        self.assertEqual('has to resume it' in finding, 'resume' not in control, (finding, control))
        line = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
        self.assertEqual(line['next_step']['text'], finding)

    def test_a_stop_that_resume_only_repeats_does_not_advise_it_and_the_card_agrees(self):
        work = self.reading_fails()
        for kept, said in (('BUDGET_EXHAUSTED: aggregate work allowance includes retries', factory_ledger.ALLOWANCE_USED),
                           ('Current configured supplied evidence required', factory_ledger.OLD_SOURCE)):
            FactoryWork.objects.filter(pk=work.pk).update(finding=str(ValidationError(kept)))
            self.assertEqual(self.detail(work, self.lead)['finding'], said)
            card = self.card()
            self.assertEqual((card['state'], card['text']), ('attention', said))

    def test_several_stored_reasons_read_as_sentences(self):
        self.assertEqual(factory_ledger.stored_reasons(str(ValidationError(['One thing.', "The books' file is missing"]))),
                         ['One thing.', "The books' file is missing"])
        self.assertEqual(factory_ledger.stored_reasons('Plain words'), ['Plain words'])

    def paused_and_stopped(self):
        work = self.approved()
        self.moved()
        self.assertEqual(self.post('ledger/start').status_code, 200)
        work.refresh_from_db()
        factory_progress.set_progress(self.lead, work.pk, work.revision, False)
        factory.manage(self.f['actor'], work.pk, work.revision, 'cancel')
        run(work)
        self.assertEqual(work.status, 'cancelled', work.finding)
        return work

    def test_start_again_after_a_pause_and_a_stop_runs_by_itself(self):
        work = self.paused_and_stopped()
        self.case.refresh_from_db()
        restarted = self.command(work, {'action': 'restart', 'reason': 'Carry on with this month.'}, self.f['actor'])
        self.assertEqual(restarted.status_code, 201, restarted.content[:600])
        self.assert_read_again(work)

    def test_ready_work_left_with_a_paused_record_and_a_finished_request_is_not_called_reading(self):
        work = self.approved()
        self.reopen_without_queuing(work)
        job = FactoryProgress.objects.get(work=work)
        factory_progress.event(self.lead, work.case, 'factory.background_paused', work=work.pk, request=job.pk)
        self.assertIn('Continue background work', self.detail(work, self.lead)['finding'])

    def test_a_paused_request_and_a_work_nobody_asked_for_stay_still(self):
        work = self.approved()
        self.reopen_without_queuing(work)
        job = FactoryProgress.objects.get(work=work)
        job.status = 'paused'
        job.save(update_fields=['status'])
        self.assertIsNone(factory_progress.run_once(work_id=work.pk))
        # a stop leaves a finished request behind even where nobody ever asked for background work
        from apps.core.models import Audit
        job.status = 'finished'
        job.save(update_fields=['status'])
        factory_progress.event(self.lead, work.case, 'factory.background_paused', work=work.pk, request=job.pk)
        self.assertIsNone(factory_progress.run_once(work_id=work.pk))
        self.assertTrue(Audit.objects.filter(action='factory.background_paused', data__work=work.pk).exists())
        factory_progress.take_over(self.lead, work.pk)
        self.assertEqual(FactoryProgress.objects.get(work=work).status, 'finished')

    def test_a_stop_asked_for_keeps_it_still(self):
        work = self.approved()
        self.reopen_without_queuing(work)
        FactoryWork.objects.filter(pk=work.pk).update(cancel_requested=True)
        self.assertIsNone(factory_progress.run_once(work_id=work.pk))
        self.assertEqual(FactoryProgress.objects.get(work=work).status, 'finished')

    def test_an_older_setting_reads_as_chidi_about_to_start_and_no_command_takes_it(self):
        work = self.approved()
        pinned = work.policy_id
        self.tenant = self.case.tenant
        self.as_the_organisations(self.f['actor'], self.case, age.LEDGER)
        self.raise_('--apply')
        self.moved()
        with age.the_fixture_is_the_organisation():
            self.assertEqual(self.post('ledger/start').status_code, 200)
            work.refresh_from_db()
            self.assertEqual((work.status, work.policy_id), ('ready', pinned))
            page = self.detail(work, self.lead)
            self.assertEqual((page['stage'], page['finding'], page['lineage_id']), ('capture', '', None))
            self.assertEqual(page['month_reading']['month'], 'October 2026')
            self.assertEqual((page['books_changes']['count'], page['check_again']), (2, None))
            item = self.client.get(f'/api/v1/work/{work.pk}')
            tracking = self.client.get(f'/api/v1/work/{work.pk}/tracking')
            line = tracking.json()['line']
            self.assertEqual((line['next_step']['text'], line['next_step']['for_you']),
                             ('Chidi is reading the October 2026 books again. Nothing is needed from you now.', False))
            for text in (item.content.decode(), tracking.content.decode()):
                for words in ('policy_changed', 'revalidation', 'Execution rules need review', 'has to be checked before'):
                    self.assertNotIn(words, text)
            self.assertNotIn('adopt_profile', item.json()['available_control'])
            self.assertEqual([s['agent'] for s in line['stations'] if s['key'] == 'observe'], [True])
            self.assertIn('Chidi is reading the October 2026 books again', self.card()['text'])
            # outside a page read the older setting is still refused
            stored = FactoryWork.objects.select_related('case', 'actor', 'policy').get(pk=work.pk)
            for recovery in (False, True):
                with self.assertRaisesMessage(ValidationError, 'policy_changed'):
                    factory.profile(stored, recovery=recovery)
            self.assert_read_again(work)
        self.assertEqual(work.policy_id, resolve(age.LEDGER, self.case).configuration.pk)


class ReopenedScheduleTests(schedules.FactorySchedulesTests):
    without_tests(locals(), schedules.FactorySchedulesTests)

    def test_a_corrected_finished_schedule_is_prepared_again(self):
        f = self.f
        self.start()
        factory_progress.set_progress(f['actor'], self.work.pk, self.work.revision, True)
        self.assertEqual(run(self.work), 'waiting', self.work.finding)
        first = factory_schedules.schedule(self.work)
        schedules.review(f, first)
        factory_progress.wake_waiting(self.work.pk)
        self.assertEqual(run(self.work), 'finished', self.work.finding)
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        replacement = schedules.evidence(f, 'income_detail', schedules.json.dumps(dict(self.payload, rows=[schedules.row(f, 'c', '-1000')])))
        factory_schedules.correct(f['actor'], self.work.pk, self.work.revision, rev(f['case']), 'income', f['parent'].pk, replacement.pk,
                                  None, 'The replacement file holds the corrected breakdown.')
        self.assertEqual(run(self.work), 'waiting', self.work.finding)
        self.assertNotEqual(factory_schedules.schedule(self.work).pk, first.pk)


class ReopenedForecastTests(approval.ForecastApprovalTests):
    without_tests(locals(), approval.ForecastApprovalTests)

    def test_a_sent_forecast_redrafted_from_corrected_books_is_worked_out_again(self):
        self.sender = self.admin
        self.configure_profile(approval.evidence(self.admin, self.case, 'policy_decision', 'Synthetic named sender decision'))
        approval.publication(self.admin, self.case)
        self.name_releaser()
        self.name_reviewer()
        work, first = self.drafted()
        self.approve(work, first, calculated_by=self.sender)
        self.assertEqual(self.station(work, 'release', {}, user=self.admin).status_code, 200)
        self.assertEqual(run(work), 'finished', work.finding)
        self.assertEqual(work.status, 'verified', work.finding)
        self.read(approval.books(savings='510.00'))
        self.assertEqual(self.started().pk, work.pk)
        run(work)
        latest = ForecastRun.objects.filter(case=self.case).order_by('-pk').first()
        self.assertNotEqual(latest.scenario_id, first.scenario_id, work.finding)


class ReopenedArchiveTests(archive.FactoryArchiveTests):
    """A PM line: the archive, reassessed after its storage rule changed."""
    without_tests(locals(), archive.FactoryArchiveTests)

    def test_a_reassessed_finished_archive_is_indexed_again(self):
        f = archive.setup()
        archive.ready(f)
        factory_progress.set_progress(f.actor, f.work.pk, f.work.revision, True)
        self.assertEqual(run(f.work), 'finished', f.work.finding)
        first = factory_archive.assessed(f.work)
        f.storage()
        factory_archive.reassess(f.actor, f.work.pk, f.work.revision, 'Review the new current storage rule version')
        self.assertEqual(run(f.work), 'finished', f.work.finding)
        self.assertEqual(f.work.status, 'verified', f.work.finding)
        self.assertNotEqual(factory_archive.assessed(f.work).pk, first.pk)

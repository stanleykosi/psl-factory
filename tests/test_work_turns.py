"""Whose turn a piece of PM-line work is (alerts step 2): the table of who is told, and the saved turns.

The walk and the rules use a real work with the page's answer stood in; one test takes a weekly report from real records, with the
real page answering."""
import hashlib
import inspect
import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.core import alerts, turn_pages, turn_words as words, work_turns
from apps.core.alert_models import AlertRead, WorkTurn, WorkTurnCheck
from apps.core.models import Audit, Evidence
from apps.core.presentation import workspace_name
from apps.core.read_observation import observation_scope
from apps.identity.models import Grant
from apps.identity.team_models import StaffMembership
from apps.pmo import commercial_stations
from apps.policy.models import RegisteredReference
from apps.workflows import factory_reporting as reporting, factory_reporting_sent as sent
from apps.workflows import line_stations as ls
from apps.workflows.models import FactoryProgress, FactoryWork

from . import test_factory_reporting as reporting_tests
from .helpers import activate, rev

PM_LINES = {definition for definition in ls.LINES if not definition.startswith('finance-') and definition != 'pmo-finance/v1'}
# A row on which every station's own condition holds.
EVERY_STEP = {'client_step': 'Record that the SOW was sent to the client.', 'reporting': {'review_verdicts': ['approve'], 'record_mode': True},
              'minutes': {'native': {'review_request_needed': True}, 'record_mode': True}, 'go_live': {'sending_set_up': False},
              'emergency': {'review_verdicts': ['approve']}}


def name_people(case, evidence, *rows):
    """Put a "Who does what" (D05) version in force with these (role, user) rows."""
    refs = []
    for number, (role, user) in enumerate(rows):
        content = {'role': role, 'user_id': user.pk}
        ref = f'turns:{user.pk}:{number}:{RegisteredReference.objects.count()}'
        RegisteredReference.objects.create(
            case=case, ref=ref, schema_ref='schema:psl/role-assignment/v1', content=content, evidence=evidence,
            sha256=hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
        refs.append(ref)
    human = get_user_model().objects.filter(username='human').first() or evidence.created_by
    activate(human, case, 'D05.role_principal_assignments', refs, evidence)


class TheTable(SimpleTestCase):
    def test_every_station_of_every_pm_line_has_an_entry(self):
        self.assertEqual(len(PM_LINES), 17)
        self.assertEqual(set(words.STEPS), PM_LINES)
        for definition in PM_LINES:
            stations = ls.LINES[definition][0]
            inside = words.SUBSTATIONS.get(definition, {})
            self.assertEqual([key for key in words.STEPS[definition] if key not in inside], [s.key for s in stations], definition)
            self.assertTrue(set(inside) <= set(words.STEPS[definition]), definition)
            self.assertTrue(set(inside.values()) <= {s.key for s in stations}, definition)

    def test_no_review_is_hidden(self):
        """Each station names who is told and what they read, or says why nobody is."""
        for definition in PM_LINES:
            for station in ls.LINES[definition][0]:
                entry, where = words.STEPS[definition][station.key], (definition, station.key)
                if isinstance(entry, words.Nobody):
                    # a person's station is silent only while the client has it; an agent's or the factory's while it works
                    allowed = (words.CLIENT,) if station.kind == ls.PERSON else (words.TOLA, words.FACTORY)
                    self.assertIn(entry, allowed, where)
                    continue
                self.assertTrue(entry.sentence and len(entry.sentence) <= 200, where)
                self.assertTrue(entry.to and all(entry.to), where)
                self.assertTrue(all(who in words.WHO for tier in entry.to for who in tier), where)
                if station.kind != ls.PERSON:
                    self.assertIsNotNone(entry.when, where)   # the general "needs me" never speaks for Tola or the factory
                if 'Review' in station.label and station.kind == ls.PERSON and definition != 'pmo-emergency/v1':
                    self.assertTrue(entry.review or 'change notice' in station.act, where)

    def test_every_station_that_alerts_can_be_finished_by_the_lines_own_reading(self):
        for definition in PM_LINES:
            stations, derive = ls.LINES[definition]
            last = 'verify' if any(s.key == 'verify' for s in stations) else stations[-1].key
            source = inspect.getsource(derive)
            if definition == 'commercial/v1':
                source += ''.join(f"'{key}'" for key, _ in commercial_stations.STATIONS)
            for station in stations:
                if isinstance(words.STEPS[definition][station.key], words.Step):
                    self.assertTrue(station.key == last or f"'{station.key}'" in source, (definition, station.key))

    def test_no_sentence_holds_an_amount(self):
        said = [words.NO_PM, words.NO_REVIEWER] + [
            text for line in words.STEPS.values() for entry in line.values() if isinstance(entry, words.Step)
            for text in (entry.sentence, entry.record) if text]
        for text in said:
            self.assertFalse(any(mark in text for mark in ('₦', '$', '{', '%')) or any(c.isdigit() for c in text), text)


class Rules(TestCase):
    """The page's answer and the named people are stood in; the saved turns are real."""
    setUp_base = reporting_tests.FactoryReportingTests.setUp
    configure = reporting_tests.FactoryReportingTests.configure
    start_work = reporting_tests.FactoryReportingTests.start_work

    def setUp(self):
        self.setUp_base()
        self.start_work()
        users = get_user_model().objects
        self.pm, self.lead, self.cover, self.admin = (users.create_user(f'turns-{n}') for n in ('pm', 'lead', 'cover', 'admin'))
        self.line, self.status = 'pmo-weekly-report/v1', 'waiting'
        self.pages, self.people, self.records, self.reviews = {}, {words.PM: [self.pm], words.PMO_LEAD: [self.lead]}, set(), ()
        self.patchers, self.source = {}, None
        real = work_turns._load

        def load(pk):
            work = real(pk)
            work.definition, work.status = self.line, self.status
            work.source_head = self.source or work.source_head
            return work

        for name, stand_in in (('_load', load), ('page_for', lambda user, pk: self.pages.get(user.pk)),
                               ('holders', lambda work, who: self.people.get(who, [])),
                               ('records_for', lambda user, work: user.pk in self.records),
                               ('_review_roles', lambda work: self.reviews)):
            patcher = patch.object(work_turns, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)
            self.patchers[name] = patcher

    def at(self, station, *yours, others=()):
        """The page shows `station`; it is `yours` for these people, and `others` can only open it."""
        self.pages = {user.pk: work_turns.Page(station, user in yours, EVERY_STEP) for user in (*yours, *others)}

    def run_it(self, **kw):
        return work_turns.update_turns(self.work.pk, **kw)

    def did(self, user, action='test.step'):
        Audit.objects.create(case=self.case, actor=user, action=action)

    def open(self):
        return {(t.actor_id, t.station, t.kind) for t in WorkTurn.objects.filter(cleared_at=None)}

    def test_every_alerting_station_raises_once_and_clears_when_the_page_moves_on(self):
        self.people = {who: [self.pm] for who in words.WHO}
        for definition, line in words.STEPS.items():
            for key, entry in line.items():
                if not isinstance(entry, words.Step):
                    continue
                self.line = definition
                self.at(key, self.pm)
                self.assertEqual(self.run_it().raised, 1, (definition, key))
                self.assertEqual(self.run_it(), work_turns.Result(kept=1), (definition, key))
                turn = WorkTurn.objects.get(cleared_at=None)
                self.assertEqual((turn.station, turn.sentence), (key, entry.sentence), definition)
                self.at('another-station', others=[self.pm])
                self.assertEqual(self.run_it().cleared, 1, (definition, key))

    def test_a_turn_is_kept_as_history_and_a_new_one_gets_the_next_round(self):
        self.at('publish', self.pm)
        self.run_it()
        self.at('publish', others=[self.pm])
        self.run_it()
        self.at('publish', self.pm)
        self.run_it()
        rows = list(WorkTurn.objects.order_by('round').values_list('round', 'quiet', 'cleared_at'))
        self.assertEqual([(r[0], r[1], r[2] is None) for r in rows], [(1, False, False), (2, False, True)])
        self.assertTrue(WorkTurnCheck.objects.filter(work=self.work).exists())

    def test_only_the_pages_yes_counts_and_nothing_while_tola_works_or_the_client_has_it(self):
        self.at('publish', others=[self.pm])
        self.assertEqual(self.run_it(), work_turns.Result())
        self.at('update', self.pm)   # the general "needs me" while Tola writes
        self.assertEqual(self.run_it(), work_turns.Result())
        self.line = 'commercial/v1'
        self.pages = {self.pm.pk: work_turns.Page('signs', True, {'client_step': words.CLIENT_ANSWER})}
        self.assertEqual(self.run_it(), work_turns.Result())
        self.line = 'delivery-go-live/v1'
        self.at('signatures', self.pm)
        self.assertEqual(self.run_it(), work_turns.Result())
        self.assertFalse(WorkTurn.objects.exists())

    def test_the_first_run_and_a_person_who_did_the_step_before_are_quiet(self):
        self.line = 'delivery-closure/v1'
        self.people[words.FINANCE_LEAD] = [self.lead]
        self.at('finance', self.lead)
        self.run_it(first_run=True)
        self.assertTrue(WorkTurn.objects.get().quiet)
        self.did(self.lead)
        self.at('decision', self.lead)
        self.run_it()
        self.assertTrue(WorkTurn.objects.get(cleared_at=None).quiet)   # straight from their own step
        self.line = 'pmo-escalation/v1'
        self.at('draft', self.pm)
        self.run_it()
        self.assertFalse(WorkTurn.objects.get(cleared_at=None).quiet)
        self.line = 'pmo-minutes/v1'
        self.at('actions', self.pm)
        self.run_it()
        self.at('draft', self.pm)   # Tola drafted in between
        self.run_it()
        self.assertFalse(WorkTurn.objects.get(cleared_at=None).quiet)

    def test_the_next_step_is_new_when_a_colleague_did_the_one_before(self):
        self.line, self.people[words.PMO_LEAD] = 'delivery-release/v1', [self.lead, self.cover]
        self.people[words.PM] = [self.pm]
        self.at('decision', self.lead, self.cover)
        self.run_it()
        self.did(self.cover)
        self.did(self.pm, 'factory.observed')   # the factory's own entry is not a person's step
        self.at('release', self.lead, self.cover)
        self.people[words.PM] = []
        self.run_it()
        quiet = dict(WorkTurn.objects.filter(cleared_at=None, kind='turn').values_list('actor_id', 'quiet'))
        self.assertEqual(quiet, {self.lead.pk: False, self.cover.pk: True})

    def test_a_step_the_person_already_opened_does_not_come_back_as_new(self):
        self.line = 'pmo-issues/v1'
        self.people[words.ISSUE_OWNER] = [self.pm]
        self.at('owner', self.pm)
        self.run_it()
        alerts.mark_opened(self.pm, self.work.pk)
        self.at('owner', others=[self.pm])   # the work is ready, then checked, on the same station
        self.run_it()
        self.at('owner', self.pm)
        self.run_it()
        self.assertTrue(WorkTurn.objects.get(cleared_at=None).quiet)
        self.at('close', self.lead)   # it moves on, then comes back: that is news
        self.people[words.QA] = [self.lead]
        self.run_it()
        self.at('owner', self.pm)
        self.run_it()
        self.assertFalse(WorkTurn.objects.get(cleared_at=None).quiet)

    def new_source(self, user):
        """The work gets a newer source under this person's name, as saving a step or a correction does."""
        body = f'Synthetic source {uuid4()}'
        number = Evidence.objects.filter(case=self.case, kind='turns_source').count() + 1
        self.source = Evidence.objects.create(
            case=self.case, kind='turns_source', version=number, body=body, source='synthetic:newer',
            sha256=hashlib.sha256(body.encode()).hexdigest(), created_by=user)

    def test_what_a_person_saves_themselves_does_not_come_back_as_new(self):
        self.line = 'commercial/v1'
        self.at('estimates', self.pm)
        self.run_it()
        alerts.mark_opened(self.pm, self.work.pk)
        self.new_source(self.pm)
        self.did(self.pm, 'costing.estimates_saved')
        self.did(self.lead, 'factory.observed')
        self.assertEqual(tuple(self.run_it()), (0, 1, 0))   # still the same turn
        self.at('estimates', others=[self.pm])   # a pass fell while the work was being checked
        self.run_it()
        self.at('estimates', self.pm)
        self.run_it()
        turn = WorkTurn.objects.get(cleared_at=None)
        self.assertEqual((turn.round, turn.quiet), (2, True))

    def test_what_others_do_after_a_save_does_not_make_it_new(self):
        self.line = 'commercial/v1'
        self.at('estimates', self.pm)
        self.run_it()
        alerts.mark_opened(self.pm, self.work.pk)
        self.new_source(self.pm)
        self.did(self.lead, 'costing.calculated')   # the worker costs it in the name of whoever started the work
        self.did(self.lead, 'evidence.added')
        self.assertEqual(tuple(self.run_it()), (0, 1, 0))

    def test_a_newer_source_with_somebody_else_behind_it_is_new(self):
        self.line = 'commercial/v1'
        for round_, made_by, also in ((2, self.actor, None), (3, self.pm, self.lead)):
            self.at('estimates', self.pm)
            self.run_it()
            alerts.mark_opened(self.pm, self.work.pk)
            if also:   # saved under the PM's own name after a colleague sent it back
                self.did(also, 'costing.returned')
            self.new_source(made_by)
            self.run_it()
            turn = WorkTurn.objects.get(cleared_at=None)
            self.assertEqual((turn.round, turn.quiet), (round_, False))

    def test_a_newer_version_at_a_review_is_new_whoever_made_it(self):
        self.at('review', self.lead)
        self.run_it()
        alerts.mark_opened(self.lead, self.work.pk)
        self.new_source(self.lead)
        self.run_it()
        turn = WorkTurn.objects.get(cleared_at=None)
        self.assertEqual((turn.round, turn.quiet), (2, False))

    def test_nobody_can_review_is_new_to_a_lead_who_had_opened_the_review(self):
        self.at('review', self.lead)
        self.run_it()
        alerts.mark_opened(self.lead, self.work.pk)
        self.reviews = ('PMO Lead',)
        self.at('review', others=[self.lead])
        with patch.object(work_turns, '_may_review', lambda *_: False):
            self.run_it()
        turn = WorkTurn.objects.get(cleared_at=None, actor=self.lead)
        self.assertEqual((turn.kind, turn.quiet), ('no_reviewer', False))
        self.at('review', self.lead)   # they may again: the review they had already opened
        self.run_it()
        turn = WorkTurn.objects.get(cleared_at=None, actor=self.lead)
        self.assertEqual((turn.kind, turn.quiet), ('turn', True))

    def test_a_step_never_opened_is_still_new_when_it_comes_back(self):
        self.at('publish', self.pm)
        self.run_it()
        self.at('publish', others=[self.pm])
        self.run_it()
        self.at('publish', self.pm)
        self.run_it()
        self.assertFalse(WorkTurn.objects.get(cleared_at=None).quiet)

    def test_nobody_can_review_is_not_said_while_someone_may(self):
        self.reviews = ('PMO Lead',)
        self.at('review', others=[self.lead])   # the page is not yet offering it
        with patch.object(work_turns, '_may_review', return_value=True):
            self.assertEqual(self.run_it(), work_turns.Result())

    def test_what_is_already_recorded_for_a_role_raises_nothing(self):
        self.patchers['records_for'].stop()
        self.addCleanup(self.patchers['records_for'].start)   # the class cleanup stops it again
        step = {'can_record': True, 'status': 'Approved'}
        work = type('Work', (), {'definition': 'pmo-change/v1'})
        with patch('apps.core.factory_api.staff_records.steps_for', return_value=([step], [])):
            self.assertFalse(work_turns.records_for(self.pm, work))
            step['status'] = 'Waiting'
            self.assertTrue(work_turns.records_for(self.pm, work))

    def test_a_contract_handover_says_what_the_pm_has_to_do(self):
        for state, said in (('undecided', 'Choose the handover route in the signed contract.'),
                            ('awaiting_receipt', 'Confirm when Support receives a handover.'), (None, None)):
            work = type('Work', (), {'definition': 'delivery-handover/v1'})
            row = {'handover': {'contract_state': state}}
            self.assertEqual(turn_pages.answer(self.pm, work, row, 'ack', True).sentence, said)
        self.line = 'delivery-handover/v1'
        self.pages = {self.pm.pk: work_turns.Page('ack', True, {}, turn_pages.HANDOVER['undecided'])}
        self.run_it()
        self.assertEqual(WorkTurn.objects.get().sentence, turn_pages.HANDOVER['undecided'])

    def test_time_or_a_stop_is_checked_between_people(self):
        self.at('publish', self.pm)
        with self.assertRaises(work_turns.Halted):
            self.run_it(halt=lambda: True)
        self.assertFalse(WorkTurnCheck.objects.exists())
        with patch.object(work_turns, 'due', return_value=[(self.work.pk, False)]), \
             patch.object(work_turns, 'update_turns', side_effect=work_turns.Halted), self.assertLogs(work_turns.log):
            self.assertEqual(work_turns.run_pass(30).left, 1)
        self.assertTrue(WorkTurnCheck.objects.exists())   # alone it used a whole pass: it goes to the back

    def test_an_older_reading_does_not_undo_a_newer_one(self):
        self.at('publish', self.pm)
        self.run_it()
        WorkTurnCheck.objects.update(checked_at=timezone.now() + timedelta(minutes=1))   # another worker read later
        self.at('publish', others=[self.pm])
        self.assertEqual(self.run_it(), work_turns.Result())
        self.assertEqual(self.open(), {(self.pm.pk, 'publish', 'turn')})

    def test_a_changed_pm_moves_the_turn(self):
        self.at('publish', self.pm)
        self.run_it()
        self.people[words.PM] = [self.cover]
        self.at('publish', self.cover)
        self.assertEqual(self.run_it(), work_turns.Result(raised=1, cleared=1))
        self.assertEqual(self.open(), {(self.cover.pk, 'publish', 'turn')})

    def test_a_project_with_no_pm_tells_the_lead(self):
        del self.people[words.PM]
        self.at('publish', others=[self.lead])
        self.run_it()
        self.assertEqual(self.open(), {(self.lead.pk, 'publish', 'no_pm')})
        self.assertEqual(WorkTurn.objects.get().sentence, words.NO_PM)

    def test_the_next_tier_is_not_asked_while_the_first_cannot_be_read(self):
        self.line = 'pmo-escalation/v1'
        self.at('decide', self.lead, others=[self.pm])
        self.pages[self.pm.pk] = work_turns.UNKNOWN
        self.assertEqual(self.run_it(), work_turns.Result())
        self.at('decide', self.lead, others=[self.pm])
        self.run_it()
        self.assertEqual(self.open(), {(self.lead.pk, 'decide', 'turn')})

    def test_the_cover_is_told_too(self):
        self.people[words.PMO_LEAD] = [self.lead, self.cover]
        self.at('review', self.lead, self.cover)
        self.run_it()
        self.assertEqual({actor for actor, *_ in self.open()}, {self.lead.pk, self.cover.pk})

    def test_a_review_nobody_can_do_tells_the_lead_and_the_admin(self):
        self.reviews = ('PMO Lead',)
        self.at('review', others=[self.lead])   # only the reviewer wrote it
        with patch.object(work_turns, '_org_members') as members:
            members.return_value.union.return_value = [self.admin.pk]
            self.run_it()
        self.assertEqual(self.open(), {(self.lead.pk, 'review', 'no_reviewer'), (self.admin.pk, 'review', 'no_reviewer')})
        self.at('review', self.cover, others=[self.lead])
        self.people[words.PMO_LEAD] = [self.lead, self.cover]
        self.run_it()
        self.assertEqual(self.open(), {(self.cover.pk, 'review', 'turn')})

    def test_a_role_with_no_login_tells_the_person_who_records_for_it(self):
        self.line, self.records = 'pmo-change/v1', {self.pm.pk}
        self.at('decide', others=[self.pm])
        self.run_it()
        self.assertEqual(WorkTurn.objects.get().sentence, 'Record a team’s decision on a change.')
        self.records = set()
        self.run_it()
        self.assertFalse(self.open())

    def test_unknown_keeps_what_there_is_and_lost_access_or_stopped_work_clears_it(self):
        self.at('publish', self.pm)
        self.run_it()
        self.pages = {self.pm.pk: work_turns.UNKNOWN}
        self.assertEqual(self.run_it(), work_turns.Result(kept=1))
        self.pages = {}   # cannot open the work any more
        self.assertEqual(self.run_it(), work_turns.Result(cleared=1))
        self.at('publish', self.pm)
        self.run_it()
        self.status = 'cancelled'
        self.assertEqual(self.run_it(), work_turns.Result(cleared=1))

    def test_a_work_being_processed_is_left_alone_and_a_page_read_cannot_run_it(self):
        self.at('publish', self.pm)
        type(self.work).objects.filter(pk=self.work.pk).update(lease_until=timezone.now() + timedelta(minutes=5))
        self.assertEqual(self.run_it(), work_turns.Result())
        self.assertFalse(WorkTurnCheck.objects.exists())
        with observation_scope(), self.assertRaises(ValidationError):
            self.run_it()


class FromRealRecords(TestCase):
    """A weekly report through the real services, with the work page itself answering."""
    setUp_base = reporting_tests.FactoryReportingTests.setUp
    configure = reporting_tests.FactoryReportingTests.configure
    start_work = reporting_tests.FactoryReportingTests.start_work
    advance = reporting_tests.FactoryReportingTests.advance
    review = reporting_tests.FactoryReportingTests.review
    verified_weekly_token = reporting_tests.FactoryReportingTests.verified_weekly_token
    attach_weekly_plan = reporting_tests.FactoryReportingTests.attach_weekly_plan

    def setUp(self):
        self.setUp_base()
        name_people(self.case, self.owner, ('PM', self.actor), ('PMO Lead', self.actor))

    def turns(self):
        return [(t.actor_id, t.station, t.quiet, t.cleared_at is None) for t in WorkTurn.objects.order_by('pk')]

    def test_review_then_record_the_send_then_nothing(self):
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            self.start_work()
            work_turns.update_turns(self.work.pk)
            self.assertEqual(self.turns(), [])   # Tola has not finished
            self.advance()
            work_turns.update_turns(self.work.pk)
            work_turns.update_turns(self.work.pk)
            self.assertEqual(self.turns(), [(self.actor.pk, 'review', False, True)])
            self.review()
            self.advance()
            work_turns.update_turns(self.work.pk)
            self.assertEqual(self.turns()[1:], [(self.actor.pk, 'publish', True, True)])
            sent.record_sent(self.actor, self.work.pk, self.work.revision, rev(self.case), 'Client sponsor', 'email', '',
                             timezone.localdate(), str(uuid4()))
            self.advance()
            work_turns.update_turns(self.work.pk)
        self.assertEqual([row[3] for row in self.turns()], [False, False])

    def test_a_person_who_loses_access_is_no_longer_told(self):
        self.start_work()
        self.advance()
        work_turns.update_turns(self.work.pk)
        self.assertIsNotNone(reporting.document(self.work))
        self.assertEqual(len(self.turns()), 1)
        Grant.objects.filter(user=self.actor, case=self.case).update(active=False)
        work_turns.update_turns(self.work.pk)
        self.assertFalse(WorkTurn.objects.filter(cleared_at=None).exists())

    def test_the_people_named_come_from_who_does_what_and_cover(self):
        cover = get_user_model().objects.create_user('turns-cover')
        now = timezone.now()
        name_people(self.case, self.owner, ('PM', cover))
        work = work_turns._load(self.start_work().pk)
        self.assertEqual(work_turns.holders(work, words.PM), [cover])
        content = {'role': 'PM', 'principal_id': cover.pk, 'delegate_id': self.actor.pk,
                   'valid_from': (now - timedelta(days=1)).isoformat(), 'valid_until': (now + timedelta(days=1)).isoformat()}
        RegisteredReference.objects.create(
            case=self.case, ref='turns:cover', schema_ref='schema:psl/decision-delegation/v1', content=content, evidence=self.owner,
            sha256=hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
        activate(get_user_model().objects.get(username='human'), self.case, 'D05.delegation_rules', ['turns:cover'], self.owner)
        self.assertEqual(work_turns.holders(work, words.PM), [self.actor, cover])


class ThePass(FromRealRecords):
    """The background job: which works it checks, and what stops one from stopping the rest."""

    def run_job(self, **options):
        call_command('work_turns', stdout=StringIO(), **options)

    def later(self):
        """As if the last check was made well after everything that changed before it."""
        WorkTurnCheck.objects.update(checked_at=timezone.now() + work_turns.MARGIN * 2)

    def test_a_change_saved_just_after_the_work_was_read_is_not_missed(self):
        self.start_work()
        self.advance()
        self.run_job()
        self.later()
        checked = WorkTurnCheck.objects.get().checked_at
        # The save was still open when the pass read: its time is before the check.
        Audit.objects.create(case=self.case, actor=self.actor, action='test.changed')
        WorkTurnCheck.objects.update(checked_at=Audit.objects.latest('pk').created_at + timedelta(seconds=30))
        self.assertLess(WorkTurnCheck.objects.get().checked_at, checked)
        self.assertEqual(len(work_turns.due(timezone.now())), 1)

    def test_work_already_waiting_stays_quiet_until_it_has_been_read(self):
        self.start_work()
        self.advance()
        FactoryWork.objects.filter(pk=self.work.pk).update(updated_at=timezone.now() - timedelta(days=1))
        with patch.object(work_turns, '_turns_now', side_effect=RuntimeError), self.assertLogs(work_turns.log):
            self.assertEqual(work_turns.run_pass(30).failed, 1)
        self.assertEqual(work_turns.due(timezone.now()), [])
        later = timezone.now() + work_turns.RETRY
        self.assertEqual(work_turns.due(later), [(self.work.pk, True)])
        with patch.object(work_turns, 'page_for', return_value=work_turns.UNKNOWN):
            work_turns.update_turns(self.work.pk, first_run=True)
        WorkTurnCheck.objects.update(checked_at=timezone.now() - work_turns.FULL_EVERY)
        self.assertEqual(work_turns.due(later), [(self.work.pk, True)])
        work_turns.update_turns(self.work.pk, first_run=True)
        self.assertEqual(self.turns(), [(self.actor.pk, 'review', True, True)])

    def test_a_turn_follows_the_work_without_waiting_for_the_full_check(self):
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            self.start_work()
            self.run_job()
            self.assertEqual(self.turns(), [])   # Tola is working
            self.advance()
            self.run_job()
            self.run_job()
            self.assertEqual(self.turns(), [(self.actor.pk, 'review', False, True)])
            self.review()
            self.advance()
            self.run_job()
            self.assertEqual([row[1:] for row in self.turns()], [('review', False, False), ('publish', True, True)])

    def test_nothing_is_due_until_it_changes_or_the_full_check_comes_round(self):
        self.start_work()
        self.advance()
        now = timezone.now()
        self.assertEqual(work_turns.due(now), [(self.work.pk, True)])   # the first pass: it was already waiting
        self.run_job()
        self.assertEqual(len(work_turns.due(timezone.now())), 1)   # changed only just before the check: looked at once more
        self.later()
        self.assertEqual(work_turns.due(timezone.now()), [])
        self.assertEqual(work_turns.due(timezone.now() + work_turns.FULL_EVERY + timedelta(minutes=3)), [(self.work.pk, False)])
        FactoryProgress.objects.update_or_create(work=self.work, defaults={
            'requested_by': self.actor, 'status': 'waiting', 'available_at': now, 'observation': ''})
        FactoryProgress.objects.filter(work=self.work).update(updated_at=WorkTurnCheck.objects.get().checked_at)
        self.assertEqual(len(work_turns.due(timezone.now())), 1)   # a decision woke the background request
        self.run_job()
        WorkTurnCheck.objects.update(checked_at=timezone.now())
        Audit.objects.create(case=self.case, actor=self.actor, action='test.changed')
        self.assertEqual(len(work_turns.due(timezone.now())), 1)

    def test_work_already_waiting_when_switched_on_is_saved_quietly(self):
        self.start_work()
        self.advance()
        self.assertFalse(WorkTurnCheck.objects.exists())
        FactoryWork.objects.filter(pk=self.work.pk).update(updated_at=timezone.now() - timedelta(days=1))
        self.assertEqual(work_turns.due(timezone.now()), [(self.work.pk, True)])
        self.run_job()
        self.assertEqual(self.turns(), [(self.actor.pk, 'review', True, True)])
        # Here the documents page already had an unread alert for this review, so the row that takes its place stays New.
        [row] = [row for row in alerts.items(self.actor) if row['target_kind'] in ('work_turn', 'eligible_document_review')]
        self.assertEqual((row['target_kind'], row['unread']), ('work_turn', True))

    def test_a_work_that_cannot_be_checked_does_not_stop_the_rest(self):
        first = self.start_work()
        with patch.object(work_turns, 'due', return_value=[(first.pk, False)] * 2), \
             patch.object(work_turns, 'update_turns', side_effect=[RuntimeError, work_turns.Result()]), \
             self.assertLogs(work_turns.log):
            done = work_turns.run_pass(30)
        self.assertEqual((done.checked, done.failed, done.left), (2, 1, 0))

    def test_a_pass_stops_when_time_is_up_or_it_is_told_to_and_never_fails(self):
        self.start_work()
        self.assertEqual(work_turns.run_pass(0).left, 1)
        self.assertEqual(work_turns.run_pass(30, lambda: True).left, 1)
        self.assertFalse(WorkTurnCheck.objects.exists())
        with patch.object(work_turns, 'due', side_effect=RuntimeError), self.assertLogs(
                'apps.core.management.commands.work_turns'):
            self.run_job()

    def test_stopped_work_clears_its_turn(self):
        self.start_work()
        self.advance()
        self.run_job()
        FactoryWork.objects.filter(pk=self.work.pk).update(cancel_requested=True)
        self.assertNotIn('work_turn', [row['target_kind'] for row in alerts.items(self.actor)])   # before any pass
        Audit.objects.create(case=self.case, actor=self.actor, action='test.changed')
        self.run_job()
        self.assertFalse(WorkTurn.objects.filter(cleared_at=None).exists())


# The pass tests reuse the setup above; its own two tests run once, in FromRealRecords.
ThePass.test_review_then_record_the_send_then_nothing = None
ThePass.test_a_person_who_loses_access_is_no_longer_told = None
ThePass.test_the_people_named_come_from_who_does_what_and_cover = None


class InTheAlertsList(TestCase):
    setUp_base = reporting_tests.FactoryReportingTests.setUp
    configure = reporting_tests.FactoryReportingTests.configure
    start_work = reporting_tests.FactoryReportingTests.start_work
    advance = reporting_tests.FactoryReportingTests.advance

    def setUp(self):
        self.setUp_base()
        name_people(self.case, self.owner, ('PM', self.actor), ('PMO Lead', self.actor))
        self.start_work()
        self.advance()
        work_turns.update_turns(self.work.pk)
        self.turn = WorkTurn.objects.get()
        self.client.force_login(self.actor)

    def about_the_work(self):
        return [row for row in self.client.get('/api/v1/notifications').json()['items']
                if row['target_kind'] in ('work_turn', 'eligible_document_review')]

    def test_one_new_alert_opens_the_work_and_hides_the_older_one(self):
        self.turn.delete()
        self.assertEqual([row['target_kind'] for row in self.about_the_work()], ['eligible_document_review'])
        work_turns.update_turns(self.work.pk)
        [row] = self.about_the_work()
        self.assertEqual((row['title'], row['django_url'], row['api_url'], row['read'], row['subject']),
                         ('A weekly report is ready for your review.', f'/work/{self.work.pk}',
                          f'/api/v1/work/{self.work.pk}', False, workspace_name(self.case)))

    def test_an_unread_alert_stays_new_when_a_quiet_turn_takes_its_place(self):
        WorkTurn.objects.filter(pk=self.turn.pk).update(quiet=True)   # as saved on the first pass after switch-on
        [row] = self.about_the_work()
        self.assertEqual((row['title'], row['read']), (self.turn.sentence, False))
        self.client.get(f'/api/v1/work/{self.work.pk}')
        self.assertTrue(self.about_the_work()[0]['read'])

    def test_a_review_already_opened_does_not_come_back_as_new(self):
        self.client.get(f'/api/v1/work/{self.work.pk}')   # reads the turn, not the older alert it hides
        WorkTurn.objects.filter(pk=self.turn.pk).update(cleared_at=timezone.now())
        WorkTurn.objects.create(actor=self.actor, work=self.work, station='review', round=2, kind='turn', quiet=True,
                                sentence=self.turn.sentence, arrived_at=timezone.now())
        [row] = self.about_the_work()
        self.assertEqual((row['title'], row['read']), (self.turn.sentence, True))

    def test_reading_that_nobody_can_review_is_not_opening_the_work(self):
        """That alert opens Setup. When they may review again, the review they never opened is still New."""
        WorkTurn.objects.filter(pk=self.turn.pk).update(quiet=True, cleared_at=timezone.now())
        setup = WorkTurn.objects.create(actor=self.actor, work=self.work, station='review', round=2, kind='no_reviewer',
                                        quiet=False, sentence=words.NO_REVIEWER, arrived_at=timezone.now(), cleared_at=timezone.now())
        AlertRead.objects.create(actor=self.actor, key=work_turns.turn_key(setup.pk))
        WorkTurn.objects.create(actor=self.actor, work=self.work, station='review', round=3, kind='turn', quiet=True,
                                sentence=self.turn.sentence, arrived_at=timezone.now())
        [row] = self.about_the_work()
        self.assertEqual((row['title'], row['read']), (self.turn.sentence, False))

    def test_a_quiet_turn_is_not_new_when_the_older_alert_was_read(self):
        self.turn.delete()
        [older] = [row for row in alerts.items(self.actor) if row['target_kind'] == 'eligible_document_review']
        AlertRead.objects.create(actor=self.actor, key=older['key'])
        work_turns.update_turns(self.work.pk, first_run=True)
        [row] = self.about_the_work()
        self.assertEqual((row['title'], row['read']), (WorkTurn.objects.get().sentence, True))

    def test_opening_the_work_reads_the_alert(self):
        self.assertFalse(self.about_the_work()[0]['read'])
        self.assertEqual(self.client.get(f'/api/v1/work/{self.work.pk}').status_code, 200)
        self.client.get(f'/api/v1/work/{self.work.pk}')
        self.assertTrue(self.about_the_work()[0]['read'])
        self.assertEqual(AlertRead.objects.filter(actor=self.actor).count(), 1)
        with patch.object(AlertRead.objects, 'bulk_create') as write:
            alerts.mark_opened(self.actor, self.work.pk)
        write.assert_not_called()

    def test_access_is_checked_each_time_the_list_is_read(self):
        Grant.objects.filter(user=self.actor, case=self.case).update(active=False)
        self.assertEqual(self.about_the_work(), [])
        self.assertTrue(WorkTurn.objects.filter(cleared_at=None).exists())   # the next pass clears it

    def test_a_missing_pm_or_reviewer_opens_setup(self):
        setup = f'/setup/who-does-what?workspace={self.case.pk}'
        for kind in (WorkTurn.Kind.NO_PM, WorkTurn.Kind.NO_REVIEWER):
            WorkTurn.objects.filter(pk=self.turn.pk).update(kind=kind)
            row = next(row for row in alerts.items(self.actor) if row['target_kind'] == 'work_turn')
            self.assertEqual((row['url'], row['api_url']), (setup, None), kind)

    def test_an_admin_who_cannot_open_the_work_is_still_told_nobody_can_review(self):
        admin = get_user_model().objects.create_user('turns-admin')
        WorkTurn.objects.filter(pk=self.turn.pk).update(actor=admin, kind=WorkTurn.Kind.NO_REVIEWER)
        with patch.object(alerts, 'visible', return_value=FactoryWork.objects.none()), \
             patch.object(StaffMembership.objects, 'filter') as found:   # the database admits an admin only through staff setup
            found.return_value.values_list.return_value = [(self.case.tenant, self.case.synthetic)]
            self.assertEqual([row['label'] for row in alerts._turn_rows(admin)], [self.turn.sentence])
            found.return_value.values_list.return_value = []
            self.assertEqual(alerts._turn_rows(admin), [])

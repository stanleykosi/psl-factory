"""Whose turn a piece of PM-line work is (alerts step 2): the table of who is told, and the saved turns.

The walk and the rules use a real work with the page's answer stood in; one test takes a weekly report from real records, with the
real page answering."""
import hashlib
import inspect
import json
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.core import turn_words as words, work_turns
from apps.core.alert_models import WorkTurn, WorkTurnCheck
from apps.core.read_observation import observation_scope
from apps.identity.models import Grant
from apps.pmo import commercial_stations
from apps.policy.models import RegisteredReference
from apps.workflows import factory_reporting as reporting, factory_reporting_sent as sent
from apps.workflows import line_stations as ls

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
    activate(get_user_model().objects.get(username='human'), case, 'D05.role_principal_assignments', refs, evidence)


class TheTable(SimpleTestCase):
    def test_every_station_of_every_pm_line_has_an_entry(self):
        self.assertEqual(len(PM_LINES), 17)
        self.assertEqual(set(words.STEPS), PM_LINES)
        for definition in PM_LINES:
            stations = ls.LINES[definition][0]
            self.assertEqual(list(words.STEPS[definition]), [s.key for s in stations], definition)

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
        real = work_turns._load

        def load(pk):
            work = real(pk)
            work.definition, work.status = self.line, self.status
            return work

        for name, stand_in in (('_load', load), ('page_for', lambda user, pk: self.pages.get(user.pk)),
                               ('holders', lambda work, who: self.people.get(who, [])),
                               ('records_for', lambda user, work: user.pk in self.records),
                               ('_review_roles', lambda work: self.reviews)):
            patcher = patch.object(work_turns, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def at(self, station, *yours, others=()):
        """The page shows `station`; it is `yours` for these people, and `others` can only open it."""
        self.pages = {user.pk: work_turns.Page(station, user in yours, EVERY_STEP) for user in (*yours, *others)}

    def run_it(self, **kw):
        return work_turns.update_turns(self.work.pk, **kw)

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

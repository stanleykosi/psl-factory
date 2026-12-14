"""11 Dec 2026 (design engineer: "Remove from PM lines"): no hidden department review on any PM line; 13 Dec: none on any Finance step.
A non-synthetic case with the real specialist-source policy listing PMO and non-PMO processes. Real services and PostgreSQL."""
import json
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.pmo.models import CommercialDocumentBinding
from apps.policy.services import resolve
from apps.workflows import native_stations
from apps.workflows.models import FactoryProgress, FactoryWork, NativeStation
from tests import test_commercial_changes as h
from tests.helpers import rev
from tests.test_engagement_intake import activate

WAITING = 'The specialist findings have not reached this department yet.'


class PmLinesHaveNoHandoffTests(TestCase):
    def setUp(self):
        self.actor, self.case, self.e, self.template = h.fixture()
        self.revision = h.proposal(self.actor, self.case, self.e)
        h.approvals(self.actor, self.case, self.revision)
        # As on production: a real execution policy and the organisation's specialist-source policy listing every process.
        proof = self.e['policy_decision']
        profile = json.loads(Path('fixtures/factory-native-station.json').read_text())
        profile.pop('classification')
        activate(self.actor, self.case, native_stations.COMPONENT, profile, proof)
        from apps.identity.management.commands.activate_specialist_reading import _envelope, build_value
        from apps.policy.services import save_draft, transition

        envelope = _envelope(self.case, proof.pk, build_value('test-model'), timezone.now())
        envelope['fixture_scope'] = 'synthetic_test'  # policy scope must match the (synthetic) test case
        source = save_draft(self.actor, self.case.pk, envelope)
        transition(self.actor, source.pk, 'validated')
        transition(self.actor, source.pk, 'active')

    def policy_lists(self, *processes):
        from apps.agents import specialist_memory

        value = resolve(specialist_memory.COMPONENT, self.case)
        self.assertEqual(value.status, 'ACTIVE')
        listed = value.configuration.envelope['value']['processes']
        for process in processes:
            self.assertIn(process, listed)

    def test_every_pm_and_finance_step_is_exempt(self):
        exempt = native_stations.no_handoff_processes()
        self.assertEqual(exempt, {row['id'] for row in json.loads(Path('contracts/process-map.json').read_text())['rows']
                                  if row['department'] in ('PMO', 'Finance') and row['id'] in native_stations.PROCESSES})
        self.assertEqual(len(exempt), 63)
        self.assertTrue({'P01', 'P02', 'P08', 'P09', 'P19', 'P22', 'P45', 'P63'} <= exempt)
        self.assertTrue({'P04', 'P05', 'P10', 'P11', 'P12', 'P13', 'P15', 'P20', 'P52', 'P53'} <= exempt)  # 12 Dec: whole PMO department
        self.assertTrue({'F02', 'F32', 'F34', 'F36', 'F40', 'F45'} <= exempt)  # 13 Dec: "Yes, all Finance"

    def test_no_finance_step_has_a_review(self):
        # 13 Dec 2026: first the milestone hand-off (finding 68), then every Finance step ("Yes, all Finance").
        self.policy_lists('F34', 'F02', 'F32', 'F40')
        for process in ('F34', 'F02', 'F32', 'F40'):
            self.assertFalse(native_stations.enabled_for(self.case, process), process)

    def test_finance_and_pmo_work_runs_without_an_in_work_source_review(self):
        from apps.agents import specialist_packets

        skipped = specialist_packets.no_source_review()
        self.assertTrue({'F02', 'F32', 'F36', 'F45', 'P08'} <= skipped)
        self.assertNotIn('P41', skipped)  # the weekly report's checks are accepted on a visible station

    def test_the_sow_step_makes_no_handoff_and_does_not_block(self):
        self.policy_lists('P08', 'P09', 'P11')
        self.assertFalse(native_stations.enabled_for(self.case, 'P09'))
        self.assertFalse(NativeStation.objects.filter(process__in=['P08', 'P09']).exists())
        self.assertIsNone(native_stations.receive_advice('P09', self.revision, self.actor, case=self.case))
        version = h.draft_submission(self.actor, self.case.pk, self.revision.pk, self.template.pk, rev(self.case))
        self.assertTrue(CommercialDocumentBinding.objects.filter(version=version).exists())

    def test_a_shared_pmo_step_makes_no_handoff(self):
        self.policy_lists('P11')
        self.assertFalse(native_stations.enabled_for(self.case, 'P11'))  # 12 Dec: shared PMO steps have none either
        self.assertFalse(NativeStation.objects.filter(process='P11', subject_pk=str(self.template.pk)).exists())

    def test_the_migration_stops_a_waiting_p09_handoff_and_the_blocked_sow_work_carries_on(self):
        self.policy_lists('P09')
        source = self.e['requirements']
        with patch.object(native_stations, 'no_handoff_processes', return_value=frozenset()):
            station = NativeStation.objects.create(process='P09', subject_model='pmo.commercialrevision', subject_pk=str(self.revision.pk))
            finance = NativeStation.objects.create(process='F02', subject_model='finance.x', subject_pk='1')

        def work(definition, status, finding, tag, station=None):
            with connection.cursor() as cursor:  # stand-in rows for production's stuck work: skip the intake guards, test session only
                cursor.execute("SET session_replication_role = replica")
            row = FactoryWork.objects.create(definition=definition, actor=self.actor, case=self.case, key='k' + tag, business_key='b' + tag,
                request={'station': station.pk, 'process': station.process} if station else {}, request_hash='h', source_head=source, status=status, finding=finding)
            if station:
                station.work = row
                station.save(update_fields=['work'])
            FactoryProgress.objects.create(work=row, requested_by=self.actor, status='held', available_at=timezone.now())
            return row

        handoff = work('process-handoff/v1', 'waiting', 'The source findings need a decision from the information reviewer.', 'h', station)
        other = work('process-handoff/v1', 'waiting', 'x', 'f', finance)
        commercial = work('commercial/v1', 'blocked', WAITING, 'c')
        elsewhere = work('commercial/v1', 'blocked', 'Something else is wrong.', 'e')
        # Before: with the handoff in place the SOW step is refused, exactly as on production.
        with patch.object(native_stations, 'no_handoff_processes', return_value=frozenset()):
            with self.assertRaisesMessage(ValidationError, 'findings'):
                native_stations.receive_advice('P09', self.revision, self.actor, case=self.case)

        import_module('apps.workflows.migrations.0133_stop_pm_line_handoffs').stop(django_apps, None)
        with connection.cursor() as cursor:
            cursor.execute("SET session_replication_role = DEFAULT")

        for row in (handoff, other, commercial, elsewhere):
            row.refresh_from_db()
        self.assertEqual((handoff.status, handoff.cancel_requested), ('cancelled', True))
        self.assertEqual(handoff.finding, 'Not needed: hidden reviews removed from PM lines (11 Dec 2026).')
        self.assertEqual(FactoryProgress.objects.get(work=handoff).status, 'paused')
        self.assertEqual(other.status, 'waiting')                       # Finance handoff untouched
        self.assertEqual(FactoryProgress.objects.get(work=other).status, 'held')
        self.assertEqual((commercial.status, commercial.finding), ('ready', ''))
        self.assertEqual(FactoryProgress.objects.get(work=commercial).status, 'waiting')
        self.assertEqual(FactoryProgress.objects.get(work=commercial).available_at <= timezone.now(), True)
        self.assertEqual(elsewhere.status, 'blocked')                   # unrelated blocks stay
        # After: the SOW step goes through to the review.
        self.assertIsNone(native_stations.receive_advice('P09', self.revision, self.actor, case=self.case))
        version = h.draft_submission(self.actor, self.case.pk, self.revision.pk, self.template.pk, rev(self.case))
        self.assertTrue(CommercialDocumentBinding.objects.filter(version=version).exists())

    def test_0134_wakes_work_blocked_with_the_stored_finding_form(self):
        """Production stores a refused command's findings joined: "['...']". 0133 matched exactly and missed it."""
        source = self.e['requirements']
        with patch.object(native_stations, 'no_handoff_processes', return_value=frozenset()):
            station = NativeStation.objects.create(process='P09', subject_model='pmo.commercialrevision', subject_pk=str(self.revision.pk))

        def work(definition, status, finding, tag, station=None):
            with connection.cursor() as cursor:  # stand-in rows for production's stuck work: skip the intake guards, test session only
                cursor.execute("SET session_replication_role = replica")
            row = FactoryWork.objects.create(definition=definition, actor=self.actor, case=self.case, key='k' + tag, business_key='b' + tag,
                request={'station': station.pk, 'process': station.process} if station else {}, request_hash='h', source_head=source,
                status=status, finding=finding)
            if station:
                station.work = row
                station.save(update_fields=['work'])
            FactoryProgress.objects.create(work=row, requested_by=self.actor, status='held', available_at=timezone.now())
            return row

        work('process-handoff/v1', 'cancelled', 'Not needed: hidden reviews removed from PM lines (11 Dec 2026).', 'h', station)
        stuck = work('commercial/v1', 'blocked', "['" + WAITING + "']", 's')
        other = work('commercial/v1', 'blocked', "['Something else is wrong.']", 'o')

        import_module('apps.workflows.migrations.0134_wake_blocked_pm_work').wake(django_apps, None)
        with connection.cursor() as cursor:
            cursor.execute("SET session_replication_role = DEFAULT")

        stuck.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((stuck.status, stuck.finding), ('ready', ''))
        self.assertEqual(FactoryProgress.objects.get(work=stuck).status, 'waiting')
        self.assertEqual(other.status, 'blocked')
        self.assertEqual(FactoryProgress.objects.get(work=other).status, 'held')

    def test_the_finance_migration_stops_finance_reviews_and_wakes_the_work_waiting_on_them(self):
        source = self.e['requirements']
        with patch.object(native_stations, 'no_handoff_processes', return_value=frozenset()):
            paid = NativeStation.objects.create(process='F32', subject_model='finance.x', subject_pk='1')
            pmo = NativeStation.objects.create(process='P09', subject_model='pmo.commercialrevision', subject_pk=str(self.revision.pk))

        def work(definition, status, finding, tag, station=None):
            with connection.cursor() as cursor:  # stand-in rows for production's stuck work: skip the intake guards, test session only
                cursor.execute("SET session_replication_role = replica")
            row = FactoryWork.objects.create(definition=definition, actor=self.actor, case=self.case, key='k' + tag, business_key='b' + tag,
                request={'station': station.pk, 'process': station.process} if station else {}, request_hash='h', source_head=source, status=status, finding=finding)
            if station:
                station.work = row
                station.save(update_fields=['work'])
            FactoryProgress.objects.create(work=row, requested_by=self.actor, status='held', available_at=timezone.now())
            return row

        handoff = work('process-handoff/v1', 'waiting', 'The source findings need a decision from the information reviewer.', 'h', paid)
        done = work('process-handoff/v1', 'verified', '', 'd', pmo)
        receipt = work('pmo-finance/v1', 'blocked', str([WAITING]), 'r')  # stored joined, as on production
        elsewhere = work('pmo-finance/v1', 'blocked', 'Something else is wrong.', 'e')

        import_module('apps.workflows.migrations.0137_stop_finance_hidden_reviews').stop(django_apps, None)
        with connection.cursor() as cursor:
            cursor.execute("SET session_replication_role = DEFAULT")

        for row in (handoff, done, receipt, elsewhere):
            row.refresh_from_db()
        self.assertEqual((handoff.status, handoff.cancel_requested), ('cancelled', True))
        self.assertEqual(handoff.finding, 'Not needed: hidden reviews removed from Finance steps (13 Dec 2026).')
        self.assertEqual(FactoryProgress.objects.get(work=handoff).status, 'paused')
        self.assertEqual(done.status, 'verified')                       # finished work is not touched
        self.assertEqual((receipt.status, receipt.finding), ('ready', ''))
        self.assertEqual(FactoryProgress.objects.get(work=receipt).status, 'waiting')
        self.assertEqual(elsewhere.status, 'blocked')                   # unrelated blocks stay
        # Running it again changes nothing.
        import_module('apps.workflows.migrations.0137_stop_finance_hidden_reviews').stop(django_apps, None)
        receipt.refresh_from_db()
        self.assertEqual(receipt.status, 'ready')


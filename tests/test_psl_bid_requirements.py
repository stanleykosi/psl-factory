"""7 Dec 2026 (design engineer: "Yes, use the bid"): a received bid's document counts as the project's requirements on PSL's Costing
line, so the proposal can be made after the cost is calculated. Live work 3 (a bid assigned with only PSL's SOW template on its
commercial inputs) was calculated and then waited for `requirements` and `sow`. Real services and PostgreSQL; the private file store
and Tola's provider are mocked (test data)."""
import json
from io import StringIO
from operator import itemgetter
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from adapters.commercial_intake import FIELDS
from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.pmo import commercial_intake, commercial_stations as stations, rfp_replace_document as replacing
from apps.workflows import factory_commercial
from tests import test_psl_sow
from tests.helpers import rev
from tests.test_replace_bid_document import docx

MILESTONES = test_psl_sow.MILESTONES_REPLY['milestones'][:3]
OLD_TEXT = 'SAMPLE bid text: a fleet tracker for Harbourline'
NEW_TEXT = 'SAMPLE corrected bid text: Harbourline fleet tracker with driver app'


class BidRequirementsTests(TestCase):
    make, run_line, tola, key, scope, rows, estimates, read_stations, bid_roles, received_bid = itemgetter(
        'make', 'run_line', 'tola', 'key', 'scope', 'rows', 'estimates', 'read_stations', 'bid_roles',
        'received_bid')(vars(test_psl_sow.PslLineTests))

    def setUp(self):
        self.files = {}
        for name, effect in (('put', lambda key, data: self.files.__setitem__(key, data)), ('read', lambda upload: self.files[upload.key])):
            patch = mock.patch(f'adapters.case_uploads.{name}', side_effect=effect)
            patch.start()
            self.addCleanup(patch.stop)

    def bid_line(self, text=OLD_TEXT):
        """A received bid with its document, assigned: the commercial inputs name only PSL's SOW template (as live work 3 started)."""
        f = self.make(rfp=True)
        self.replace(f, text, 'first.docx')
        sources = dict.fromkeys(FIELDS)
        sources['template_id'] = f['template'].pk
        commercial_intake.capture(f['actor'], f['case'].pk, sources, f['head'].pk)
        self.assertTrue(self.run_line(f).startswith('Scope: waiting for the PM'))
        self.scope(f)
        self.assertTrue(self.run_line(f).startswith('Estimates: waiting for the PM'))
        return f

    def replace(self, f, text, name):
        from apps.pmo.models import RFPCase
        bid = RFPCase.objects.get(case=f['case'])
        return replacing.replace(f['actor'], f['case'].pk, bid.current_intake_id, docx(text, name), 'The right file.')

    def intake(self, f):
        return commercial_intake.read(f['actor'], f['case'], commercial_intake.latest(f['case']))

    def body(self, f, kind):
        return json.loads(Evidence.objects.get(pk=self.intake(f)[kind]).body)

    def test_a_received_bid_with_scope_and_estimate_is_calculated_then_proposed_with_the_bid_as_requirements(self):
        f = self.bid_line()
        self.estimates(f, MILESTONES)
        finding = self.run_line(f)
        self.assertIsNotNone(factory_commercial.calculation(f['work']), finding)
        data = self.intake(f)
        requirements = Evidence.objects.get(pk=data['requirements'])
        self.assertEqual((requirements.kind, requirements.source), ('requirements', stations.BID_SOURCE))
        body = json.loads(requirements.body)
        self.assertEqual((body['file_name'], body['text']), ('first.docx', OLD_TEXT))
        sow = Evidence.objects.get(pk=data['sow'])
        self.assertEqual((sow.kind, sow.source), ('sow', stations.SCOPE_SOURCE))
        self.assertNotIn('rate', sow.body)
        revision = factory_commercial.proposal(f['work'])
        self.assertIsNotNone(revision, finding)                     # the proposal is made (before: "awaits ... requirements, sow")
        self.assertEqual(revision.sources['requirements'], data['requirements'])
        self.assertIn('billing split', finding)                      # Price & billing split starts once the proposal exists
        rows, current, step = self.read_stations(f)
        self.assertEqual(current, 'split')

    def test_requirements_a_person_linked_are_never_replaced(self):
        f = self.bid_line()
        mine = add_evidence(f['actor'], f['case'].pk, 'requirements', 'Requirements the PM wrote (test data)', 'synthetic:pm')
        commercial_intake.capture(f['actor'], f['case'].pk, dict(self.intake(f), requirements=mine.pk), commercial_intake.latest(f['case']).pk)
        self.estimates(f, MILESTONES)
        self.replace(f, NEW_TEXT, 'second.docx')
        self.estimates(f, MILESTONES, predecessor=stations.current_estimates(f['case']).pk, days={'developer': (2, 21), 'pm_ba': 10})
        self.assertEqual(self.intake(f)['requirements'], mine.pk)
        self.assertEqual(self.body(f, 'sow')['project_scope'], stations.current_scope(f['case']).pk)

    def test_a_replaced_bid_document_is_linked_at_the_next_confirmation(self):
        f = self.bid_line()
        self.estimates(f, MILESTONES)
        first = self.intake(f)['requirements']
        self.assertEqual(self.body(f, 'requirements')['text'], OLD_TEXT)
        self.replace(f, NEW_TEXT, 'second.docx')
        self.estimates(f, MILESTONES, predecessor=stations.current_estimates(f['case']).pk, days={'developer': (2, 21), 'pm_ba': 10})
        self.assertNotEqual(self.intake(f)['requirements'], first)
        self.assertEqual((self.body(f, 'requirements')['file_name'], self.body(f, 'requirements')['text']), ('second.docx', NEW_TEXT))
        # confirming again with nothing changed links nothing new
        head = commercial_intake.latest(f['case']).pk
        self.assertIsNone(stations.link_estimate_sources(f['actor'], f['case'].pk))
        self.assertEqual(commercial_intake.latest(f['case']).pk, head)

    def test_the_command_links_the_bid_to_a_line_calculated_before_it_and_is_idempotent(self):
        f = self.bid_line()
        with mock.patch.object(stations, 'bid_sources_for', return_value={}):      # the code live work 3 was confirmed with
            self.estimates(f, MILESTONES)
        self.run_line(f)
        self.assertIsNotNone(factory_commercial.calculation(f['work']))
        self.assertIsNone(self.intake(f)['requirements'])
        self.assertIn('requirements', f['work'].finding)
        head = commercial_intake.latest(f['case']).pk
        out = StringIO()
        call_command('link_psl_estimate_sources', work=f['work'].pk, stdout=out)             # dry run: nothing changes
        self.assertIn('Would link', out.getvalue())
        self.assertEqual(commercial_intake.latest(f['case']).pk, head)
        call_command('link_psl_estimate_sources', work=f['work'].pk, apply=True, stdout=StringIO())
        self.assertNotEqual(commercial_intake.latest(f['case']).pk, head)
        self.assertEqual(self.body(f, 'requirements')['text'], OLD_TEXT)
        finding = self.run_line(f)
        self.assertIsNotNone(factory_commercial.proposal(f['work']), finding)
        head = commercial_intake.latest(f['case']).pk
        out = StringIO()
        call_command('link_psl_estimate_sources', work=f['work'].pk, apply=True, stdout=out)  # again: nothing changes
        self.assertIn('Nothing to link', out.getvalue())
        self.assertEqual(commercial_intake.latest(f['case']).pk, head)

    def test_a_project_without_a_bid_gets_no_requirements_from_one(self):
        f = self.make()
        sources = dict.fromkeys(FIELDS)
        sources['template_id'] = f['template'].pk
        commercial_intake.capture(f['actor'], f['case'].pk, sources, f['head'].pk)
        self.run_line(f)
        self.scope(f)
        self.run_line(f)
        self.estimates(f, MILESTONES)
        data = self.intake(f)
        self.assertEqual((data['requirements'], data['sow']), (None, None))

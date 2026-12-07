"""7 Dec 2026: a received bid on PSL's line moves from the confirmed estimate to the calculation, on real services and PostgreSQL.

Live work 3 waited at Costing after the PM confirmed the estimate: the bid's commercial inputs were started with only PSL's SOW
template, and the calculation (ACT08) needs a plan, an engineering estimate and a security estimate, so the work said "Costing
awaits source information: plan, engineering_estimate, security_estimate" for ever. Confirming the estimate now links it as those
sources; a line confirmed before that is linked by `link_psl_estimate_sources`. The Costing station says what it is doing or
waiting for, and who moves it on. Tola's drafts use a mocked provider (test data).
"""
import json
from operator import itemgetter
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from adapters.commercial_intake import FIELDS
from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.pmo import commercial_intake, commercial_stations as stations
from apps.pmo.costing_models import CostingRun
from apps.workflows import factory_commercial
from tests import test_psl_sow

MILESTONES = test_psl_sow.MILESTONES_REPLY['milestones'][:3]
LIVE_WAIT = 'Costing awaits source information: plan, engineering_estimate, security_estimate'
AFTER_CALCULATION = 'Commercial preparation awaits source information: requirements, sow, requirements'   # the engine's own words


class CostingAdvanceTests(TestCase):
    # the PSL line's helpers (bound here, not imported by name: a test class in this module's names would run its tests here too)
    make, run_line, tola, key, scope, rows, estimates, read_stations = itemgetter(
        'make', 'run_line', 'tola', 'key', 'scope', 'rows', 'estimates', 'read_stations')(vars(test_psl_sow.PslLineTests))

    def as_on_live(self):
        """A line whose commercial inputs name only PSL's SOW template, as assigning a received bid starts it (live work 3)."""
        f = self.make()
        sources = dict.fromkeys(FIELDS)
        sources['template_id'] = f['template'].pk
        commercial_intake.capture(f['actor'], f['case'].pk, sources, f['head'].pk)
        self.assertTrue(self.run_line(f).startswith('Scope: waiting for the PM'))
        self.scope(f)
        self.assertTrue(self.run_line(f).startswith('Estimates: waiting for the PM'))
        return f

    def intake(self, f):
        return commercial_intake.read(f['actor'], f['case'], commercial_intake.latest(f['case']))

    def test_confirming_the_estimate_runs_the_calculation(self):
        f = self.as_on_live()
        self.estimates(f, MILESTONES)
        finding = self.run_line(f)
        run = factory_commercial.calculation(f['work'])
        self.assertIsNotNone(run, finding)                       # ACT08 ran from the confirmed estimate (before: LIVE_WAIT for ever)
        data = self.intake(f)
        linked = Evidence.objects.filter(pk__in=[data[k] for k in stations.ESTIMATE_KINDS])
        self.assertEqual(sorted(linked.values_list('kind', flat=True)), sorted(stations.ESTIMATE_KINDS))
        self.assertEqual(set(linked.values_list('source', flat=True)), {stations.ESTIMATE_SOURCE})
        body = json.loads(linked.first().body)
        self.assertEqual((body['project_estimates'], body['confirmed_by']), (stations.current_estimates(f['case']).pk, 'Ada Obi'))
        self.assertNotIn('running_costs', body)                  # no amounts outside the private costing inputs
        self.assertNotIn('rate', json.dumps(body['roles']))

        self.assertEqual(run.result['status'], 'known')
        self.assertEqual(run.evidence_id, data['inputs'])
        self.assertEqual(finding, AFTER_CALCULATION)               # what still stops the proposal on this line (BUILD-STATE exception)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['for_you']), ('costing', False))
        self.assertEqual(step['text'], 'The cost is calculated. The proposal waits for the requirements and the SOW source document on '
                                       'this line’s commercial inputs; the PM adds them.')

        # new days: a new calculation from the re-linked estimate; a person's own source is never replaced
        mine = add_evidence(f['actor'], f['case'].pk, 'security_estimate', 'Security team estimate (test data)', 'synthetic:security-team')
        commercial_intake.capture(f['actor'], f['case'].pk, dict(self.intake(f), security_estimate=mine.pk), commercial_intake.latest(f['case']).pk)
        self.estimates(f, MILESTONES, predecessor=stations.current_estimates(f['case']).pk, days={'developer': (2, 21), 'pm_ba': 10})
        again = self.intake(f)
        self.assertEqual(again['security_estimate'], mine.pk)
        self.assertNotEqual(again['engineering_estimate'], data['engineering_estimate'])
        self.run_line(f)
        self.assertNotEqual(factory_commercial.calculation(f['work']).pk, run.pk)
        self.assertEqual(CostingRun.objects.filter(case=f['case']).count(), 2)

    def test_a_line_confirmed_before_the_link_is_moved_on_by_the_command(self):
        f = self.as_on_live()
        with mock.patch.object(stations, 'estimate_sources', return_value={}):     # the code live work 3 was confirmed with
            self.estimates(f, MILESTONES)
        self.assertEqual(self.run_line(f), LIVE_WAIT)
        self.assertIsNone(factory_commercial.calculation(f['work']))
        _, current, step = self.read_stations(f)
        self.assertEqual(current, 'costing')
        self.assertEqual(step['text'], 'Waiting for the delivery plan, the engineering estimate and the security estimate on this line’s '
                                       'commercial inputs. The PM adds them; the cost is calculated as soon as they are in.')

        call_command('link_psl_estimate_sources', work=f['work'].pk, stdout=StringIO())      # without --apply: nothing changes
        self.assertIsNone(self.intake(f)['plan'])
        call_command('link_psl_estimate_sources', work=f['work'].pk, apply=True, stdout=StringIO())
        self.assertEqual(self.run_line(f), AFTER_CALCULATION)
        self.assertEqual(factory_commercial.calculation(f['work']).result['status'], 'known')
        head = commercial_intake.latest(f['case']).pk
        call_command('link_psl_estimate_sources', work=f['work'].pk, apply=True, stdout=StringIO())   # again: nothing changes
        self.assertEqual(commercial_intake.latest(f['case']).pk, head)

    def test_the_costing_station_says_what_it_waits_for_and_who_acts(self):
        words = stations.costing_words
        self.assertEqual(words('running', ''), stations.CALCULATING)
        self.assertEqual(words('waiting', 'Calculate through the reviewed native costing rule'), stations.CALCULATING)
        self.assertIn('PMO Lead and Finance to confirm PSL’s costing rule',
                      words('owner_needed', 'owner_needed: Current independent costing rule/oracle confirmation and human policy activation are required'))
        self.assertIn('Waiting for the costing inputs', words('waiting', 'Costing awaits source information: inputs'))
        self.assertIn('The PM checks the estimate', words('waiting', 'Declared costing has unknown or invalid operands; correct the source inputs'))
        self.assertEqual(words('waiting', 'Something new'), 'Waiting: Something new')
        self.assertNotIn(words('waiting', ''), ('Waiting', 'Waiting.'))

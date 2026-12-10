"""Line 5 (9 Dec 2026): Planning drafts its sources from Costing and the PM agrees the baseline from the client-signed SOW."""
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.pmo import engagement_won, planning_baseline, planning_sources
from apps.pmo.models import Baseline, BaselineAdoption
from apps.policy import client_signature
from tests.document_helpers import artifact
from tests.helpers import rev
from tests.test_commercial_client_response import CommercialClientFixture


class PlanningBaselineTests(CommercialClientFixture, TestCase):
    def setUp(self):
        self.setup_client_response()
        self.client.force_login(self.actor)
        self.url = f'/api/v1/projects/{self.case.pk}/planning'

    def step(self, view, key):
        return next(s for s in view['steps'] if s['key'] == key)

    def agree(self, **values):
        body = {'action': 'agree_baseline', 'revision': rev(self.case), 'method': 'synthetic-reviewed-file',
                'sow_locator': 'SOW, page 9', 'prd_locator': 'PRD, page 14', **values}
        return self.client.post(self.url, body, content_type='application/json')

    def test_it_holds_in_plain_words_until_the_client_signature_rules_and_signer_are_set(self):
        # Before the client signs, the next step waits for the client; the missing rules are already shown as PSL's to set.
        view = planning_baseline.read(self.actor, self.case)
        self.assertEqual((view['state'], self.step(view, 'signed')['state'], self.step(view, 'rules')['state']), ('held', 'waiting', 'held'))
        metadata, response = self.record()  # signed, signer eligibility undecided
        view = planning_baseline.read(self.actor, self.case)
        self.assertEqual(view['state'], 'held')
        self.assertEqual(self.step(view, 'rules')['state'], 'held')
        self.assertIn('PSL has not yet set who may sign for the client', view['held'])
        self.assertFalse(view['can_agree'])
        refused = self.agree()
        self.assertEqual(refused.status_code, 422, refused.content)
        self.assertIn('PSL has not yet set who may sign for the client', refused.json()['message'])
        self.assertFalse(Baseline.objects.filter(case=self.case, signed__isnull=False).exists())
        # The rules are set, but the signed response names no signer: the Costing record is corrected, not retyped here.
        self.configure()
        view = planning_baseline.read(self.actor, self.case)
        self.assertIn('does not name an owner-confirmed signer', self.step(view, 'rules')['detail'])
        self.record(predecessor=metadata.pk, party_ref='synthetic-client')
        view = planning_baseline.read(self.actor, self.case)
        self.assertEqual((view['state'], view['signer'], view['can_agree']), ('ready', 'Synthetic client representative', True))
        self.assertEqual([s['state'] for s in view['steps']], ['done'] * 4)
        # Tola's proposal shows what it rests on, the same records Costing holds.
        proposal = self.proposal.sources
        self.assertEqual({s['evidence_id'] for s in view['sources']} >= {proposal['plan'], proposal['costing'], proposal['sow']}, True)

    def test_the_pm_confirms_two_places_and_the_signed_sow_becomes_the_baseline_without_another_approval(self):
        self.configure()
        self.record(party_ref='synthetic-client')
        for bad, message in [({'method': 'a handshake'}, 'how the client signed'), ({'prd_locator': 'SOW, page 9'}, 'must differ'), ({'sow_locator': '  '}, 'where in the signed document')]:
            refused = self.agree(**bad)
            self.assertEqual(refused.status_code, 422, refused.content)
            self.assertIn(message, refused.json()['message'])
        self.assertFalse(Baseline.objects.filter(case=self.case, signed__isnull=False).exists())
        agreed = self.agree()
        self.assertEqual(agreed.status_code, 200, agreed.content)
        baseline = Baseline.objects.get(case=self.case)
        self.assertEqual((baseline.plan_id, baseline.costing_id, baseline.sow_id), (self.proposal.sources['plan'], self.proposal.sources['costing'], self.proposal.sources['sow']))
        self.assertIsNotNone(baseline.signed_id)
        self.assertEqual(BaselineAdoption.objects.filter(revision=self.proposal).count(), 1)
        # The PRD is the requirements Costing priced, recorded as the PRD; nothing was invented.
        prd = Evidence.objects.get(case=self.case, kind='prd')
        self.assertEqual(prd.body, Evidence.objects.get(pk=self.proposal.sources['requirements']).body)
        view = planning_baseline.read(self.actor, self.case)
        self.assertEqual(view['state'], 'adopted')
        again = self.agree()
        self.assertEqual(again.status_code, 422)
        self.assertIn('already agreed', again.json()['message'])

    def test_the_planning_read_carries_the_plan_the_station_boards_draw(self):
        # 10 Dec 2026 (L05 stations): Costing's milestones by week and billing split, and who agreed the baseline, as plain read fields.
        from uuid import uuid4
        from apps.core.factory_api.planning import schedule
        from apps.pmo.sow_models import BillingSplit, ProjectEstimates, ProjectScope
        self.assertIsNone(schedule(self.actor, self.case, None, None))
        evidence = Evidence.objects.get(pk=self.proposal.sources['plan'])
        made = lambda **more: dict(sha256='0' * 64, operation_key=uuid4(), actor=self.actor, **more)
        scope = ProjectScope.objects.create(case=self.case, evidence=evidence, payload={}, **made())
        ProjectEstimates.objects.create(case=self.case, scope=scope, evidence=evidence, inputs=evidence, **made(payload={'milestones': [
            {'name': 'Designs approved', 'start_week': 1, 'end_week': 2}, {'name': 'Pilot live', 'start_week': 3, 'end_week': 6}]}))
        BillingSplit.objects.create(revision=self.proposal, **made(payload={'billing_stages': [
            {'name': 'Contract signed', 'percent': '30', 'trigger': 'Contract signed'}, {'name': 'Pilot live', 'percent': '70', 'trigger': 'Pilot live'}]}))
        plan = schedule(self.actor, self.case, None, None)
        self.assertEqual((plan['weeks'], [m['name'] for m in plan['milestones']], [b['percent'] for b in plan['billing_stages']]), (6, ['Designs approved', 'Pilot live'], ['30', '70']))
        self.assertEqual((plan['confirmed'], plan['agreed'], plan['handed_at']), (None, None, None))
        self.configure()
        self.record(party_ref='synthetic-client')
        self.assertEqual(self.agree().status_code, 200)
        agreed = schedule(self.actor, self.case, None, None)['agreed']
        self.assertEqual(agreed['version'], self.proposal.number)
        self.assertTrue(agreed['by'])

    def test_planning_drafts_its_sources_from_the_costing_proposal_and_the_correlations_are_complete(self):
        capture = SimpleNamespace(pk=7, data={'route': 'A', 'rfp_disposition': 3})
        with patch('apps.pmo.engagement_won.engagement.current_capture', return_value=capture):
            value = engagement_won.costing_sources(self.actor, self.case)
        sources = self.proposal.sources
        self.assertEqual({k: v['id'] for k, v in value['inputs'].items()},
                         {'prd_id': sources['requirements'], 'scope_id': sources['plan'],
                          'engineering_estimate_id': sources['engineering_estimate'], 'security_estimate_id': sources['security_estimate']})
        self.assertFalse(value['planning_approval_granted'])
        payload = {**{k: v['id'] for k, v in value['inputs'].items()}, 'source_correlations': value['correlations']}
        self.assertTrue(planning_sources.assessment(self.case, payload)['complete'])
        # A direct engagement (not from a won bid) draws nothing from costing.
        with patch('apps.pmo.engagement_won.engagement.current_capture', return_value=SimpleNamespace(pk=7, data={'route': 'B', 'rfp_disposition': None})):
            self.assertIsNone(engagement_won.costing_sources(self.actor, self.case))

    def test_the_pm_names_the_signer_here_and_the_company_rule_is_not_a_fixed_person(self):
        # The company rule: one signer slot that stands for whoever the PM records, by email or signed PDF.
        identity = add_evidence(self.actor, self.case.pk, 'client_identity', 'Synthetic signer slot', 'synthetic:slot')
        artifact(self.actor, self.case, client_signature.COMPONENT, 'schema:psl/client-signature-contract/v1',
                 {**client_signature.value(identity.pk), 'allow_synthetic': True}, self.e['policy_decision'])
        self.record()  # signed, signer eligibility undecided
        view = planning_baseline.read(self.actor, self.case)
        self.assertEqual((view['state'], view['signer'], view['methods']), ('ready', 'Synthetic client representative', ['email', 'signed_pdf']))
        self.assertFalse(view['signer_named'])
        self.assertEqual(self.agree(method='email', signer_name='Ada Client').status_code, 200)
        baseline = Baseline.objects.get(case=self.case)
        self.assertIsNotNone(baseline.signed_id)
        self.assertEqual(planning_baseline.read(self.actor, self.case)['state'], 'adopted')

    def company_rule(self):
        # The company rule: one signer slot that stands for whoever the PM records, by email or signed PDF.
        identity = add_evidence(self.actor, self.case.pk, 'client_identity', 'Synthetic signer slot', 'synthetic:slot')
        artifact(self.actor, self.case, client_signature.COMPONENT, 'schema:psl/client-signature-contract/v1',
                 {**client_signature.value(identity.pk), 'allow_synthetic': True}, self.e['policy_decision'])
        self.record()

    def test_agreed_by_email_needs_no_page_references_and_a_signed_copy_still_does(self):
        # 10 Dec live test: by email there is no document page; the signed SOW Costing recorded and the PRD recorded with it are the places.
        self.company_rule()
        refused = self.agree(method='signed_pdf', sow_locator='', prd_locator='')
        self.assertEqual(refused.status_code, 422, refused.content)
        self.assertIn('where in the signed document', refused.json()['message'])
        same = self.agree(method='signed_pdf', sow_locator='Page 9', prd_locator='Page 9')
        self.assertEqual(same.status_code, 422, same.content)    # one signature cannot stand for both documents: the rule stays
        self.assertFalse(Baseline.objects.filter(case=self.case, signed__isnull=False).exists())
        agreed = self.agree(method='email', sow_locator='', prd_locator='')
        self.assertEqual(agreed.status_code, 200, agreed.content)
        self.assertIsNotNone(Baseline.objects.get(case=self.case).signed_id)

    def test_the_receipt_names_the_client_signer_and_the_pm_who_recorded_it(self):
        from apps.core.factory_api.planning import schedule
        self.company_rule()
        self.assertEqual(self.agree(method='email', sow_locator='', prd_locator='').status_code, 200)
        agreed = schedule(self.actor, self.case, None, None)['agreed']
        self.assertEqual(agreed['signer'], 'Synthetic client representative')
        self.assertEqual(agreed['by'], self.actor.get_full_name() or self.actor.username)

    def test_after_the_plan_is_confirmed_and_the_baseline_agreed_the_project_has_the_planned_milestones_with_their_billing_stages(self):
        # 10 Dec live test (finding 39): the hand-off receipt said 4 milestones but the project's Milestones tab and header read none.
        from apps.core.project_journey import finance_facts
        from apps.pmo import planning_revision
        stages = [{'name': 'Contract signed', 'percent': '30', 'trigger': 'SOW signed'}, {'name': 'UAT passed', 'percent': '30', 'trigger': 'UAT passed'},
                  {'name': 'Pilot live', 'percent': '20', 'trigger': 'Pilot live'}, {'name': 'Full rollout', 'percent': '20', 'trigger': 'Go-live'}]
        rows = [('Design and setup', 'Designs approved', 1, None), ('Core build', 'Core build complete', 3, None), ('UAT', 'UAT passed', 1, 1), ('Rollout', 'Full rollout', 1, 3)]
        phases = [{'origin': i, 'phase': p, 'milestone': m, 'weeks': w, 'stage': s, 'why': ''} for i, (p, m, w, s) in enumerate(rows)]
        packet = Evidence.objects.get(pk=self.proposal.sources['plan'])
        self.company_rule()
        self.assertEqual(self.agree(method='email', sow_locator='', prd_locator='').status_code, 200)
        with patch.object(planning_revision, 'costing_stages', lambda case: stages), patch.object(planning_revision, 'standing', lambda case, p: phases):
            planning_revision.record_milestones(self.case, packet)
        response = self.client.get(f'/api/v1/projects/{self.case.pk}/money')
        self.assertEqual(response.status_code, 200, response.content)
        items = [row for row in response.json()['items'] if row['contract_stage']]
        self.assertEqual([r['label'] for r in items], ['Designs approved', 'Core build complete', 'UAT passed', 'Full rollout'])
        self.assertEqual([(r['billing_stage'] or {}).get('name') for r in items], [None, None, 'UAT passed', 'Full rollout'])
        self.assertEqual([r['stage_position'] for r in items], [1, 2, 3, 4])
        self.assertTrue(all(r['amount'] is None and r['completed_at'] is None and r['missing_reason'] for r in items))    # unknown stays unknown
        facts = finance_facts(self.actor, self.case)
        self.assertEqual((facts['stages'], facts['next']), (2, 'Designs approved'))

from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.agents.models import AgentRun
from apps.agents.services import extract_evidence
from apps.core.evidence_access import public_agent_runs
from apps.core.services import add_evidence
from apps.identity.factory_access import project_cases
from apps.identity.models import Grant
from tests.helpers import setup_case


class AgentSourceVisibilityTests(TestCase):
    def test_generic_workspace_excludes_private_domain_runs_but_retains_public_runs(self):
        actor, case = setup_case(username='agent-visibility-human')
        source = 'synthetic:agent-source-visibility'
        public = add_evidence(actor, case.pk, 'requirements', 'VISIBLE_PUBLIC_AGENT_RESULT', source)
        run = extract_evidence(actor, case.pk, public.pk, 'P14')
        private = {
            'p14_inputs': 'RESTRICTED_COSTING_AGENT_RESULT',
            'planning_packet': 'RESTRICTED_PLANNING_AGENT_RESULT',
            'agent_private_commercial_intake': 'RESTRICTED_COMMERCIAL_AGENT_RESULT',
        }
        for kind, marker in private.items():
            evidence = add_evidence(actor, case.pk, kind, marker, source)
            with self.assertRaises(ValidationError):
                extract_evidence(actor, case.pk, evidence.pk, 'P14')
            # Existing domain runs must stay private even when they share the public run's process.
            AgentRun.objects.create(
                case=case, actor=actor, evidence=evidence, process_id='P14', provider='synthetic-domain-reader-fixture',
                result={'facts': [{'quote': marker, 'evidence_id': evidence.pk, 'version': evidence.version}],
                        'uncertainties': []},
            )
        rows = AgentRun.objects.filter(case=case)
        self.assertEqual(rows.count(), 4)
        visible = public_agent_runs(rows.filter(case__in=project_cases(actor)))
        self.assertEqual(list(visible.values_list('pk', flat=True)), [run.pk])
        self.assertEqual(visible.get().result['facts'][0]['quote'], public.body)

        self.client.force_login(actor)
        response = self.client.get(f'/api/v1/projects/{case.pk}/documents')
        self.assertEqual(response.status_code, 200, response.content)
        section, = response.json()['sections']
        self.assertEqual([item['record_id'] for item in section['items']], [public.pk])
        for marker in private.values():
            self.assertNotContains(response, marker)

    def test_agent_extract_does_not_replace_case_or_current_reader_access(self):
        actor, case = setup_case(username='agent-visibility-revoked')
        evidence = add_evidence(actor, case.pk, 'requirements', 'Visible while authorised', 'synthetic:visibility')
        run = extract_evidence(actor, case.pk, evidence.pk, 'P14')
        self.client.force_login(actor)
        url = f'/api/v1/projects/{case.pk}/documents'
        self.assertEqual(self.client.get(url).json()['sections'][0]['items'][0]['record_id'], evidence.pk)
        Grant.objects.filter(case=case, user=actor, action='case.read').update(active=False)
        self.assertTrue(Grant.objects.filter(case=case, user=actor, action='agent.extract', active=True).exists())
        self.assertFalse(public_agent_runs(AgentRun.objects.filter(pk=run.pk, case__in=project_cases(actor))).exists())
        denied = self.client.get(url)
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(denied.json()['code'], 'not_found')
        self.assertNotIn('sections', denied.json())

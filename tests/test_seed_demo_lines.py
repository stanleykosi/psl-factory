"""The demo's production lines: every line has at least one synthetic work item, seen by the right demo person."""
import tempfile
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase

from apps.core.models import Case
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryWork
from tests.test_seed_psl_demo import slow_clock

QUEUES = ('needs_me', 'waiting', 'mine', 'active', 'decisions', 'exceptions', 'unassigned', 'verified')
SIGN_IN = {'tunde': 'tunde.bello', 'chinedu': 'chinedu.okeke', 'kemi': 'kemi.adebayo', 'ada': 'ada.okafor',
           'folake': 'folake.bello', 'ngozi': 'ngozi.adeyemi', 'amaka': 'amaka.obi'}
# Every line the frontend shows, with one demo person who must find its work on their own list.
SEEN_BY = {
    'rfp-response/v1': 'kemi', 'engagement/v1': 'kemi', 'planning/v1': 'kemi', 'commercial/v1': 'kemi',
    'delivery-release/v1': 'kemi', 'pmo-weekly-report/v1': 'kemi',
    'delivery-go-live/v1': 'tunde', 'delivery-hypercare/v1': 'tunde', 'delivery-archive/v1': 'tunde',
    'delivery-handover/v1': 'chinedu', 'delivery-closure/v1': 'kemi',
    'pmo-change/v1': 'chinedu', 'pmo-emergency/v1': 'tunde', 'pmo-escalation/v1': 'tunde', 'pmo-issues/v1': 'chinedu',
    'pmo-minutes/v1': 'tunde', 'pmo-leadership-report/v1': 'kemi',
    'pmo-finance/v1': 'ada', 'finance-accounts/v1': 'ada', 'finance-ppe/v1': 'ada', 'finance-schedules/v1': 'ada',
    'finance-forecast/v1': 'ada', 'finance-ledger/v1': 'ada', 
}


# BU and payroll work stay out of the general lists: their own workbenches own discovery. BU work opens only to its named
# source readers and recipients, so no demo lead opens it. Payroll opens only to the HR readers its rule names.
RESTRICTED = ('finance-bu/v1', 'finance-payroll/v1')


class SeedDemoLinesTests(TestCase):
    def setUp(self):
        slow_clock(self)

    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as folder:
            call_command('seed_psl_demo', credentials_file=str(Path(folder) / 'people.txt'), stdout=StringIO())

    def client_for(self, key):
        client = Client()
        client.force_login(get_user_model().objects.get(username=SIGN_IN[key] + '@psl-demo.test'))
        return client

    def lines_seen(self, key):
        client, found = self.client_for(key), {}
        for queue in QUEUES:
            response = client.get('/api/v1/work', {'queue': queue, 'limit': 50})
            self.assertEqual(response.status_code, 200, (key, queue, response.content))
            body = response.json()
            # A slow read defers rows to their own link instead of listing them; the person still has them on the list.
            for item in body['items']:
                found.setdefault(item['line'], set()).add(item['id'])
            for item in body['deferred']:
                found.setdefault(FactoryWork.objects.get(pk=item['id']).definition, set()).add(item['id'])
        return found

    def test_every_line_has_a_work_item_its_demo_person_can_open(self):
        seen = {key: self.lines_seen(key) for key in set(SEEN_BY.values())}
        for line in DEFINITIONS:
            if line in RESTRICTED or line == 'process-handoff/v1':
                continue
            person = SEEN_BY[line]
            ids = seen[person].get(line, set())
            self.assertTrue(ids, f'{line} has no work item on {person}\'s lists')
            detail = self.client_for(person).get(f'/api/v1/work/{min(ids)}')
            self.assertEqual(detail.status_code, 200, (line, detail.content))

    def test_restricted_business_unit_work_exists_and_stays_closed_to_the_leads(self):
        for line in ('finance-bu/v1',):
            work = FactoryWork.objects.get(definition=line)
            self.assertEqual(work.case.tenant, 'psl-demo')
            for person in ('ada', 'kemi', 'ngozi', 'amaka'):
                self.assertEqual(self.client_for(person).get(f'/api/v1/work/{work.pk}').status_code, 404, (line, person))

    def payroll_work(self):
        return FactoryWork.objects.get(definition='finance-payroll/v1')

    def test_ngozi_and_amaka_are_named_payroll_readers_and_nobody_else_gains_access(self):
        work = self.payroll_work()
        for person in ('ngozi', 'amaka'):
            response = self.client_for(person).get(f'/api/v1/work/{work.pk}')
            self.assertEqual(response.status_code, 200, (person, response.content))
            self.assertEqual(response.json()['line'], 'finance-payroll/v1')
        for person in ('kemi', 'ada', 'tunde', 'chinedu'):
            self.assertEqual(self.client_for(person).get(f'/api/v1/work/{work.pk}').status_code, 404, person)
        # Naming them for payroll opens nothing else to them.
        bu = FactoryWork.objects.get(definition='finance-bu/v1')
        for person in ('ngozi', 'amaka'):
            self.assertEqual(self.client_for(person).get(f'/api/v1/work/{bu.pk}').status_code, 404, person)

    def test_each_named_reader_recorded_the_hr_receipt_as_themselves(self):
        from apps.finance.hrfinance_models import HRHandoffRecord
        work = self.payroll_work()
        actors = set(HRHandoffRecord.objects.filter(kind='receipt', contract__need__case=work.case)
                     .values_list('actor__username', flat=True))
        self.assertTrue({'ngozi.adeyemi@psl-demo.test', 'amaka.obi@psl-demo.test'} <= actors, actors)

    def test_removing_a_name_from_the_rule_removes_that_readers_access_on_the_next_read(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.policy.payroll_drafts import draft_payroll_policy
        from apps.policy.payroll_validators import ACCESS
        from apps.policy.services import active_component, reference_values, transition
        work = self.payroll_work()
        amaka = get_user_model().objects.get(username='amaka.obi@psl-demo.test')
        rule = reference_values(active_component(ACCESS, work.case))[0]
        rule = dict(rule, reader_ids=[pk for pk in rule['reader_ids'] if pk != amaka.pk])
        proof = work.case.evidence.filter(kind='policy_decision').order_by('pk').first()
        revised = draft_payroll_policy(work.actor, work.case.pk, ACCESS, rule, proof.pk, timezone.now() - timedelta(seconds=1))
        transition(work.actor, revised.pk, 'validated')
        transition(work.actor, revised.pk, 'active')
        self.assertEqual(self.client_for('amaka').get(f'/api/v1/work/{work.pk}').status_code, 404)
        self.assertEqual(self.client_for('ngozi').get(f'/api/v1/work/{work.pk}').status_code, 200)

    def test_the_demo_cast_and_synthetic_projects_stay_synthetic(self):
        cases = Case.objects.filter(tenant='psl-demo')
        self.assertTrue(all(case.synthetic and case.kind == 'project' for case in cases))
        extra = get_user_model().objects.filter(username__contains='-', is_active=True).exclude(
            username__endswith='@psl-demo.test').exclude(username__startswith='psl-demo-')
        self.assertFalse(extra.exists(), list(extra.values_list('username', flat=True)))
        for user in get_user_model().objects.filter(username__endswith='@psl-demo.test'):
            if user.username.split('@')[0] not in SIGN_IN.values():
                self.assertFalse(user.has_usable_password(), user.username)

    def lines_of(self, key):
        body = self.client_for(key).get('/api/v1/lines').json()
        return {item['key'] for item in body['items']}

    def test_the_ceo_may_start_every_line(self):
        # D-217: the CEO's role offers all 26 lines. BU totals opens where a BU source rule names her (the December BU
        # project) and payroll where a payroll access rule names her (the January payroll project, demo values).
        from apps.core.factory_api.intake import STARTS
        self.assertEqual(self.lines_of('folake'), set(STARTS) | {'received-bid'})
        projects = self.client_for('folake').get('/api/v1/lines/projects', {'line': 'finance-payroll/v1'}).json()
        self.assertEqual([item['title'] for item in projects['items']], ['PSL HR \u00b7 payroll run, January'])

    def test_lines_follow_each_demo_persons_role(self):
        from apps.identity.factory_access import ROLE_LINES
        kemi, ada = self.lines_of('kemi'), self.lines_of('ada')
        self.assertLessEqual(kemi, ROLE_LINES[('pmo-lead', 'lead')])
        self.assertTrue({'commercial/v1', 'pmo-leadership-report/v1', 'received-bid'} <= kemi, kemi)
        self.assertEqual(ada, ROLE_LINES[('finance-lead', 'lead')])
        self.assertIn('pmo-finance/v1', kemi)
        # 2 Dec 2026: Tunde and Chinedu are PMO members; their own projects offer every member line but the received bid.
        for person in ('tunde', 'chinedu'):
            self.assertEqual(self.lines_of(person), ROLE_LINES[('pmo-lead', 'member')] - {'received-bid'}, person)

    def test_ngozi_and_amaka_start_payroll_on_the_hr_project_and_nothing_else(self):
        for person in ('ngozi', 'amaka'):
            self.assertEqual(self.lines_of(person), {'finance-payroll/v1'}, person)
            projects = self.client_for(person).get('/api/v1/lines/projects', {'line': 'finance-payroll/v1'}).json()
            self.assertEqual([item['title'] for item in projects['items']], ['PSL HR \u00b7 payroll run, December', 'PSL HR \u00b7 payroll run, January', 'PSL HR \u00b7 payroll run, November'])
        self.assertNotIn('finance-payroll/v1', self.lines_of('kemi') | self.lines_of('ada'))
        # D-217: Ada starts BU totals only on the project whose source rule names her.
        projects = self.client_for('ada').get('/api/v1/lines/projects', {'line': 'finance-bu/v1'}).json()
        self.assertEqual([item['title'] for item in projects['items']], ['PSL Finance \u00b7 business unit totals, December'])

    def test_kemi_and_folake_alone_may_log_a_received_bid(self):
        for person in SIGN_IN:
            body = self.client_for(person).get('/api/v1/received-bids/organisations').json()
            self.assertEqual([item['organisation'] for item in body['items']],
                             ['psl-demo'] if person in ('kemi', 'folake') else [], person)

    def test_ada_starts_bu_totals_and_it_waits_on_the_synthetic_reviewer(self):
        from apps.finance.bu_models import BUWork
        from apps.workflows import factory
        case = Case.objects.get(tenant='psl-demo', title='PSL Finance \u00b7 business unit totals, December')
        ada = get_user_model().objects.get(username='ada.okafor@psl-demo.test')
        source = BUWork.objects.get(case=case, kind='source', reference=f'december-events-{ada.pk}')
        response = self.start('ada', 'finance-bu/v1', case.title, lambda c, f: {'inputs': {
            'mode': 'event', 'payroll_id': None, 'source_id': source.pk, 'rule_ids': [], 'comparison': None}})
        self.assertEqual(response.status_code, 200, response.content)
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting', work.finding)
        # The work waits on the source review; neither Ada nor Folake is the reviewer the rule names.
        from apps.policy.bu_validators import AUTH
        from apps.policy.services import active_component, reference_values
        assignments = reference_values(active_component(AUTH, case))[0]['assignments']
        reviewer = get_user_model().objects.get(pk=assignments[0]['user_id'])
        self.assertEqual(reviewer.username, 'bu-reviewer-bu-totals@psl-demo.test')
        self.assertNotIn(ada.pk, {row['user_id'] for row in assignments})

    def test_each_line_project_holds_the_execution_rules_a_person_needs(self):
        from apps.policy.services import active_component
        for title, component in (('Lekki Retail \u00b7 loyalty app', 'OPS.factory_delivery_execution'),
                                 ('Yaba Learning \u00b7 classroom app', 'OPS.factory_archive_execution'),
                                 ('Yaba Learning \u00b7 classroom app', 'OPS.factory_hypercare_execution'),
                                 ('Sabi Market \u00b7 web store', 'OPS.factory_rfp_execution'),
                                 ('Kora Logistics \u00b7 fleet tracker', 'OPS.factory_reporting_execution'),
                                 ('Delta Foods \u00b7 ordering app', 'OPS.factory_reporting_execution'),
                                 ('Ajah Water \u00b7 metering app', 'OPS.factory_engagement_execution')):
            case = Case.objects.get(tenant='psl-demo', title=title)
            self.assertEqual(active_component(component, case).component, component, (title, component))

    def start(self, person, line, title, build, reference='CHECK-1'):
        client = self.client_for(person)
        case = Case.objects.get(tenant='psl-demo', title=title)
        source = f'/api/v1/projects/{case.pk}/intake-sources'
        fields = {}
        for field in client.get(source, {'line': line}).json()['fields']:
            fields[field] = client.get(source, {'line': line, 'field': field}).json()['items']
        body = {'line': line, 'case_id': str(case.pk), 'case_revision': case.revision, 'idempotency_key': 'seed-' + line.split('/')[0],
                'intake': build(case, {key: rows[0]['id'] for key, rows in fields.items() if rows}), 'background': False}
        if line not in ('finance-ledger/v1', 'pmo-change/v1'):  # the server derives these references
            body['reference'] = reference
        return client.post('/api/v1/work', body, content_type='application/json')

    @staticmethod
    def second_payroll(case, fields):
        from apps.finance.hrfinance_models import HRReadSnapshot
        from apps.workflows.factory_payroll import PayrollInput, PayrollRequest
        request = PayrollRequest.objects.get(case=case)
        return {'request_id': request.pk, 'inputs': {
            'hr_snapshot_id': HRReadSnapshot.objects.filter(contract__need__case=case).order_by('-pk').first().pk,
            'input_ids': list(PayrollInput.objects.filter(request=request).values_list('pk', flat=True))}}

    def test_hypercare_rules_carry_the_stability_values_surulere_runs_on(self):
        from apps.policy.models import RegisteredReference
        from apps.policy.services import active_component, reference_values
        surulere = Case.objects.get(tenant='psl-demo', title='Surulere Pay \u00b7 wallet app')
        expected = reference_values(active_component('D11.hypercare_criteria_ref', surulere))
        for title in ('Yaba Learning \u00b7 classroom app', 'Lekki Retail \u00b7 loyalty app'):
            case = Case.objects.get(tenant='psl-demo', title=title)
            self.assertEqual(reference_values(active_component('D11.hypercare_criteria_ref', case)), expected, title)

    def test_the_pmo_lead_holds_the_escalation_decision_on_oshodi_too(self):
        from apps.identity.team_models import StaffAssignment
        work = FactoryWork.objects.get(definition='pmo-escalation/v1', case__title='Oshodi Transit \u00b7 ticketing app')
        assignment = StaffAssignment.objects.get(work=work, factory_kind='escalation')
        self.assertEqual(assignment.membership.user.username, 'kemi.adebayo@psl-demo.test')

    def test_a_demo_person_can_start_each_second_source(self):
        # Mushin's closure is the exception: the seed starts it as the project's helper (see the Mushin test below).
        from apps.core.models import Evidence
        titles = {'ledger': 'PSL Finance \u00b7 ledger source check, November', 'ppe': 'PSL Finance \u00b7 fixed asset schedule, November',
                  'forecast': 'PSL Finance \u00b7 cash forecast, November', 'accounts': 'PSL Finance \u00b7 management accounts, November'}
        runs = [
            ('ada', 'finance-ledger/v1', titles['ledger'], lambda c, f: {'evidence_id': f['evidence_id'], 'predecessor_id': None}),
            ('ada', 'finance-ppe/v1', titles['ppe'], lambda c, f: {'register_id': f['register_id'], 'prior_id': None, 'ledger_id': f['ledger_id']}),
            ('ada', 'finance-accounts/v1', titles['accounts'], lambda c, f: {'source_id': f['source_id'], 'adjustment_ids': []}),
            ('ada', 'finance-schedules/v1', titles['ppe'], lambda c, f: {
                'kind': 'income', 'parent_id': f['parent_id'], 'evidence_id': f['evidence_id'], 'payload': None}),
            ('ada', 'pmo-finance/v1', 'Lagoon Health \u00b7 patient app', lambda c, f: {
                'mode': 'completion', 'coverage_id': f['coverage_id'], 'handoff_id': f['handoff_id']}),
            ('tunde', 'planning/v1', 'Agege Bank \u00b7 loyalty app', lambda c, f: {'packet_id': f['packet_id']}),
            ('ngozi', 'finance-payroll/v1', 'PSL HR \u00b7 payroll run, December', self.second_payroll),
            ('tunde', 'engagement/v1', 'Ajah Water \u00b7 metering app', lambda c, f: {
                'route': 'C', 'evidence_id': Evidence.objects.get(case=c, kind='product_input').pk, 'rfp_disposition': None}),
            ('tunde', 'pmo-emergency/v1', 'Ikorodu Gas \u00b7 meter app', lambda c, f: {
                'profile_id': f['profile_id'], 'inputs': {'template_id': f['inputs.template_id'], 'authorization_id': None,
                                                         'outcome_id': None, 'audience': 'client'}}),
        ]
        for person, line, title, build in runs:
            response = self.start(person, line, title, build, reference='CHECK-' + line.split('/')[0].upper())
            self.assertEqual(response.status_code, 200, (line, response.content))
            self.assertEqual(FactoryWork.objects.get(pk=response.json()['work_id']).actor.username.split('@')[0],
                             SIGN_IN[person], line)

    def test_the_pmo_lead_records_the_client_escalation_decision_on_lagoon(self):
        from apps.identity.team_models import StaffAssignment
        work = FactoryWork.objects.get(definition='pmo-escalation/v1', case__title='Lagoon Health \u00b7 patient app')
        assignment = StaffAssignment.objects.get(work=work, factory_kind='escalation')
        client = self.client_for('kemi')
        detail = client.get(f'/api/v1/role-work/{assignment.pk}').json()
        self.assertEqual(detail['review']['role'], 'PMO Lead')
        self.assertEqual(detail['review']['verdicts'], ['approve'])
        result = client.post(f'/api/v1/role-work/{assignment.pk}/decision', {
            'expected': detail['revision'], 'case_expected': detail['case_revision'], 'verdict': 'approve',
            'note': 'The PMO Lead approves this client escalation.', 'token': detail['review']['token']},
            content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content)

    def test_the_seed_reaches_the_escalation_decision_on_lagoon(self):
        from apps.core.management.commands._psl_demo_complete import escalation_decision
        from apps.identity.team_models import StaffAssignment
        from apps.pmo.escalations import current_profile
        from apps.pmo.models import EscalationProfile
        case = Case.objects.get(title='Lagoon Health \u00b7 patient app')
        profile = EscalationProfile.objects.filter(state__issue__case=case).order_by('-pk').first()
        self.assertEqual(current_profile(case, profile.pk).pk, profile.pk)
        work = FactoryWork.objects.get(definition='pmo-escalation/v1', case=case)
        self.assertTrue(StaffAssignment.objects.filter(work=work, factory_kind='escalation').exists())
        lines = []
        escalation_decision(lines.append)
        self.assertEqual(lines, [])

    def test_a_demo_seeded_earlier_gets_the_pm_agent_steps(self):
        from apps.core.management.commands._psl_demo_complete import admin, pm_agent_steps
        from apps.identity import intake
        from apps.identity.models import Grant
        kora = Case.objects.get(title='Kora Logistics \u00b7 fleet tracker')
        tunde = get_user_model().objects.get(username='tunde.bello@psl-demo.test')
        intake.change_access(admin(), kora.pk, tunde.pk, 'agent.meetings', False, 'Older demo without the agent step')
        lines = []
        pm_agent_steps(lines.append)
        self.assertEqual(lines, ['PM agent steps: 1 grants added'])
        self.assertTrue(Grant.objects.filter(case=kora, user=tunde, action='agent.meetings', active=True).exists())
        pm_agent_steps(lines.append)
        self.assertEqual(lines[-1], 'PM agent steps: 0 grants added')

    def test_the_finance_lines_hold_demo_values_and_a_second_run_adds_nothing(self):
        import json
        from apps.core.management.commands import _psl_demo_finance_values as values
        from apps.core.management.commands._psl_demo_complete import active_value, admin
        from apps.core.models import Evidence
        from apps.finance import billing
        from apps.finance.models import BillingCoverage, Handoff
        from apps.identity.models import Grant
        from apps.workflows.factory_definitions import DEFINITIONS
        lagoon = Case.objects.get(tenant='psl-demo', title=values.LAGOON)
        cover = BillingCoverage.objects.filter(case=lagoon).order_by('-version').first()
        go_live = Handoff.objects.get(case=lagoon, milestone__name='Go-live')
        # The completion invoice is prepared from the Go-live handoff: a known gross amount, no unknown, no held rule.
        prepared = billing.prepare(admin(), lagoon.pk, cover.pk, 'completion', None, go_live.pk, lagoon.revision)
        self.assertEqual((prepared.result['status'], prepared.result['total'], prepared.result['findings']),
                         ('prepared', '2750000.00', []), prepared.result)
        self.assertEqual(prepared.result['amount_basis'], 'gross_including_tax')
        # The accounting and forecast rules are active where the lines are offered (the rules' nominees hold their grants).
        for title in ('PSL Finance \u00b7 fixed asset schedule, November', 'PSL Finance \u00b7 income schedule'):
            case = Case.objects.get(tenant='psl-demo', title=title)
            self.assertIsNotNone(active_value(DEFINITIONS['finance-accounts/v1']['component'], case), title)
        for title in ('Lagoon Health \u00b7 patient app', 'PSL Finance \u00b7 management accounts, November'):
            case = Case.objects.get(tenant='psl-demo', title=title)
            self.assertIsNotNone(active_value(DEFINITIONS['finance-forecast/v1']['component'], case), title)
        # The income-schedule detail is structured data the line reads as it is, marked as demo data.
        case = Case.objects.get(tenant='psl-demo', title='PSL Finance \u00b7 fixed asset schedule, November')
        detail = Evidence.objects.get(case=case, source=values.SCHEDULE_SOURCE)
        self.assertEqual(sorted(row['key'] for row in json.loads(detail.body)['rows']), ['consulting-income', 'support-income'])
        # A second run adds nothing, and a workspace outside the demo is never touched.
        outside = Case.objects.create(tenant='other-company', title=values.LAGOON, kind='project')
        counts = lambda: (Evidence.objects.count(), Grant.objects.count(), BillingCoverage.objects.count())
        before, lines = counts(), []
        values.finance_values(lines.append)
        self.assertEqual(counts(), before)
        self.assertEqual(lines[-1], 'finance values: 0 income schedule details (synthetic demo data)')
        self.assertFalse(BillingCoverage.objects.filter(case=outside).exists())

    def run_line(self, person, line, title, build, reference):
        from apps.workflows import factory
        response = self.start(person, line, title, build, reference=reference)
        self.assertEqual(response.status_code, 200, (line, response.content))
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        return work

    def test_ada_runs_the_management_accounts_to_the_finance_review(self):
        from apps.workflows.models import HumanTask
        work = self.run_line('ada', 'finance-accounts/v1', 'PSL Finance \u00b7 management accounts, November',
                             lambda c, f: {'source_id': f['source_id'], 'adjustment_ids': []}, 'CHECK-ACCOUNTS-LEAD')
        self.assertNotIn('agent work on finance', work.finding or '')
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertTrue(HumanTask.objects.filter(case=work.case, kind='factory_accounting_review', status='open',
                                                 context__work=work.pk).exists())

    def test_lekki_hypercare_reaches_a_verified_stability_assessment(self):
        work = self.run_line('tunde', 'delivery-hypercare/v1', 'Lekki Retail \u00b7 loyalty app',
                             lambda c, f: {'dossier_id': f['dossier_id']}, 'CHECK-HYPERCARE')
        self.assertEqual(work.status, 'verified', work.finding)

    def test_lekki_go_live_waits_for_the_document_review_and_names_its_project_manager(self):
        work = self.run_line('tunde', 'delivery-go-live/v1', 'Lekki Retail \u00b7 loyalty app', lambda c, f: {
            'dossier_id': f['dossier_id'], 'inputs': {key: f['inputs.' + key] for key in (
                'template_id', 'checklist', 'incident_reporting', 'rollback')}}, 'CHECK-GOLIVE')
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertIn('document review', work.finding)
        step = self.client_for('tunde').get(f'/api/v1/work/{work.pk}/staff-records').json()['steps'][0]
        self.assertIsNone(step['held_reason'])
        self.assertEqual(step['recorders'], ['Tunde Bello'])

    def test_lagoon_change_waits_for_the_assessments(self):
        work = self.run_line('tunde', 'pmo-change/v1', 'Lagoon Health \u00b7 patient app', lambda c, f: {
            'mode': 'add', 'module_type': 'core', 'name': 'Reminders', 'description': 'Patients get appointment reminders.',
            'reason': 'The client asked for it on a call.', 'requested_by': 'Client'}, 'CHECK-CHANGE')
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertIn('assessments required', work.finding)

    def test_kora_commercial_no_longer_stops_on_stale_requirements(self):
        from apps.workflows import factory
        work = FactoryWork.objects.get(definition='commercial/v1', case__title='Kora Logistics \u00b7 fleet tracker')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertNotIn('stale', work.finding)
        self.assertNotIn('missing', work.finding)

    def test_the_weekly_report_for_last_week_drafts_and_waits_for_the_pmo_lead(self):
        from datetime import timedelta
        from django.utils import timezone
        client = self.client_for('tunde')
        kora = Case.objects.get(title='Kora Logistics \u00b7 fleet tracker')
        options = client.get(f'/api/v1/projects/{kora.pk}/weekly-report-intake').json()
        start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        start -= timedelta(days=start.weekday() + 7)
        window = {'start_at': start.isoformat(), 'end_at': (start + timedelta(days=7, seconds=-1)).isoformat()}
        work = self.run_line('tunde', 'pmo-weekly-report/v1', kora.title, lambda c, f: {'inputs': {
            'template_id': options['templates'][0]['id'], 'content_id': options['narratives'][0]['id'], **window}},
            'CHECK-WEEKLY')
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertIn('PMO Lead review', work.finding)

    def test_emergency_rules_are_in_place_and_the_incident_lead_decision_is_open_to_the_pm(self):
        from apps.core.management.commands._psl_demo_complete import active_value
        for title in ('Apapa Freight \u00b7 customs portal', 'Delta Foods \u00b7 ordering app', 'Kora Logistics \u00b7 fleet tracker',
                      'Lagoon Health \u00b7 patient app', 'Sabi Market \u00b7 web store'):
            case = Case.objects.get(tenant='psl-demo', title=title)
            self.assertIsNotNone(active_value('OPS.factory_emergency_execution', case), title)
        work = self.run_line('tunde', 'pmo-emergency/v1', 'Ikorodu Gas \u00b7 meter app', lambda c, f: {
            'profile_id': f['profile_id'], 'inputs': {'template_id': f['inputs.template_id'], 'authorization_id': None,
                                                     'outcome_id': None, 'audience': 'internal'}}, 'CHECK-EMERGENCY')
        self.assertEqual(work.status, 'waiting', work.finding)
        panel = self.client_for('tunde').get(f'/api/v1/work/{work.pk}/emergency').json()
        self.assertIn('Incident Lead', panel['finding'])
        self.assertIn({'role': 'Incident Lead', 'authority_role': 'Engineering Lead', 'verdicts': ['approve']},
                      panel['options'])

    def test_support_reply_recorders_and_evidence_age_are_set_on_the_delivery_projects(self):
        from apps.core.management.commands._psl_demo_complete import active_value
        from apps.policy.handover_reply_validators import COMPONENT
        for title in ('Yaba Learning \u00b7 classroom app', 'Mushin Bank \u00b7 mobile app', 'Lekki Retail \u00b7 loyalty app'):
            case = Case.objects.get(tenant='psl-demo', title=title)
            rule = active_value(COMPONENT, case)
            self.assertEqual(rule['recorder_roles'], ['PM'], title)
            self.assertIn('whatsapp', rule['channels'], title)
        lekki = Case.objects.get(title='Lekki Retail \u00b7 loyalty app')
        self.assertGreaterEqual(active_value('OPS.factory_hypercare_execution', lekki)['max_age_seconds'], 30 * 24 * 3600)

    def test_a_second_run_of_the_pmo_values_adds_nothing(self):
        from apps.core.management.commands._psl_demo_pmo_values import pmo_values
        lines = []
        pmo_values(lines.append)
        self.assertTrue(lines)
        for line in lines:
            self.assertRegex(line, r'^PMO demo values: (0 |.* set on 0 )', line)

    def test_a_second_run_adds_nothing(self):
        before = (Case.objects.count(), FactoryWork.objects.count(), get_user_model().objects.count())
        call_command('seed_demo_lines', stdout=StringIO())
        self.assertEqual((Case.objects.count(), FactoryWork.objects.count(), get_user_model().objects.count()), before)

    def test_mushin_handover_and_closure_wait_on_a_person_instead_of_a_missing_role(self):
        """Synthetic demo data (D-216): the helper account that holds Mushin's PM role starts both lines."""
        from apps.core.factory_api.work import observed_work, state
        case = Case.objects.get(tenant='psl-demo', title='Mushin Bank · mobile app')
        works = {work.definition: work for work in FactoryWork.objects.filter(case=case)}
        # 2 Dec 2026: Tunde is a PMO member and Mushin does not name him PM, so the PMO Lead opens both.
        for line, person in (('delivery-handover/v1', 'kemi'), ('delivery-closure/v1', 'kemi')):
            work = works[line]
            self.assertTrue(work.actor.username.startswith('closure-report-builder-'), line)
            self.assertEqual(work.status, 'waiting', line)
            _, row, _ = observed_work(get_user_model().objects.get(username=SIGN_IN[person] + '@psl-demo.test'),
                                      work.pk)
            self.assertEqual(state(work, row), 'waiting', line)
            self.assertNotIn('Human role is not assigned', row.get('blocker') or '', line)
            self.assertTrue(row.get('next_action'), line)
            self.assertEqual(self.client_for('tunde').get(f'/api/v1/work/{work.pk}').status_code, 404, line)

    def test_a_second_mushin_top_up_starts_nothing(self):
        from apps.core.management.commands._psl_demo_mushin import mushin_lines
        before = FactoryWork.objects.count()
        lines = []
        mushin_lines(lines.append)
        self.assertEqual(lines, ['mushin lines: started nothing'])
        self.assertEqual(FactoryWork.objects.count(), before)

    # -- 2 Dec 2026 stop values (Synthetic demo data, D-216; _psl_demo_stop_values.py) --------------------------------

    def test_a_second_stop_values_run_adds_nothing(self):
        from apps.core.management.commands._psl_demo_stop_values import stop_values
        from apps.finance.models import PayrollInput
        from apps.identity.models import Grant
        from apps.pmo.approval_models import ApprovalObservation
        from apps.policy.models import Configuration

        def counts():
            return [model.objects.count() for model in (Configuration, Grant, PayrollInput, ApprovalObservation,
                                                        get_user_model())]

        before = counts()
        stop_values(lambda text: None)
        self.assertEqual(counts(), before)

    def test_demo_rules_accept_month_old_evidence_on_demo_projects_only(self):
        from apps.core.management.commands._psl_demo_complete import active_value
        from apps.core.management.commands._psl_demo_pmo_values import DEMO_MAX_AGE, reissue
        from apps.core.management.commands._psl_demo_stop_values import stop_values
        from apps.policy.models import Configuration
        agege = Case.objects.get(tenant='psl-demo', title='Agege Bank · loyalty app')
        reissue(agege, 'planning/v1', max_age_seconds=86400)
        latest = Configuration.objects.order_by('-pk').values_list('pk', flat=True).first()
        lines = []
        stop_values(lines.append)
        self.assertEqual(active_value('OPS.factory_planning_execution', agege)['max_age_seconds'], DEMO_MAX_AGE)
        made = Configuration.objects.filter(pk__gt=latest)
        self.assertTrue(made.exists())
        self.assertEqual(set(made.values_list('case__tenant', flat=True)), {'psl-demo'})
        self.assertTrue(all('Synthetic demo data (D-216)' in line for line in lines if line.startswith('stop values: ')
                            and ' kept: ' not in line), lines)

    def test_kora_leadership_report_verifies_and_never_reads_the_payroll_or_bu_projects(self):
        """The demo's leadership rules on Kora. A report from current information leaves out the payroll and BU totals
        projects (3 Dec 2026, workflows 0111), so the automated accounts, which hold no grant there, publish it."""
        from apps.documents.models import Template
        from apps.workflows import factory
        kora = Case.objects.get(tenant='psl-demo', title='Kora Logistics · fleet tracker')
        template = Template.objects.get(case=kora, name='Internal Tuesday leadership report (test template)')
        response = self.start('kemi', 'pmo-leadership-report/v1', kora.title, lambda c, f: {
            'inputs': {'template_id': template.pk, 'kind': 'internal_tuesday', 'audience': 'internal'}})
        self.assertEqual(response.status_code, 200, response.content)
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual((work.status, work.finding), ('verified', ''))
        from apps.pmo.models import MinutesReportBinding
        from apps.workflows import factory_leadership
        manifest = MinutesReportBinding.objects.get(version=factory_leadership.document(work)).manifest
        covered = {member['case'] for member in manifest['project_scope']['projects']}
        for prefix in ('psl-demo-leadership-preparer-', 'psl-demo-leadership-inbox-'):
            account = get_user_model().objects.get(username=prefix + kora.pk.hex[:8])
            self.assertFalse(account.has_usable_password(), account.username)
            self.assertIn('D-216', account.first_name)
        # Private pay and BU data stay out of leadership reports: the automated accounts hold nothing on those projects.
        from apps.core.management.commands._psl_demo_stop_values import private_project
        from apps.identity.models import Grant
        private = [case for case in Case.objects.filter(tenant='psl-demo') if private_project(case)]
        self.assertTrue(any(case.title.startswith('PSL HR') for case in private), private)
        self.assertTrue(any('business unit totals' in case.title for case in private), private)
        from django.db.models import Q
        automated = get_user_model().objects.filter(Q(username__startswith='psl-demo-leadership-')
                                                    | Q(username__startswith='preparer-leadership'))
        self.assertFalse(Grant.objects.filter(case__in=private, user__in=automated).exists())
        self.assertTrue(covered)
        self.assertFalse(covered & {str(case.pk) for case in private}, 'a leadership report covered a private project')

    def test_december_payroll_exports_are_supplied_again_by_their_owner_only(self):
        from datetime import timedelta
        from unittest.mock import patch
        from apps.core.management.commands import _psl_demo_stop_values as stop
        from apps.finance import payroll
        from apps.finance.models import PayrollInput
        december = Case.objects.get(tenant='psl-demo', title='PSL HR · payroll run, December')
        others = list(PayrollInput.objects.exclude(request__case=december).order_by('pk').values_list('pk', 'version'))
        old = {row.provider: row for row in PayrollInput.objects.filter(request__case=december).order_by('version')}
        with patch.object(stop, 'RENEW_AFTER', timedelta(seconds=-1)):
            stop.december_payroll(lambda text: None)
        for provider, previous in old.items():
            fresh = PayrollInput.objects.filter(request__case=december, provider=provider).order_by('-version').first()
            self.assertEqual(fresh.version, previous.version + 1)
            self.assertEqual(fresh.actor_id, previous.actor_id)
            self.assertEqual(fresh.payload['rows'], previous.payload['rows'])
            payroll.input_current(fresh)
        self.assertEqual(list(PayrollInput.objects.exclude(request__case=december).order_by('pk')
                              .values_list('pk', 'version')), others)

    # -- 3 Dec 2026 design engineer decisions (5 Dec: PM, PMO Lead, Finance, then CEO; staff-recorded steps) ---------------

    def post(self, person, url, body):
        return self.client_for(person).post(url, body, content_type='application/json')

    def test_kora_commercial_is_approved_by_tunde_kemi_ada_then_folake_through_the_api(self):
        from apps.pmo.models import CommercialDecision
        from apps.workflows import factory
        work = FactoryWork.objects.get(definition='commercial/v1', case__title='Kora Logistics · fleet tracker')
        factory.run_until_wait(work.pk)
        url = f'/api/v1/work/{work.pk}/commercial-decisions'

        def turn(person, role, expected=201):
            read = self.client_for(person).get(url).json()
            response = self.post(person, url, {'action': 'decide', 'expected_revision': read['expected_revision'],
                                               'case_revision': read['case_revision'], 'role': role, 'verdict': 'approve',
                                               'note': f'{role} approves the exact Kora costing'})
            self.assertEqual(response.status_code, expected, (person, role, response.content))
            return read

        read = self.client_for('tunde').get(url).json()
        self.assertEqual([row['role'] for row in read['approvals']], ['PM', 'PMO Lead', 'Finance', 'CEO'])
        pending = [row['role'] for row in read['approvals'] if row['status'] != 'approved']
        if 'PM' in pending:
            turn('tunde', 'PM')
        # The CEO approves last; the PM is not the PMO Lead.
        self.assertFalse(any(row['can_decide'] for row in self.client_for('folake').get(url).json()['approvals']))
        turn('folake', 'CEO', expected=403)
        turn('tunde', 'PMO Lead', expected=403)
        read = turn('kemi', 'PMO Lead')
        self.assertEqual([row['status'] for row in read['approvals']], ['approved', 'waiting', 'not_yet', 'not_yet'])
        # 5 Dec 2026: Finance (Ada, the Finance Lead) approves before the CEO.
        turn('folake', 'CEO', expected=403)
        read = turn('ada', 'Finance')
        self.assertEqual([row['status'] for row in read['approvals']], ['approved', 'approved', 'waiting', 'not_yet'])
        turn('folake', 'CEO')
        revision = CommercialDecision.objects.filter(revision__dossier__case=work.case).order_by('-pk').first().revision
        self.assertEqual([(row.role, row.actor.username.split('@')[0]) for row in revision.decisions.order_by('pk')],
                         [('PM', 'tunde.bello'), ('PMO Lead', 'kemi.adebayo'), ('Finance', 'ada.okafor'),
                          ('CEO', 'folake.bello')])
        factory.run_until_wait(work.pk)
        read = self.client_for('kemi').get(url).json()
        self.assertTrue(read['can_review_document'], read)
        response = self.post('kemi', url, {'action': 'review_document', 'expected_revision': read['expected_revision'],
                                           'case_revision': read['case_revision'], 'version_id': read['document_version_id'],
                                           'verdict': 'approve', 'note': 'The PMO Lead reviewed the exact SOW'})
        self.assertEqual(response.status_code, 201, response.content)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual((work.status, work.finding), ('verified', ''))

    def record_staff_step(self, person, work, step, reported_by, proof):
        from django.utils import timezone
        url = f'/api/v1/work/{work.pk}/staff-records'
        read = self.client_for(person).get(url).json()
        action = step['action']
        field = {'record_department_decision': 'request_id', 'record_leadership_review': 'version_id'}[action]
        return self.post(person, url, {
            'action': action, 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
            field: step['subject_id'], 'verdict': 'approve', 'reported_by': reported_by,
            'reported_at': timezone.now().isoformat(), 'received_via': 'email',
            'evidence_id': proof, 'note': f'{step["for_role"]} decision as reported by email.'})

    def test_tunde_records_the_agege_planning_owners_decisions_and_planning_verifies(self):
        from apps.core.services import add_evidence
        from apps.workflows import factory
        work = self.run_line('tunde', 'planning/v1', 'Agege Bank · loyalty app', lambda c, f: {'packet_id': f['packet_id']},
                             'CHECK-PLANNING-OWNERS')
        self.assertIn('Current department-owned source observation required', work.finding)
        url = f'/api/v1/work/{work.pk}/staff-records'
        steps = self.client_for('tunde').get(url).json()['steps']
        self.assertEqual({step['for_role'] for step in steps}, {'Product Owner', 'Engineering Lead'})
        self.assertTrue(all(step['can_record'] for step in steps))
        self.assertFalse(any(step['can_record'] for step in self.client_for('kemi').get(url).json()['steps']))
        tunde = get_user_model().objects.get(username='tunde.bello@psl-demo.test')
        for step, name in zip(steps, ('Bola Ade', 'Femi Okon')):
            proof = add_evidence(tunde, work.case_id, 'client_feedback', f'Email from the {step["for_role"]}', 'staff-record-proof')
            response = self.record_staff_step('tunde', work, step, name, proof.pk)
            self.assertEqual(response.status_code, 201, response.content)
        records = self.client_for('tunde').get(url).json()['records']
        self.assertEqual({row['label'] for row in records},
                         {'Recorded by Tunde Bello for Product Owner', 'Recorded by Tunde Bello for Engineering Lead'})
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual((work.status, work.finding), ('verified', ''))

    def test_kemi_records_the_psl_leadership_monthly_review_and_it_publishes(self):
        from apps.workflows import factory
        work = FactoryWork.objects.get(definition='pmo-leadership-report/v1', case__title='PSL leadership · monthly report')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting', work.finding)
        url = f'/api/v1/work/{work.pk}/staff-records'
        read = self.client_for('kemi').get(url).json()
        [step] = read['steps']
        self.assertEqual((step['for_role'], step['can_record'], step['action']), ('PMO Lead', True, 'record_leadership_review'))
        response = self.record_staff_step('kemi', work, step, 'PSL leadership team', read['proofs'][0]['id'])
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.client_for('kemi').get(url).json()['records'][0]['label'],
                         'Recorded by Kemi Adebayo for PMO Lead')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual((work.status, work.finding), ('verified', ''))

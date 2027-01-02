"""Connected forecast tests against the actual accepted predecessor migration graph."""
from tests import current_factory_checks as factory_api
import json
from pathlib import Path
from unittest.mock import patch
from django.test import TestCase
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import connection, DatabaseError, transaction
from django.utils import timezone
from adapters.publications import InternalPublicationAdapter
from apps.core import briefings
from apps.core.models import Case
from apps.workflows import factory, factory_forecast as service
from apps.workflows.factory_forecast_sources import PROTOCOL
from apps.workflows.models import FactoryWork
from apps.finance.models import ForecastActual, ForecastReview, ForecastActualVerification, ForecastMatch
from apps.documents.models import Publication, PublicationJob, PublicationReceipt
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from tests.forecast_helpers import fixture,scenario,publication,review,actual,released
from tests.billing_helpers import evidence
from tests.helpers import check_investigation_progress, rev


class PublicationTimeoutBeforeAcceptance(InternalPublicationAdapter):
    def deliver(self, job_id, fence):
        raise TimeoutError('Synthetic missing transport response without accepted delivery')


class ForecastFactoryTests(TestCase):
    def setUp(self):
        self.actor,self.case,self.method=fixture()
        self.scenario=scenario(self.actor,self.case)
        self.template,self.reader=publication(self.actor,self.case)
        p=self.scenario.payload
        self.selected={'protocol':PROTOCOL,'scenario_id':self.scenario.pk,'as_of':p['as_of'],'months':p['months'],'source_ids':sorted({self.scenario.evidence_id}|{i['evidence_id'] for i in p['items']+p['openings']}),'template_id':self.template.pk,'audience':'management'}
        proof=evidence(self.actor,self.case,'policy_decision','Synthetic scoped forecast factory preparation and delivery')
        value=json.loads(Path('fixtures/factory-forecast.json').read_text());value.pop('classification');value.update(preparer_id=self.actor.pk,executor_id=self.actor.pk)
        self.profile=draft_operator_policy(self.actor,self.case.pk,'OPS.factory_forecast_execution',value,proof.pk,timezone.now())
        transition(self.actor,self.profile.pk,'validated');transition(self.actor,self.profile.pk,'active')

    def start(self):
        self.work=service.start(self.actor,self.case.pk,'FORECAST-1',self.selected,'Reviewed cash forecast',rev(self.case))
        return self.work

    def advance(self):
        factory.run_until_wait(self.work.pk);self.work.refresh_from_db();return self.work

    def test_api_intake_picker_requires_current_scenario_source_grant(self):
        self.client.force_login(self.actor)
        url = f'/api/v1/projects/{self.case.pk}/intake-sources'
        query = {'line': 'finance-forecast/v1', 'field': 'value.scenario_id'}
        current = self.client.get(url, query).json()
        self.assertEqual([row['id'] for row in current['items']], [self.scenario.pk])
        selection_url = f'/api/v1/projects/{self.case.pk}/forecast-scenarios/{self.scenario.pk}/intake'
        exact = self.client.get(selection_url).json()
        self.assertEqual(exact['source_ids'], self.selected['source_ids'])
        self.assertEqual(exact['months'], self.selected['months'])
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.forecast.capture').update(active=False)
        self.assertEqual(self.client.get(url, query).json()['items'], [])
        self.assertEqual(self.client.get(selection_url).status_code, 403)

    def test_actual_and_match_choices_are_case_and_action_scoped(self):
        from tests.helpers import setup_case
        self.start()
        self.client.force_login(self.actor)
        url = f'/api/v1/work/{self.work.pk}'
        other, case = setup_case(username='other-forecast')
        evidence(other, case, 'forecast_actual', 'Other case')
        actual = evidence(self.actor, self.case, 'forecast_actual', 'Private statement')
        match = evidence(self.actor, self.case, 'forecast_match', 'Private match')
        evidence(self.actor, self.case, 'forecast_actual_verification', 'Private verification')

        def choices():
            response = self.client.get(f'{url}/forecast')
            self.assertEqual(response.status_code, 200, response.content)
            return response.json()['evidence_choices']

        both = choices()
        for key, proof in [('actual', actual), ('match', match)]:
            self.assertEqual([row['id'] for row in both[key]], [proof.pk])
            self.assertEqual(set(both[key][0]), {'id', 'label'})
            self.assertNotIn('Private', both[key][0]['label'])
        history = self.client.get(f'{url}/history', {'kind': 'evidence'}).json()
        self.assertTrue({actual.pk, match.pk}.isdisjoint(row.get('evidence_id') for row in history['items']))
        grants = Grant.objects.filter(case=self.case, user=self.actor)
        for key in ('actual', 'match'):
            grant = grants.filter(action=f'finance.forecast.{key}')
            grant.update(active=False)
            self.assertEqual(choices(), {**both, key: []})
            grant.update(active=True)
        grants.filter(action='finance.read').update(active=False)
        self.assertEqual(self.client.get(f'{url}/forecast').status_code, 404)

    def test_a_finished_forecast_closes_its_month_although_the_monthly_page_never_started_it(self):
        self.start()
        self.advance()
        month = self.selected['months'][0]
        with patch.object(briefings, 'CLOSE_REPORTS', ('forecast',)), \
                patch.object(briefings.revenue, 'finance_cases', return_value=Case.objects.filter(pk=self.case.pk)):
            self.assertFalse(briefings._month_closed(self.actor, month, include_synthetic=True))
            review(self.actor, self.case, service.calculation(self.work, self.actor))
            self.advance()
            self.assertEqual(self.work.status, 'verified', self.work.finding)
            self.assertTrue(briefings._month_closed(self.actor, month, include_synthetic=True))

    def approve_again_through_another_work(self, change):
        """The sent forecast's calculation, and the one the group work shows after `change` and an approval through that work."""
        self.start()
        self.advance()
        old = service.calculation(self.work, self.actor)
        review(self.actor, self.case, old)
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        group = service.start(self.actor, self.case.pk, 'GROUP-1', dict(self.selected, audience='group', template_id=None),
                              'Sample group version', rev(self.case))
        factory.run_until_wait(group.pk)
        change()
        group.refresh_from_db()
        service.human_action(self.actor, group.pk, group.revision, rev(self.case), self.scenario.pk, 'review',
                             {'run': old, 'role': 'Finance', 'verdict': 'approve', 'reason': 'Approved again for the group'})
        group.refresh_from_db()
        return old, service.calculation(group, self.actor)

    def assert_sent_forecast_stays(self, run):
        sent = service.projection(self.actor, FactoryWork.objects.get(pk=self.work.pk))
        self.assertEqual((sent['run'].pk, sent['status']['stage'], sent['readiness_changed']), (run.pk, 'complete', False), sent)

    def test_approving_again_through_another_work_leaves_the_sent_forecast_as_it_is(self):
        from apps.finance import forecast
        from apps.policy.services import resolve, reference_values
        from tests.billing_helpers import policy

        def change():
            method = resolve(forecast.METHOD, self.case).configuration
            policy(self.actor, self.case, forecast.METHOD, reference_values(method)[0])

        old, again = self.approve_again_through_another_work(change)
        self.assertNotEqual(again.pk, old.pk)
        self.assert_sent_forecast_stays(old)

    def test_the_same_calculation_approved_again_through_another_work_leaves_the_sent_forecast_as_it_is(self):
        from apps.finance.forecast import latest_review
        from apps.policy.services import reference_values, register_reference, resolve
        from tests.billing_helpers import policy
        from tests.helpers import activate

        def change():
            proof = evidence(self.actor, self.case, 'policy_decision', 'Synthetic role saved again')
            role = register_reference(self.actor, self.case.pk, 'forecast:finance-role-again', 'schema:psl/role-assignment/v1',
                                      {'role': 'Finance', 'user_id': self.actor.pk}, proof.pk)
            activate(self.actor, self.case, 'D05.role_principal_assignments', [role.ref], proof)

        old, again = self.approve_again_through_another_work(change)
        self.assertEqual(again.pk, old.pk)
        self.assertNotEqual(latest_review(old).pk, service.document(self.work).snapshot['output_review'])
        self.assert_sent_forecast_stays(old)
        with self.assertRaises(ValidationError):  # the work's own verification stays strict
            service.verify(self.work, self.actor)
        # What the version says about who may see it is still compared.
        audience = resolve('D10.audience_projection_rules', self.case).configuration
        policy(self.actor, self.case, 'D10.audience_projection_rules', reference_values(audience)[0])
        self.assertTrue(service.projection(self.actor, FactoryWork.objects.get(pk=self.work.pk))['readiness_changed'])

    def test_api_forecast_approval_actual_match_and_original_receipt(self):
        self.start()
        self.advance()
        proof = evidence(self.actor, self.case, 'forecast_review', 'Human review of the exact test forecast.')
        self.client.force_login(self.actor)
        url = f'/api/v1/work/{self.work.pk}/forecast'

        def read():
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, response.content)
            return response.json()

        def post(action, **values):
            state = read()
            fields = {key: state[key] for key in ('expected_revision', 'case_revision', 'scenario_id')}
            return self.client.post(url, {**fields, 'action': action, **values}, content_type='application/json')

        state = read()
        self.assertEqual(state['stage'], 'review')
        self.assertIn('Finance', state['review_roles'])
        self.assertEqual(state['decisions'], {v: ['Finance'] for v in ('approve', 'return', 'reject')})
        self.assertEqual(state['result']['items'][0]['key'], 'receipt-1')
        decision = post('review', run_id=state['run_id'], role='Finance', verdict='approve', evidence_id=proof.pk,
                        reason='The exact configured reviewer checked the synthetic forecast.')
        self.assertEqual(decision.status_code, 201, decision.content)
        released(self.actor, self.case, service.calculation(self.work, self.actor))
        self.advance()
        state = read()
        original = PublicationReceipt.objects.get(publication__factory_work=self.work)
        self.assertEqual(state['stage'], 'complete')
        self.assertEqual(state['jobs'][0]['receipt_ids'], [original.pk])

        cash_data = {'entity': 'synthetic-company', 'account': 'account-1', 'currency': 'NGN', 'basis': 'gross_cash',
                     'source': 'supplied-source', 'transaction': 'TEST-ACTUAL-API', 'direction': 'inflow',
                     'amount': '15', 'occurred_on': timezone.localdate().isoformat()}
        source = evidence(self.actor, self.case, 'forecast_actual', json.dumps(cash_data))
        self.assertEqual(read()['evidence_choices']['actual'][0]['id'], source.pk)
        captured = post('actual', evidence_id=source.pk, lot_id=None)
        self.assertEqual(captured.status_code, 201, captured.content)
        actual_id = captured.json()['record_id']
        month_url = f"{url}/actuals/{self.scenario.payload['months'][0]}"
        current = self.client.get(month_url)
        self.assertEqual(current.status_code, 200, current.content)
        self.assertEqual(current.json()['actuals'][0]['id'], actual_id)
        self.assertFalse(current.json()['actuals'][0]['verified'])
        fields = {key: current.json()[key] for key in ('expected_revision', 'case_revision')}
        noted = self.client.post(month_url, {**fields, 'item_key': 'receipt-1', 'actual_id': actual_id,
                                            'reason': 'Waiting for verification before matching.'},
                                 content_type='application/json')
        self.assertEqual(noted.status_code, 201, noted.content)
        verification = evidence(self.actor, self.case, 'forecast_actual_verification', json.dumps(cash_data))
        verified = post('verify', actual_id=actual_id, role='Finance', evidence_id=verification.pk)
        self.assertEqual(verified.status_code, 201, verified.content)
        matching = evidence(self.actor, self.case, 'forecast_match', 'Synthetic exact actual reconciliation.')
        self.assertEqual(read()['evidence_choices']['match'][0]['id'], matching.pk)
        matched = post('match', item_key='receipt-1', actual_id=actual_id, amount='15', operation_key='TEST-MATCH-API',
                       evidence_id=matching.pk)
        self.assertEqual(matched.status_code, 201, matched.content)
        current = self.client.get(month_url).json()
        self.assertEqual(current['rows'][0]['status'], 'Part matched')
        self.assertEqual(current['rows'][0]['notes'][0]['actual_id'], actual_id)
        self.assertEqual(current['history'][0]['id'], matched.json()['record_id'])
        original.refresh_from_db()
        self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(), 1)

    def test_complete_native_review_and_aggregate_receipt_chain(self):
        from apps.workflows.factory_views import presentation
        self.start()
        check_investigation_progress(self, self.actor, self.work, 'Investigating the selected cash forecast sources.')
        self.advance()
        r=service.calculation(self.work,self.actor)
        self.assertIsNotNone(r,self.work.finding)
        self.assertEqual(service.report(self.work,self.actor)['stage'],'review',self.work.finding)
        self.assertEqual(presentation(self.actor, self.work, queue=True)['state'], 'Awaiting native forecast review')
        self.client.force_login(self.actor)
        shown = self.client.get(f'/api/v1/work/{self.work.pk}').json()
        self.assertEqual(shown['status_label'], 'Waiting for the forecast review')
        self.assertNotRegex(' '.join([shown['status_label'], shown['next_step'], shown['blocker']]), r'(?i)\b(native|exact|evidence|readiness)\b')
        self.assertFalse(ForecastReview.objects.exists())
        review(self.actor,self.case,r)
        self.advance()
        self.assertEqual(self.work.status,'verified',self.work.finding)
        result=service.verify(self.work,self.actor)
        self.assertFalse(result['execution_authorized']);self.assertFalse(result['cash_mutated'])
        self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(),1)
        self.assertFalse(ForecastActualVerification.objects.exists());self.assertFalse(ForecastMatch.objects.exists())
        payload=json.dumps(PublicationReceipt.objects.get(publication__factory_work=self.work).payload)
        self.assertNotIn('account-1',payload);self.assertNotIn('expected-1',payload)

    def test_intake_idempotency_and_database_terminal_guard(self):
        self.start()
        self.assertEqual(service.start(self.actor,self.case.pk,'OTHER',self.selected,'Same native forecast').pk,self.work.pk)
        with self.assertRaises(ValidationError):service.start(self.actor,self.case.pk,'FORECAST-1',self.selected,'Changed intent')
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')

    def test_native_actual_change_recalculates_without_verification_or_match(self):
        self.start();self.advance();old=service.calculation(self.work,self.actor)
        value={'entity':'synthetic-company','account':'account-1','currency':'NGN','basis':'gross_cash',
               'source':'supplied-source','transaction':'TEST-ACTUAL','direction':'inflow',
               'amount':'15','occurred_on':timezone.localdate().isoformat()}
        proof=evidence(self.actor,self.case,'forecast_actual',json.dumps(value))
        self.client.force_login(self.actor)
        factory_api.send(self, f'work/{self.work.pk}/forecast', {
            **factory_api.versions(self.work), 'action': 'actual', 'scenario_id': self.scenario.pk,
            'evidence_id': proof.pk, 'lot_id': None,
        }, status=201)
        a=ForecastActual.objects.get(case=self.case,evidence=proof)
        self.advance();self.assertEqual(service.calculation(self.work,self.actor).pk,old.pk)
        self.assertEqual(service.report(self.work,self.actor)['stage'],'rework')
        service.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,'Explicitly recalculate after native actual inventory changed')
        self.advance();new=service.calculation(self.work,self.actor)
        self.assertNotEqual(new.pk,old.pk)
        self.assertIn(a.pk,[x[0] for x in new.manifest['actuals']])
        self.assertFalse(ForecastActualVerification.objects.exists());self.assertFalse(ForecastMatch.objects.exists())
        self.assertEqual(self.work.source_head.body,json.dumps(self.selected,sort_keys=True))

    def test_revoked_native_source_authority_stops_work(self):
        self.start();Grant.objects.filter(case=self.case,user=self.actor,action='finance.forecast.capture').update(active=False)
        with self.assertRaises(PermissionDenied):service.source(self.work,self.actor)
        self.advance();self.assertNotEqual(self.work.status,'verified');self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())

    def test_new_scenario_requires_explicit_source_owned_selection(self):
        self.start();self.advance();spent=self.work.budget_used;head=self.work.source_head_id
        s=scenario(self.actor,self.case);p=s.payload
        with self.assertRaises(ValidationError):service.source(self.work,self.actor)
        value=dict(self.selected,scenario_id=s.pk,source_ids=sorted({s.evidence_id}|{i['evidence_id'] for i in p['items']+p['openings']}))
        service.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),value,'Explicit native revision selected')
        self.work.refresh_from_db();self.assertNotEqual(self.work.source_head_id,head);self.assertEqual(self.work.budget_used,spent)
        self.advance();self.assertEqual(service.calculation(self.work,self.actor).scenario_id,s.pk)

    def test_work_console_get_is_read_only_and_separates_selection_and_pin(self):
        self.start();self.advance();self.client.force_login(self.actor)
        before=self.work.revision;case_before=rev(self.case)
        detail = factory_api.read(self, f'work/{self.work.pk}/forecast')
        self.assertEqual(detail['scenario_id'], self.selected['scenario_id'])
        self.assertEqual(detail['run_id'], service.calculation(self.work, self.actor).pk)
        self.assertIn('Finance', detail['review_roles'])
        self.work.refresh_from_db();self.assertEqual(self.work.revision,before);self.assertEqual(rev(self.case),case_before)

    def test_lost_delivery_reconciles_original_before_source_correction(self):
        from adapters.publications import PublicationTimeoutAfterAccept
        self.start();self.advance();review(self.actor,self.case,service.calculation(self.work,self.actor))
        for _ in range(16):
            factory.run_once(self.work.pk,adapter=PublicationTimeoutAfterAccept());self.work.refresh_from_db()
            if PublicationJob.objects.filter(publication__factory_work=self.work,status='unknown').exists():break
        job=PublicationJob.objects.get(publication__factory_work=self.work)
        self.assertEqual(job.status,'unknown',self.work.finding)
        with self.assertRaises(ValidationError):service.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,'Cannot replace unresolved original effect')
        service.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        service.reconcile(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db();job.refresh_from_db()
        self.assertEqual(job.status,'confirmed');self.assertEqual(self.work.status,'followup_needed')
        self.assertEqual(Publication.objects.filter(factory_work=self.work).count(),1)

    def test_authoritative_forecast_inbox_absence_blocks_without_redelivery(self):
        from unittest.mock import patch
        self.start()
        self.advance()
        review(self.actor, self.case, service.calculation(self.work, self.actor))
        with patch.object(InternalPublicationAdapter, 'deliver', side_effect=TimeoutError) as send:
            self.advance()
            service.reconcile(self.actor, self.work.pk, self.work.revision)
            send.assert_called_once()
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'blocked')
        self.assertEqual(PublicationJob.objects.get(publication__factory_work=self.work).status, 'held')
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=self.work).exists())

    def test_unconfirmed_delivery_without_background_request_never_resends(self):
        from apps.documents.delivery import run_publication_once
        from apps.workflows.models import FactoryProgress

        self.start();self.advance();review(self.actor,self.case,service.calculation(self.work,self.actor))
        for _ in range(16):
            factory.run_once(self.work.pk,adapter=PublicationTimeoutBeforeAcceptance())
            if PublicationJob.objects.filter(publication__factory_work=self.work,status='unknown').exists():
                break
        job=PublicationJob.objects.get(publication__factory_work=self.work,status='unknown')
        self.assertFalse(FactoryProgress.objects.filter(work=self.work).exists())
        self.assertTrue(run_publication_once(job_id=job.pk))
        job.refresh_from_db();self.assertEqual(job.status,'unknown')
        self.work.refresh_from_db();self.client.force_login(self.actor)
        path = f'work/{self.work.pk}/forecast'
        page = factory_api.read(self, path)
        original = next(item for item in page['jobs'] if item['id'] == job.pk)
        self.assertEqual(original['status'], 'unknown')
        self.assertFalse(original['can_retry'])
        factory_api.send(self, path + '/lifecycle', {
            'action': 'lookup', 'expected_revision': self.work.revision, 'job_id': job.pk,
        })
        job.refresh_from_db();self.assertEqual(job.status,'unknown')
        self.work.refresh_from_db();self.assertEqual(self.work.status,'waiting_effect')
        api = self.client.get(f'/api/v1/work/{self.work.pk}')
        self.assertEqual(api.status_code, 200, api.content)
        self.assertEqual(api.json()['state'], 'effect_uncertain')
        self.assertIn('reconcile', api.json()['actions'])
        self.assertIsNone(api.json()['output_url'])
        self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())
        self.assertEqual(Publication.objects.filter(factory_work=self.work).count(),1)

    def test_unconfigured_preparer_holds_without_granting_authority(self):
        self.start();Grant.objects.filter(case=self.case,user=self.actor,action='finance.forecast.calculate').update(active=False)
        self.advance();self.assertEqual(self.work.status,'owner_needed',self.work.finding)

    def test_unselected_actual_leaves_the_delivered_approval_and_still_stops_another_send(self):
        self.start();self.advance();old=service.calculation(self.work,self.actor)
        review(self.actor,self.case,old);self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        receipt=PublicationReceipt.objects.get(publication__factory_work=self.work)
        a=actual(self.actor,self.case,verified=False)
        with self.assertRaises(ValidationError):service.forecast.approved(old)
        with self.assertRaises(ValidationError):service.verify(self.work,self.actor)
        # The receipt moves none of the forecast's figures: what was delivered stays approved and finished; only sending is refused.
        self.assertTrue(service.forecast.approval_stands(old))
        self.assertFalse(service.projection(self.actor,self.work)['readiness_changed'])
        self.client.force_login(self.actor)
        self.assertNotIn(a.evidence_id,self.selected['source_ids'])
        self.assertEqual(service.calculation(self.work,self.actor).pk,old.pk)
        spent=self.work.budget_used
        service.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,'Human requests same-selection recalculation after actual capture')
        self.advance();new=service.calculation(self.work,self.actor)
        self.assertNotEqual(old.pk,new.pk);self.assertEqual(service.report(self.work,self.actor)['stage'],'review')
        self.assertGreaterEqual(self.work.budget_used,spent)
        self.assertEqual(PublicationReceipt.objects.get(pk=receipt.pk).publication_id,receipt.publication_id)
        self.assertIsNone(service.document(self.work))
        self.assertEqual(Publication.objects.filter(factory_work=self.work).count(),1)

    def test_human_wrapper_requires_exact_pin_and_current_human_authority(self):
        self.start();self.advance();r=service.calculation(self.work,self.actor)
        proof=evidence(self.actor,self.case,'forecast_review','Exact human approval proof')
        data={'run':r,'role':'Finance','verdict':'approve','evidence':proof,'reason':'Human approved selected current calculation'}
        with self.assertRaises(ValidationError):service.human_action(self.actor,self.work.pk,self.work.revision,rev(self.case),self.scenario.pk+999,'review',data)
        Grant.objects.filter(case=self.case,user=self.actor,action='finance.forecast.review').update(active=False)
        with self.assertRaises(PermissionDenied):service.human_action(self.actor,self.work.pk,self.work.revision,rev(self.case),self.scenario.pk,'review',data)
        self.assertFalse(ForecastReview.objects.exists())

    def test_operating_configuration_and_intake_pages_render(self):
        self.client.force_login(self.actor)
        from apps.policy.services import reference_values

        self.assertEqual(reference_values(self.profile)[0]['preparer_id'], self.actor.pk)
        selection = factory_api.read(self, f'projects/{self.case.pk}/forecast-scenarios/{self.scenario.pk}/intake')
        self.assertEqual(selection['months'], self.selected['months'])

    def rowsets(self):
        """Exact all-table observation fingerprint, including audit, tasks and sessions."""
        result={}
        with connection.cursor() as cursor:
            for table in sorted(connection.introspection.table_names(cursor)):
                cursor.execute('SELECT to_jsonb(t)::text FROM '+connection.ops.quote_name(table)+' t')
                result[table]=sorted(row[0] for row in cursor.fetchall())
        return result

    def test_all_rowsets_unchanged_by_detail_queue_and_configuration_gets(self):
        self.start();self.advance();self.client.force_login(self.actor)
        before=self.rowsets()
        factory_api.read(self, f'work/{self.work.pk}/forecast')
        factory_api.queue(self, 'needs_me')
        factory_api.read(self, f'setup/{self.case.pk}/policy-configurations', query={'component': self.profile.component})
        self.assertEqual(self.rowsets(),before)

    def held_publication(self):
        from adapters.publications import InternalPublicationAdapter
        class RefusedTransport(InternalPublicationAdapter):
            def deliver(self,job_id,fence):raise ValidationError('Synthetic external refusal before acceptance')
        self.start();self.advance();review(self.actor,self.case,service.calculation(self.work,self.actor))
        for _ in range(16):
            factory.run_once(self.work.pk,adapter=RefusedTransport());self.work.refresh_from_db()
            job=PublicationJob.objects.filter(publication__factory_work=self.work,status='held').first()
            if job:return job
        self.fail('Expected held original publication: '+self.work.finding)

    def test_cancelled_work_cannot_retry_held_publication_via_api_or_post(self):
        job=self.held_publication();service.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        with self.assertRaisesMessage(ValidationError,'stopped'):
            service.operate(self.actor,self.work.pk,self.work.revision,rev(self.case),job.pk,'retry','Attempt retry after stop')
        self.client.force_login(self.actor)
        factory_api.send(self, f'work/{self.work.pk}/forecast/lifecycle', {
            **factory_api.versions(self.work), 'action': 'operate', 'job_id': job.pk,
            'operation': 'retry', 'reason': 'Attempt retry after stop',
        }, status=422)
        job.refresh_from_db();self.assertEqual(job.status,'held');self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())

    def test_http_native_human_review_uses_exact_work_pin(self):
        self.start();self.advance();r=service.calculation(self.work,self.actor)
        proof=evidence(self.actor,self.case,'forecast_review','Human checked exact native calculation')
        self.client.force_login(self.actor)
        url = f'work/{self.work.pk}/forecast'
        page = factory_api.read(self, url)
        self.assertIn('Finance', page['review_roles'])
        self.assertEqual(page['run_id'], r.pk)
        command = {'action': 'review', **factory_api.versions(self.work), 'scenario_id': self.scenario.pk,
                   'run_id': r.pk, 'role': 'Finance', 'verdict': 'approve', 'evidence_id': proof.pk,
                   'reason': 'Actual configured human approval'}
        factory_api.send(self, url + '/lifecycle', command, status=422)
        self.assertFalse(ForecastReview.objects.filter(run=r).exists())
        factory_api.send(self, url, command, status=201)
        self.assertEqual(ForecastReview.objects.get(run=r).actor_id,self.actor.pk)
        released(self.actor,self.case,r)
        self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        receipt=PublicationReceipt.objects.get(publication__factory_work=self.work)
        jobs = factory_api.read(self, url)['jobs']
        self.assertIn(receipt.pk, [pk for job in jobs for pk in job['receipt_ids']])

    def test_the_review_needs_no_hand_made_record_the_forecasts_own_calculation_is_kept(self):
        self.start();self.advance();r=service.calculation(self.work,self.actor)
        self.client.force_login(self.actor)
        url = f'work/{self.work.pk}/forecast'
        self.assertFalse(self.case.evidence.filter(kind='forecast_review').exists())
        command = {'action': 'review', **factory_api.versions(self.work), 'scenario_id': self.scenario.pk,
                   'run_id': r.pk, 'role': 'Finance', 'verdict': 'return', 'reason': 'Look at the second month again'}
        factory_api.send(self, url, command, status=201)
        kept = ForecastReview.objects.get(run=r)
        self.assertEqual((kept.evidence.kind, kept.verdict), ('forecast_review', 'return'))
        self.assertEqual(json.loads(kept.evidence.body)['sha256'], r.sha256)
        # the same calculation reviewed again keeps the one record
        again = {**command, **factory_api.versions(self.work), 'verdict': 'approve', 'reason': 'Second month checked'}
        factory_api.send(self, url, again, status=201)
        self.assertEqual(self.case.evidence.filter(kind='forecast_review').count(), 1)
        self.assertEqual(ForecastReview.objects.filter(run=r).count(), 2)

    def test_the_preparer_cannot_approve_their_own_forecast_when_the_policy_asks_for_another_reviewer(self):
        from tests.forecast_helpers import policy as activate_policy
        from apps.policy.services import reference_values, resolve
        self.start();self.advance();r=service.calculation(self.work,self.actor)
        matrix=reference_values(resolve('D05.decision_action_matrix',self.case).configuration)[0]
        for entry in matrix['finance']:entry['allow_preparer_review']=False
        activate_policy(self.actor,self.case,'D05.decision_action_matrix',matrix)
        self.assertEqual(r.actor_id,self.actor.pk)
        self.client.force_login(self.actor)
        url = f'work/{self.work.pk}/forecast'
        command = {'action': 'review', **factory_api.versions(self.work), 'scenario_id': self.scenario.pk,
                   'run_id': r.pk, 'role': 'Finance', 'verdict': 'approve', 'reason': 'Approving my own forecast'}
        factory_api.send(self, url, command, status=403)
        self.assertFalse(ForecastReview.objects.filter(run=r).exists())

    def test_database_rejects_audited_but_inexact_source_inventory(self):
        from apps.core.services import add_evidence,event
        self.start()
        for value in [dict(self.selected,source_ids=self.selected['source_ids'][:-1]),dict(self.selected,source_ids=self.selected['source_ids']+[self.selected['source_ids'][0]]),dict(self.selected,audience='client'),dict(self.selected,inferred_approval=True)]:
            e=add_evidence(self.actor,self.case.pk,service.KIND,json.dumps(value,sort_keys=True),'synthetic:invalid-selection')
            event(self.actor,self.case,'factory.forecast_source',evidence_id=e.pk,sha256=e.sha256)
            with self.assertRaises(DatabaseError),transaction.atomic():
                FactoryWork.objects.filter(pk=self.work.pk).update(source_head=e)
        self.work.refresh_from_db();self.assertEqual(json.loads(self.work.source_head.body),self.selected)

    def test_missing_publish_grant_holds_only_document_preparation(self):
        self.start();Grant.objects.filter(case=self.case,user=self.actor,action='finance.publish').update(active=False)
        self.advance();r=service.calculation(self.work,self.actor)
        self.assertIsNotNone(r,self.work.finding)
        review(self.actor,self.case,r);self.advance()
        self.assertEqual(self.work.status,'owner_needed',self.work.finding)
        self.assertIsNone(service.document(self.work))

    def test_explicit_native_rollover_preserves_prior_receipt_due_dates_and_new_review(self):
        from copy import deepcopy
        from datetime import date
        from unittest.mock import patch
        from tests.forecast_helpers import payload,month
        self.start();self.advance();old=service.calculation(self.work,self.actor)
        review(self.actor,self.case,old);self.advance();old_receipt=PublicationReceipt.objects.get(publication__factory_work=self.work)
        next_date=date.fromisoformat(month(1)+'-01')
        with patch('django.utils.timezone.localdate',return_value=next_date):
            v=payload(self.actor,self.case)
            v['items']=deepcopy(old.scenario.payload['items'])
            for item in v['items']:item['expected_on']=v['as_of']
            v['rollover']=[{'key':item['key'],'disposition':'carry','reason':'Human explicitly retains unresolved assumption at revised date'} for item in v['items']]
            successor=scenario(self.actor,self.case,v,parent=old)
            selected=dict(self.selected,scenario_id=successor.pk,as_of=v['as_of'],months=v['months'],source_ids=sorted({successor.evidence_id}|{i['evidence_id'] for i in v['items']+v['openings']}))
            service.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),selected,'Human selected exact rollover and fresh opening proof')
            self.advance();r=service.calculation(self.work,self.actor)
            self.assertEqual(successor.parent_id,old.pk);self.assertEqual(successor.root_id,old.scenario_id)
            self.assertFalse(ForecastReview.objects.filter(run=r).exists())
            self.assertEqual(r.result['items'][0]['original_due'],old.result['items'][0]['original_due'])
            investigation=service.sources.investigation(self.actor,self.case,selected,r.pk)
            self.assertEqual(investigation['rollover']['parent_run'],old.pk)
            self.assertGreater(investigation['aging'][0]['days_past_original_due'],0)
            review(self.actor,self.case,r);self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
            self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(),2)
            self.assertEqual(PublicationReceipt.objects.get(pk=old_receipt.pk).payload,old_receipt.payload)

    def test_group_audience_is_not_inferred_from_management_permission(self):
        with self.assertRaisesMessage(ValidationError,'audience'):
            service.start(self.actor,self.case.pk,'GROUP',dict(self.selected,audience='group'),'Group request',rev(self.case))
        self.assertFalse(FactoryWork.objects.exists())

    def restart_post(self):
        return {'action': 'restart', **factory_api.versions(self.work),
                'configuration_id': self.profile.pk, 'selection': self.selected,
                'reason': 'Explicit fresh preparation instruction'}

    def test_settled_restart_preserves_identity_history_and_allowance_via_service_and_http(self):
        self.start();self.advance();spent=self.work.budget_used;limit=self.work.budget_limit;head=self.work.source_head_id;history=self.work.activities.count()
        service.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,self.profile.pk,'Explicit fresh instruction after clean stop')
        self.work.refresh_from_db();self.assertFalse(self.work.cancel_requested);self.assertNotEqual(self.work.source_head_id,head)
        self.assertEqual(self.work.budget_used,spent);self.assertEqual(self.work.budget_limit,limit);self.assertEqual(self.work.activities.count(),history)
        self.assertEqual(FactoryWork.objects.count(),1)
        self.advance();service.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        self.client.force_login(self.actor)
        url = f'work/{self.work.pk}/forecast'
        self.assertTrue(factory_api.read(self, url)['can_restart'])
        before=self.work.source_head_id;spent=self.work.budget_used
        factory_api.send(self, url + '/lifecycle', self.restart_post())
        self.work.refresh_from_db();self.assertEqual(self.work.status,'ready');self.assertNotEqual(self.work.source_head_id,before);self.assertEqual(self.work.budget_used,spent)

    def test_restart_refuses_wrong_policy_revision_and_unsettled_or_delivered_work(self):
        self.start();self.advance();service.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        with self.assertRaisesMessage(ValidationError,'policy'):
            service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,self.profile.pk+999,'Wrong exact policy selection')
        self.client.force_login(self.actor)
        data = self.restart_post()
        path = f'work/{self.work.pk}/forecast/lifecycle'
        refused = factory_api.send(self, path, {**data, 'expected_revision': self.work.revision - 1}, status=422)
        self.assertIn('Only settled stopped forecast', refused['message'])
        factory_api.send(self, path, {**data, 'case_revision': data['case_revision'] - 1}, status=409)
        self.work.refresh_from_db()
        self.assertTrue(self.work.cancel_requested)
        self.assertEqual(self.work.revision, data['expected_revision'])
        service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,self.profile.pk,'Fresh exact instruction')
        self.advance();review(self.actor,self.case,service.calculation(self.work,self.actor));self.advance();self.assertEqual(self.work.status,'verified')
        with self.assertRaises(ValidationError):
            service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,self.profile.pk,'Cannot restart delivered work')
        self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(),1)

    def test_restart_refuses_unresolved_effect_then_accepts_explicit_operator_settlement(self):
        job=self.held_publication();service.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        with self.assertRaises(ValidationError):
            service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,self.profile.pk,'Cannot restart held original effect')
        self.client.force_login(self.actor)
        factory_api.send(self, f'work/{self.work.pk}/forecast/lifecycle', self.restart_post(), status=422)
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=self.work).exists())
        service.operate(self.actor,self.work.pk,self.work.revision,rev(self.case),job.pk,'cancel','Human settles undispatched original effect');self.work.refresh_from_db()
        spent=self.work.budget_used
        service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,self.profile.pk,'Fresh instruction after original cancellation')
        self.work.refresh_from_db();job.refresh_from_db();self.assertEqual(job.status,'cancelled');self.assertEqual(self.work.budget_used,spent)

    def test_restart_requires_current_source_and_native_permissions(self):
        self.start();self.advance();service.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        scenario(self.actor,self.case)
        with self.assertRaises(ValidationError):
            service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,self.profile.pk,'Cannot implicitly select newest scenario')
        Grant.objects.filter(case=self.case,user=self.actor,action='factory.manage').update(active=False)
        with self.assertRaises(PermissionDenied):
            service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,self.profile.pk,'No current restart permission')

    def test_restart_explicit_changed_policy_needs_activation_authority_and_preserves_cap(self):
        self.start();self.advance();service.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        limit=self.work.budget_limit;spent=self.work.budget_used
        proof=evidence(self.actor,self.case,'policy_decision','Human reviewed revised synthetic operating allowance')
        value=json.loads(Path('fixtures/factory-forecast.json').read_text());value.pop('classification');value.update(preparer_id=self.actor.pk,executor_id=self.actor.pk,max_tokens=30000)
        config=draft_operator_policy(self.actor,self.case.pk,'OPS.factory_forecast_execution',value,proof.pk,timezone.now())
        transition(self.actor,config.pk,'validated');transition(self.actor,config.pk,'active')
        Grant.objects.filter(case=self.case,user=self.actor,action='policy.activate').update(active=False)
        with self.assertRaises(PermissionDenied):
            service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,config.pk,'Explicitly selected changed policy but no adoption authority')
        Grant.objects.filter(case=self.case,user=self.actor,action='policy.activate').update(active=True)
        service.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),self.selected,config.pk,'Explicit fresh instruction adopts exact reviewed current policy')
        self.work.refresh_from_db();self.assertEqual(self.work.policy_id,config.pk);self.assertEqual(self.work.budget_limit,limit);self.assertEqual(self.work.budget_used,spent)

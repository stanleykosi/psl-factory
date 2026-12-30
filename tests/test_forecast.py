import json,copy
from datetime import date
from unittest.mock import patch
from django.test import TestCase
from django.db import connection,transaction,DatabaseError
from django.core.exceptions import ValidationError,PermissionDenied
from apps.finance import forecast,forecast_documents
from apps.finance.models import ForecastScenario,ForecastRun,ForecastMatch,ForecastActualVerification
from apps.policy.services import active_component,transition
from apps.policy.finance_drafts import draft_finance_policy
from apps.identity.models import Grant
from apps.documents.controlled import reserve_publication
from apps.documents.delivery import run_publication_once
from apps.documents.models import PublicationReceipt
from apps.agents.forecast import investigate
from .forecast_helpers import fixture,payload,scenario,run,review,actual,match,publication,month
from .billing_helpers import evidence,policy
from .helpers import rev

class ForecastTests(TestCase):
    def setUp(self):self.a,self.c,self.m=fixture()
    def test_compact_dates_rejected_but_legacy_rows_still_reconcile(self):
        from apps.finance import forecast_actuals, forecast_gaps
        from apps.finance.models import ForecastActual
        a, c = self.a, self.c
        data = dict(entity='synthetic-company', account='account-1', currency='NGN', basis='gross_cash',
                    source='statement', transaction='legacy', amount='15', direction='inflow', occurred_on='20261226')
        statement = evidence(a, c, 'forecast_actual', json.dumps(data))
        v = payload(a, c, today=date(2026, 12, 26))
        v['items'][0]['expected_on'] = '20261226'
        error = 'Use an exact actual calendar date YYYY-MM-DD'
        with self.assertRaisesMessage(ValidationError, error):
            forecast.capture_actual(a, c.pk, statement.pk, rev(c))
        with self.assertRaisesMessage(ValidationError, error):
            scenario(a, c, v)

        # Recreate the append-only records accepted before strict ingestion.
        source = evidence(a, c, 'forecast_input', json.dumps(v))
        s = ForecastScenario.objects.create(case=c, reference='LEGACY', number=1, actor=a, payload=v,
                                            evidence=source, reason='Existing dated forecast')
        row = ForecastActual.objects.create(case=c, actor=a, source=data['source'], transaction=data['transaction'],
                                            payload=data, evidence=statement)
        proof = evidence(a, c, 'forecast_actual_verification', json.dumps(data))
        ForecastActualVerification.objects.create(actual=row, evidence=proof, actor=a, authority={})
        prepared = forecast.prepare(a, c.pk, s.pk, rev(c))
        december, january = prepared.result['periods']
        self.assertEqual((december['expected_inflow'], december['actual_inflow'], december['closing']), ('50', '15', '165'))
        self.assertEqual(january['actual_inflow'], '0')
        self.assertTrue(forecast_gaps._twice(prepared))
        match(a, c, s, row)
        comparison = forecast_actuals.monthly(a, c, s, '2026-12')
        self.assertEqual(comparison['actuals'], [row])
        self.assertEqual(comparison['rows'][0]['actual'], 15)
        self.assertEqual(comparison['history'][0].actual_id, row.pk)
        self.assertFalse(forecast_actuals.actuals_for(c, s, '2027-01').exists())
        reconciled = forecast.prepare(a, c.pk, s.pk, rev(c))
        self.assertEqual(forecast.decimal(reconciled.result['periods'][0]['closing']), 150)

    def test_other_scenario_cannot_hide_unmatched_actual_or_spend_capacity_twice(self):
        from apps.finance import forecast_actuals, forecast_gaps
        a, c = self.a, self.c
        transaction = actual(a, c, '50')
        first = scenario(a, c, reference='first')
        second = scenario(a, c, reference='second')
        match(a, c, first, transaction, '50')
        with self.assertRaisesMessage(ValidationError, 'capacity'):
            match(a, c, second, transaction, '50', op='OTHER')
        calculation = forecast.prepare(a, c.pk, second.pk, rev(c))
        self.assertEqual(calculation.result['actuals'][0]['unmatched'], '50')
        self.assertIn('unmatched', [g['key'] for g in forecast_gaps.missing(calculation)])
        with self.assertRaisesMessage(ValidationError, 'counted twice'):
            review(a, c, calculation)
        forecast_actuals.leave_unmatched(a, c.pk, second.pk, month(), 'receipt-1', transaction.pk,
                                        'A different receipt.', rev(c))
        self.assertFalse(forecast_gaps._twice(calculation))
        reconciled = forecast.prepare(a, c.pk, first.pk, rev(c))
        self.assertEqual(forecast.decimal(reconciled.result['actuals'][0]['unmatched']), 0)

    def test_other_account_does_not_hold_a_complete_forecast(self):
        from apps.finance import forecast_gaps
        a, c = self.a, self.c
        policy(a, c, forecast.METHOD, dict(self.m, partial_publication='hold'))
        other = scenario(a, c, reference='other')
        matched = actual(a, c, '50')
        match(a, c, other, matched, '50')
        v = payload(a, c)
        v['coverage']['accounts'] = ['account-2']
        opening = v['openings'][0]
        opening.pop('evidence_id')
        opening['account'] = 'account-2'
        opening['evidence_id'] = evidence(a, c, 'forecast_opening', json.dumps(opening)).pk
        prepared = run(a, c, v)
        self.assertEqual(prepared.result['status'], 'ready')
        self.assertEqual(prepared.result['actuals'], [])
        self.assertEqual(forecast_gaps.missing(prepared), [])
        review(a, c, prepared)
        actual(a, c, transaction='UNCHECKED', verified=False)
        self.assertEqual(forecast.prepare(a, c.pk, prepared.scenario_id, rev(c)).pk, prepared.pk)
        self.assertEqual(forecast.approved(prepared).verdict, 'approve')

    def test_unknown_actual_completed_by_independent_evidence_keeps_history(self):
        a, c = self.a, self.c
        old = actual(a, c, None, verified=False)
        with self.assertRaisesMessage(ValidationError, 'dimensions'):
            actual(a, c, '15', direction='outflow', verified=False)
        current = actual(a, c, '15', verified=False)
        self.assertEqual(current.supersedes_id, old.pk)
        self.assertFalse(forecast.actual_available(current))
        old.refresh_from_db()
        self.assertIsNone(old.payload['amount'])
        self.assertEqual(actual(a, c, '15').pk, current.pk)
        self.assertEqual([r['id'] for r in run(a, c).result['actuals']], [current.pk])
        with self.assertRaisesMessage(ValidationError, 'different facts'):
            actual(a, c, '16')

    def test_unmatched_notes_are_per_scenario_row_and_actual(self):
        from apps.finance import forecast_actuals, forecast_gaps
        a, c = self.a, self.c
        cash = actual(a, c)
        v = payload(a, c)
        v['items'].append(dict(v['items'][0], key='receipt-2', source_ref='second'))
        first = scenario(a, c, v, reference='first')
        second = scenario(a, c, v, reference='second')
        calculation = forecast.prepare(a, c.pk, second.pk, rev(c))
        for plan, key, blocked in [(first, 'receipt-1', True), (second, 'receipt-1', True), (second, 'receipt-2', False)]:
            forecast_actuals.leave_unmatched(a, c.pk, plan.pk, month(), key, cash.pk, 'A different payment.', rev(c))
            self.assertEqual(forecast_gaps._twice(calculation), blocked)

    def test_legacy_signature_cannot_hide_double_counting_or_queues(self):
        from apps.core.services import event
        from apps.finance import forecast_gaps
        from apps.finance.models import ForecastReview
        a, c = self.a, self.c
        actual(a, c)
        r = run(a, c)
        # Store a historical review with the original understated classification.
        proof = evidence(a, c, 'forecast_review', 'Synthetic historical review')
        old = ForecastReview.objects.create(run=r, snapshot=forecast.review_snapshot(r), role='Finance', verdict='approve',
            authority=forecast.review_authority(a, c, 'forecast', 'Finance', 'approve', r.actor_id),
            evidence=proof, reason='Historical', actor=a)
        event(a, c, forecast.SIGNED, review=old.pk, inputs=forecast.approval_inputs(r.scenario), provisional=False, not_in=[])
        self.assertEqual(forecast.approved(r, current=False), old)
        with self.assertRaisesMessage(ValidationError, 'counted twice'):
            forecast_documents.report_inputs(r, 'internal')
        from apps.finance import forecast_actuals
        forecast_actuals.leave_unmatched(a, c.pk, r.scenario_id, month(), 'receipt-1', r.result['actuals'][0]['id'], 'Other receipt', rev(c))
        self.assertFalse(forecast_gaps._twice(r))
        with self.assertRaisesMessage(ValidationError, 'new review'):
            forecast_documents.report_inputs(r, 'internal')

    def test_weekly_chain_uses_the_same_actuals_as_the_month(self):
        from apps.workflows.finance_forecast_records import weeks, weekly_actuals
        actual(self.a, self.c)
        r = run(self.a, self.c)
        preview = weeks(r.result, weekly_actuals(r))
        self.assertEqual(preview[0]['inflow'], '65')
        self.assertEqual(preview[-1]['closing'], r.result['periods'][-1]['closing'])

    def test_new_unverified_receipts_stop_sending_but_leave_the_approval_standing(self):
        from .settlement_helpers import receipt
        a, c = self.a, self.c
        r = run(a, c)
        for ref in ('new-receipt', 'another-receipt'):
            decision = review(a, c, r)
            self.assertEqual(forecast.approved(r), decision)
            captured, _ = receipt(a, c, ref=ref, verify=False)
            r.refresh_from_db()
            manifest, fresh = forecast.calculate(r.scenario)
            self.assertIn(captured.pk, manifest['receivables']['reported_receipts'])
            self.assertIn(captured.pk, [row['receipt'] for row in fresh['queues']['reported_unverified']])
            for key in ('items', 'periods', 'actuals'):
                self.assertEqual(fresh[key], r.result[key])
            # The receipt moves none of this forecast's figures, so the approval stands; it is approved again before anything is sent.
            self.assertTrue(forecast.approval_stands(r))
            self.assertEqual(forecast.approve_again(r), forecast.APPROVE_AGAIN)
            with self.assertRaisesMessage(ValidationError, 'new review'):
                forecast_documents.report_inputs(r, 'internal')
            self.assertEqual(forecast.approved(r, current=False), decision)
            r = forecast.prepare(a, c.pk, r.scenario_id, rev(c))

    def test_revoked_reviewer_and_outstanding_queues(self):
        from apps.finance import forecast_gaps
        r = run(self.a, self.c)
        review(self.a, self.c, r)
        self.assertTrue(forecast.approval_stands(r))
        for key in ('unbilled_drafts', 'uncertain_issuance', 'pending_cash_successors', 'pending_corrections',
                    'uncertain_corrections', 'reported_unverified', 'unmatched_cash', 'verified_unallocated_cash'):
            r.result['queues'][key] = [1]
            self.assertIn(key, [gap['key'] for gap in forecast_gaps.missing(r)])
            with self.assertRaisesMessage(ValidationError, 'new review'):
                forecast_documents.report_inputs(r, 'internal')
            r.result['queues'][key] = []
        self.assertTrue(forecast.approval_stands(r))
        Grant.objects.filter(case=self.c, user=self.a, action='finance.forecast.review').update(active=False)
        self.assertTrue(forecast.approval_stands(r))
        with self.assertRaises(PermissionDenied):
            forecast.approved(r)
        with self.assertRaises(PermissionDenied):
            forecast_documents.report_inputs(r, 'internal')

    def test_month_chain_and_negative_balance_are_exact(self):
        r=run(self.a,self.c);self.assertEqual([x['closing'] for x in r.result['periods']],['150','130']);self.assertEqual(r.result['status'],'ready');self.assertFalse(r.result['full_business_cash_forecast'])
        v=payload(self.a,self.c,amount='0');v['items'][1]['amount']='200';r=run(self.a,self.c,v);self.assertEqual(r.result['periods'][1]['closing'],'-100')
    def test_unknown_amount_propagates_instead_of_zero(self):
        r=run(self.a,self.c,payload(self.a,self.c,amount=None));self.assertIsNone(r.result['periods'][0]['closing']);self.assertIsNone(r.result['periods'][1]['opening']);self.assertEqual(r.result['status'],'partial')
    def test_undated_item_keeps_unknown_balance(self):
        v=payload(self.a,self.c);v['items'][0]['expected_on']=None;r=run(self.a,self.c,v);self.assertIsNone(r.result['periods'][0]['closing']);self.assertIn('timing',' '.join(r.result['findings']))
    def test_capture_and_held_calculation_without_policy(self):
        transition(self.a,active_component(forecast.METHOD,self.c).pk,'revoked');r=run(self.a,self.c);self.assertEqual(r.result['status'],'held')
        from apps.workflows.finance_forecast_records import weeks
        self.assertTrue(all(w['closing'] is None for w in weeks(r.result)))
        with self.assertRaises(ValidationError):review(self.a,self.c,r)
    def test_opening_missing_account_is_not_zero(self):
        v=payload(self.a,self.c);v['coverage']['accounts'].append('missing-account');r=run(self.a,self.c,v);self.assertIsNone(r.result['periods'][0]['opening'])
    def test_opening_proof_must_match_exact_source(self):
        v=payload(self.a,self.c);v['openings'][0]['amount']='999'
        with self.assertRaisesMessage(ValidationError,'differs'):scenario(self.a,self.c,v)
    def test_duplicate_item_and_unordered_horizon_are_rejected(self):
        v=payload(self.a,self.c);v['items'].append(copy.deepcopy(v['items'][0]))
        with self.assertRaisesMessage(ValidationError,'Duplicate'):scenario(self.a,self.c,v)
        v=payload(self.a,self.c);v['months'].reverse()
        with self.assertRaises(ValidationError):scenario(self.a,self.c,v)
    def test_precision_and_false_oracle_hold_validation(self):
        with self.assertRaisesMessage(ValidationError,'precision'):run(self.a,self.c,payload(self.a,self.c,amount='1.001'))
        m=copy.deepcopy(self.m);m['oracles'][0]['expected']='999';o=evidence(self.a,self.c,'forecast_oracle',json.dumps(m['oracles']));m['oracle_evidence_id']=o.pk
        with self.assertRaisesMessage(ValidationError,'oracle'):policy(self.a,self.c,forecast.METHOD,m)
    def test_partial_publication_explicit_policy_and_review(self):
        v=payload(self.a,self.c);v['coverage']['outflows']='unknown';r=run(self.a,self.c,v);review(self.a,self.c,r);self.assertEqual(forecast.approved(r).verdict,'approve')
        policy(self.a,self.c,forecast.METHOD,dict(self.m,partial_publication='hold'));r=forecast.prepare(self.a,self.c.pk,r.scenario_id,rev(self.c))
        with self.assertRaisesMessage(ValidationError,'incomplete'):review(self.a,self.c,r)
    def test_actual_report_is_not_verified_money(self):
        r=run(self.a,self.c);a=actual(self.a,self.c,verified=False)
        with self.assertRaisesMessage(ValidationError,'verified'):match(self.a,self.c,r.scenario,a)
        r=forecast.prepare(self.a,self.c.pk,r.scenario_id,rev(self.c));self.assertEqual(r.result['periods'][0]['actual_inflow'],'0')
    def test_explicit_partial_match_actual_capacity_and_semantic_key(self):
        r=run(self.a,self.c);a=actual(self.a,self.c);m=match(self.a,self.c,r.scenario,a)
        self.assertEqual(match(self.a,self.c,r.scenario,a).pk,m.pk)
        with self.assertRaisesMessage(ValidationError,'capacity'):match(self.a,self.c,r.scenario,a,'1',op='MATCH-2')
        with self.assertRaisesMessage(ValidationError,'changed facts'):match(self.a,self.c,r.scenario,a,'14')
        new=forecast.prepare(self.a,self.c.pk,r.scenario_id,rev(self.c));self.assertEqual(new.result['items'][0]['residual'],'35.00000000');self.assertEqual(new.result['periods'][0]['closing'],'150.00000000')
    def test_exact_only_matching_and_wrong_direction(self):
        policy(self.a,self.c,forecast.METHOD,dict(self.m,matching='exact_only'));r=run(self.a,self.c);a=actual(self.a,self.c)
        with self.assertRaisesMessage(ValidationError,'full settlement'):match(self.a,self.c,r.scenario,a)
        a=actual(self.a,self.c,direction='outflow',transaction='TX-OUT')
        with self.assertRaisesMessage(ValidationError,'direction'):match(self.a,self.c,r.scenario,a)
    def test_actual_verification_requires_proof_and_current_human_role(self):
        a=actual(self.a,self.c,verified=False);proof=evidence(self.a,self.c,'forecast_actual_verification',json.dumps(dict(a.payload,amount='999')))
        with self.assertRaisesMessage(ValidationError,'exact actual'):forecast.verify_actual(self.a,self.c.pk,a.pk,'Finance',proof.pk,rev(self.c))
        proof=evidence(self.a,self.c,'forecast_actual_verification',json.dumps(a.payload));policy(self.a,self.c,forecast.METHOD,dict(self.m,distinct_actual_reporter=True))
        with self.assertRaises(PermissionDenied):forecast.verify_actual(self.a,self.c.pk,a.pk,'Finance',proof.pk,rev(self.c))
    def test_actual_identity_conflict_and_unknown_verification(self):
        actual(self.a,self.c)
        with self.assertRaisesMessage(ValidationError,'different facts'):actual(self.a,self.c,'16')
        a=actual(self.a,self.c,None,transaction='UNKNOWN',verified=False);p=evidence(self.a,self.c,'forecast_actual_verification',json.dumps(a.payload))
        with self.assertRaises(ValidationError):forecast.verify_actual(self.a,self.c.pk,a.pk,'Finance',p.pk,rev(self.c))
    def test_changed_actual_or_method_stales_existing_review(self):
        r=run(self.a,self.c);review(self.a,self.c,r);actual(self.a,self.c)
        with self.assertRaisesMessage(ValidationError,'changed'):forecast.approved(r)
    def test_review_reject_and_admin_flag_do_not_grant_authority(self):
        r=run(self.a,self.c);review(self.a,self.c,r,'return')
        with self.assertRaises(ValidationError):forecast.approved(r)
        self.a.is_superuser=True;self.a.save();Grant.objects.filter(case=self.c,user=self.a,action='finance.forecast.review').update(active=False)
        with self.assertRaises(PermissionDenied):review(self.a,self.c,r)
    def test_publication_uses_existing_durable_worker_and_private_projection(self):
        r=run(self.a,self.c);review(self.a,self.c,r);t,reader=publication(self.a,self.c)
        v=forecast_documents.draft(self.a,self.c.pk,r.pk,t.pk,'management',rev(self.c));p=reserve_publication(self.a,self.c.pk,v.pk,rev(self.c));run_publication_once()
        receipt=PublicationReceipt.objects.get(publication=p);self.assertEqual(receipt.recipient_id,reader.pk)
        text=json.dumps(receipt.payload);self.assertIn('captured_case',text);self.assertNotIn('requester-1',text);self.assertNotIn('expected-1',text);self.assertNotIn('opening',text)
        from apps.finance.documents import publication_requirements
        self.assertIn('D10.audience_projection_rules', publication_requirements(v.forecastbinding,[reader.pk]))
        Grant.objects.filter(case=self.c,user=reader,action='finance.read').update(active=False)
        with self.assertRaises(PermissionDenied):publication_requirements(v.forecastbinding,[reader.pk])
    def test_publication_holds_after_source_change_and_preserves_old_artifact(self):
        r=run(self.a,self.c);review(self.a,self.c,r);t,_=publication(self.a,self.c);v=forecast_documents.draft(self.a,self.c.pk,r.pk,t.pk,'internal',rev(self.c));p=reserve_publication(self.a,self.c.pk,v.pk,rev(self.c));actual(self.a,self.c);run_publication_once()
        self.assertFalse(PublicationReceipt.objects.filter(publication=p).exists());self.assertIn('50',json.dumps(v.payload))
    def test_sql_guards_reject_forecast_mutation(self):
        r=run(self.a,self.c)
        with self.assertRaises(DatabaseError),transaction.atomic():
            with connection.cursor() as cur:cur.execute('UPDATE finance_forecastrun SET sha256=%s WHERE id=%s',['x'*64,r.pk])
    def test_roll_forward_preserves_original_due_and_global_residual(self):
        with patch('django.utils.timezone.localdate',return_value=date(2026,9,21)):
            v=payload(self.a,self.c);r=run(self.a,self.c,v);review(self.a,self.c,r)
        a=actual(self.a,self.c);match(self.a,self.c,r.scenario,a)
        v2=payload(self.a,self.c);v2['items']=copy.deepcopy(v['items'])
        for i in v2['items']:i['expected_on']=v2['as_of']
        v2['rollover']=[{'key':i['key'],'disposition':'carry','reason':'Actual partial settlement; explicitly revised date'} for i in v2['items']]
        s=scenario(self.a,self.c,v2,parent=r);out=forecast.prepare(self.a,self.c.pk,s.pk,rev(self.c));review(self.a,self.c,out)
        self.assertEqual(out.result['items'][0]['original_due'],'2026-09-21');self.assertEqual(out.result['items'][0]['residual'],'35.00000000');self.assertEqual(s.root_id,r.scenario_id)
        with self.assertRaisesMessage(ValidationError,'capacity'):match(self.a,self.c,s,a,'1',op='MATCH-SECOND-GENERATION')
    def test_roll_forward_requires_all_dispositions_and_fresh_opening(self):
        with patch('django.utils.timezone.localdate',return_value=date(2026,9,21)):
            r=run(self.a,self.c);review(self.a,self.c,r)
        v=payload(self.a,self.c);v['items']=copy.deepcopy(r.scenario.payload['items'])
        with self.assertRaisesMessage(ValidationError,'every unresolved'):scenario(self.a,self.c,v,parent=r)
    def test_agent_is_cited_and_has_no_execution_tools(self):
        r=run(self.a,self.c);a=investigate(self.a,self.c.pk,r.pk,rev(self.c));self.assertTrue(a.result['citations']);self.assertFalse(a.result['cash_mutated']);self.assertFalse(a.result['approval_granted'])
    def test_connected_forecast_investigation_draft_and_policy(self):
        from django.utils import timezone
        a,c=self.a,self.c
        e=evidence(a,c,'forecast_input',json.dumps(payload(a,c)))
        s=forecast.capture(a,c.pk,'UI-F',e.pk,'Explicit inventory',rev(c))
        r=forecast.prepare(a,c.pk,s.pk,rev(c))
        proof=evidence(a,c,'forecast_review','Synthetic review evidence')
        decision=forecast.review(a,c.pk,r.pk,'Finance','approve',proof.pk,'Exact review',rev(c))
        self.assertEqual(forecast.approved(r).pk,decision.pk)
        agent=investigate(a,c.pk,r.pk,rev(c))
        self.assertTrue(agent.result['citations'])
        t,_=publication(a,c)
        draft=forecast_documents.draft(a,c.pk,r.pk,t.pk,'internal',rev(c))
        self.assertEqual(draft.forecastbinding.run_id,r.pk)
        owner=evidence(a,c,'policy_decision','Synthetic typed method draft')
        draft_finance_policy(a,c.pk,forecast.METHOD,self.m,owner.pk,timezone.now())
        from apps.policy.models import Configuration
        p=Configuration.objects.filter(case=self.c,component=forecast.METHOD).order_by('-pk').first();self.assertEqual(p.states.order_by('-pk').first().state,'draft');transition(self.a,p.pk,'validated');transition(self.a,p.pk,'active')
    def test_full_match_reversal_restores_both_capacities_without_erasing_history(self):
        r=run(self.a,self.c);a=actual(self.a,self.c);m=match(self.a,self.c,r.scenario,a);proof=evidence(self.a,self.c,'forecast_match','Synthetic full match correction')
        x=forecast.unmatch(self.a,self.c.pk,m.pk,proof.pk,'Explicit wrong assumption correction',rev(self.c));self.assertEqual(forecast.unmatch(self.a,self.c.pk,m.pk,proof.pk,'Repeated exact correction',rev(self.c)).pk,x.pk)
        match(self.a,self.c,r.scenario,a,op='REPLACEMENT-MATCH');self.assertEqual(ForecastMatch.objects.count(),2);self.assertEqual(forecast.matched(r.scenario,'receipt-1'),15)
    def test_source_occurrence_duplicate_is_not_hidden_by_new_item_key(self):
        v=payload(self.a,self.c);v['items'].append(dict(v['items'][1],key='different-key'))
        with self.assertRaisesMessage(ValidationError,'source occurrence'):scenario(self.a,self.c,v)
    def test_old_opening_date_does_not_invent_interim_reconciliation(self):
        v=payload(self.a,self.c);opening=dict(v['openings'][0],observed_on='2026-10-01');opening.pop('evidence_id');proof=evidence(self.a,self.c,'forecast_opening',json.dumps(opening));v['openings'][0]=dict(opening,evidence_id=proof.pk)
        r=run(self.a,self.c,v);self.assertIsNone(r.result['periods'][0]['closing']);self.assertIn('intervening',' '.join(r.result['findings']))
    def test_cross_case_forecast_ids_and_cross_component_schemas_are_rejected(self):
        from apps.core.models import Case
        other=Case.objects.create(tenant='other',title='Other',synthetic=True);r=run(self.a,self.c)
        with self.assertRaises(ValidationError):forecast.exact(other,ForecastRun,r.pk)
        from apps.policy.services import register_reference
        owner=evidence(self.a,self.c,'policy_decision','Synthetic invalid schema test')
        ref=register_reference(self.a,self.c.pk,'wrong-schema','schema:psl/forecast-method/v1',self.m,owner.pk)
        from .helpers import envelope
        from apps.policy.services import save_draft
        config=save_draft(self.a,self.c.pk,envelope(self.c,'D10.restatement_rule_id',ref.ref,owner))
        with self.assertRaises(ValidationError):transition(self.a,config.pk,'validated')
    def test_priority_uses_configured_human_and_existing_owned_action_lifecycle(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.pmo.meetings import change_action
        r=run(self.a,self.c);review(self.a,self.c,r);proof=evidence(self.a,self.c,'forecast_review','Synthetic management priority and accountable owner')
        priority=forecast.prioritize(self.a,self.c.pk,r.pk,'Finance','FOLLOWUP-1','Confirm expected receipt date',self.a.pk,timezone.now()+timedelta(days=2),proof.pk,'Explicit priority, not authority to pay',rev(self.c))
        self.assertEqual(priority.action.current.owner_id,self.a.pk);self.assertEqual(priority.review.run_id,r.pk)
        change_action(self.a,self.c.pk,priority.action_id,'complete',proof.pk,'Actual follow-up completed',rev(self.c),1);priority.action.refresh_from_db();self.assertEqual(priority.action.current.status,'completed')
        self.assertEqual(priority.action.reference,'FOLLOWUP-1')
    def test_priority_cannot_infer_owner_or_role_from_administrator(self):
        from django.utils import timezone
        r=run(self.a,self.c);review(self.a,self.c,r);proof=evidence(self.a,self.c,'forecast_review','Synthetic invalid priority')
        with self.assertRaises(ValidationError):forecast.prioritize(self.a,self.c.pk,r.pk,'Finance','BAD','No inferred owner',None,timezone.now(),proof.pk,'No owner supplied',rev(self.c))
        Grant.objects.filter(case=self.c,user=self.a,action='action.own').update(active=False)
        with self.assertRaises(ValidationError):forecast.prioritize(self.a,self.c.pk,r.pk,'Finance','BAD','Forbidden owner',self.a.pk,timezone.now(),proof.pk,'Owner grant withdrawn',rev(self.c))
    def test_roll_forward_explicit_cancellation_preserves_original_expected_history(self):
        with patch('django.utils.timezone.localdate',return_value=date(2026,9,21)):
            r=run(self.a,self.c);review(self.a,self.c,r)
        v=payload(self.a,self.c);v['items']=[];v['rollover']=[{'key':i['key'],'disposition':'cancel','reason':'Explicit cancellation of forecast assumption only'} for i in r.scenario.payload['items']]
        s=scenario(self.a,self.c,v,parent=r);out=forecast.prepare(self.a,self.c.pk,s.pk,rev(self.c));review(self.a,self.c,out)
        self.assertEqual(len(r.scenario.payload['items']),2);self.assertEqual(out.result['items'],[]);self.assertFalse(out.result['execution_authorized'])
    def test_forecast_projection_can_preserve_existing_finance_reporting_namespace(self):
        from django.conf import settings
        base=json.loads((settings.BASE_DIR/'fixtures/finance-analysis.json').read_text(encoding='utf-8'))['projection']
        for a in base['audiences']:a.update(columns=['actual'],charts=False)
        extra=json.loads((settings.BASE_DIR/'fixtures/finance-forecast.json').read_text(encoding='utf-8'))['projection']
        p=policy(self.a,self.c,'D10.audience_projection_rules',dict(base,**extra));from apps.policy.services import reference_values
        value=reference_values(p)[0];self.assertEqual(value['audiences'],base['audiences']);self.assertEqual(value['forecast'],extra['forecast'])
    def test_direct_commands_require_current_finance_read_as_well_as_action(self):
        r=run(self.a,self.c);a=actual(self.a,self.c);Grant.objects.filter(case=self.c,user=self.a,action='finance.read').update(active=False)
        with self.assertRaises(PermissionDenied):match(self.a,self.c,r.scenario,a)
        with self.assertRaises(PermissionDenied):review(self.a,self.c,r)
    def test_historical_review_survives_old_reviewer_withdrawal_but_new_review_still_requires_authority(self):
        with patch('django.utils.timezone.localdate',return_value=date(2026,9,21)):
            old=run(self.a,self.c);review(self.a,self.c,old)
        Grant.objects.filter(case=self.c,user=self.a,action='finance.forecast.review').update(active=False)
        v=payload(self.a,self.c);v['items']=copy.deepcopy(old.scenario.payload['items'])
        for item in v['items']:item['expected_on']=v['as_of']
        v['rollover']=[{'key':i['key'],'disposition':'carry','reason':'Explicit revised assumption with fresh opening'} for i in v['items']]
        s=scenario(self.a,self.c,v,parent=old);r=forecast.prepare(self.a,self.c.pk,s.pk,rev(self.c))
        with self.assertRaises(PermissionDenied):review(self.a,self.c,r)
        Grant.objects.filter(case=self.c,user=self.a,action='finance.forecast.review').update(active=True)
        review(self.a,self.c,r);self.assertEqual(forecast.approved(r).verdict,'approve')

class ForecastSettlementIntegrationTests(TestCase):
    def test_verified_receipt_uses_month_end_lagos_day(self):
        from apps.finance import month_end
        from .helpers import setup_case
        from .settlement_helpers import configured, receipt
        a, c = setup_case()
        configured(a, c)
        reported, lot = receipt(a, c, received_at='2026-12-01T00:30:00+02:00')
        self.assertEqual(month_end.cash_received(a, c, '2026-11'), [('NGN', 'gross_including_tax', lot.amount)])
        self.assertEqual(month_end.cash_received(a, c, '2026-12'), [])

        def capture(day):
            data = dict(entity='synthetic-company', account='account-1', currency='NGN', basis='gross_cash',
                        source=reported.source, transaction=reported.transaction_ref, direction='inflow',
                        amount='50.00', occurred_on=day)
            proof = evidence(a, c, 'forecast_actual', json.dumps(data))
            return forecast.capture_actual(a, c.pk, proof.pk, rev(c), lot.pk)

        with self.assertRaisesMessage(ValidationError, 'differs from exact verified cash lot'):
            capture('2026-12-01')
        recorded = capture('2026-11-30')
        self.assertEqual(recorded.lot_id, lot.pk)
        self.assertEqual(recorded.payload['occurred_on'], '2026-11-30')

    def test_stored_accepted_correction_is_current_until_another_correction(self):
        from . import correction_helpers as fixes
        from .forecast_helpers import configure
        from apps.finance import forecast_gaps
        a, c, _, issue, e = fixes.fixture(identity=True)
        fixes.apply(a, c, fixes.note(a, c, issue, e), e)
        configure(a, c)
        value = payload(a, c)
        value['items'][0].update(kind='receivable', issue_id=issue.pk, amount='20', source_ref='invoice')
        calculation = run(a, c, value)
        calculation.refresh_from_db()
        pairs = calculation.manifest['receivables']['applied_corrections']
        self.assertEqual(len(pairs), 1)
        self.assertIsInstance(pairs[0], list)
        signed = review(a, c, calculation)
        self.assertEqual(forecast.approved(calculation), signed)
        changed = copy.deepcopy(calculation.manifest)
        changed['receivables']['applied_corrections'][0].reverse()
        with self.assertRaises(ValidationError):
            forecast_gaps.require_current_activity(calculation, changed, calculation.result)
        fixes.apply(a, c, fixes.note(a, c, issue, e, amount='1.00', reference='NOTE-2'), e)
        with self.assertRaisesMessage(ValidationError, 'activity changed'):
            forecast.approved(calculation)
        self.assertFalse(forecast.approval_stands(calculation))  # the invoice now has less open
        with self.assertRaises(ValidationError):
            review(a, c, calculation)

    def test_corrected_receivables_and_current_cash_successor_are_real_inputs(self):
        from .correction_helpers import fixture as corrected_fixture,note as legal_note,apply as apply_note,successor,review as correction_review
        from .forecast_helpers import configure
        from .settlement_helpers import receipt
        from apps.finance import cash,cash_successors
        a,c,cov,issue,e=corrected_fixture(identity=True);apply_note(a,c,legal_note(a,c,issue,e),e);configure(a,c)
        v=payload(a,c);v['items'][0].update(kind='receivable',issue_id=issue.pk,amount='27.25',source_ref='canonical-invoice')
        s=scenario(a,c,v);r=forecast.prepare(a,c.pk,s.pk,rev(c));self.assertEqual(r.result['items'][0]['residual'],'27.25')
        too_much=copy.deepcopy(v);too_much['items'][0]['amount']='32.25'
        with self.assertRaisesMessage(ValidationError,'corrected receivable'):scenario(a,c,too_much)
        # This integration requires a same-business-day source. The generic
        # receipt helper intentionally defaults to a prior UTC hour, which can
        # predate the current Lagos forecast cutoff near midnight.
        from django.utils import timezone
        reported,lot=receipt(a,c,received_at=timezone.localtime().isoformat())
        def imported(l):
            value=cash.lot_payload(l);doc={'entity':'synthetic-company','account':'account-1','currency':value['currency'],'basis':'gross_cash','source':value['source'],'transaction':value['transaction_ref'],'direction':'inflow','amount':str(l.amount),'occurred_on':value['received_at'][:10]}
            proof=evidence(a,c,'forecast_actual',json.dumps(doc));return forecast.capture_actual(a,c.pk,proof.pk,rev(c),l.pk)
        # An explicitly prior-day verified cash source remains ineligible for
        # this current-day forecast, regardless of UTC/local midnight overlap.
        from datetime import timedelta
        _,prior_lot=receipt(a,c,ref='prior-business-day',received_at=(timezone.localtime()-timedelta(days=1)).isoformat())
        prior_actual=imported(prior_lot)
        with self.assertRaisesMessage(ValidationError,'predates original forecast cut-off'):
            match(a,c,s,prior_actual,'10',op='PRIOR-DAY-REJECTED')
        self.assertEqual(forecast.matched(s,'receipt-1'),0)
        old=imported(lot);m=match(a,c,s,old,'10');cash.reverse(a,c.pk,'lot',lot.pk,'Finance',e['cash_correction'].pk,'Full source correction',rev(c))
        held=forecast.prepare(a,c.pk,s.pk,rev(c));self.assertIsNone(held.result['periods'][0]['closing'])
        request=successor(a,c,lot,e,'40');correction_review(a,c,request,e,'cash');accepted=cash_successors.apply(a,c.pk,request.pk,'Finance',rev(c));new=imported(accepted.lot)
        self.assertEqual(new.supersedes_id,old.pk)
        from apps.finance import forecast_gaps
        pending = forecast.prepare(a, c.pk, s.pk, rev(c))
        self.assertIn(forecast.REVERSED, pending.result['findings'])
        self.assertNotIn(old.pk, [row['id'] for row in pending.result['actuals']])
        self.assertNotIn('unchecked', [g['key'] for g in forecast_gaps.missing(pending)])
        proof=evidence(a,c,'forecast_match','Explicit source reversal reconciled');forecast.unmatch(a,c.pk,m.pk,proof.pk,'Reversed predecessor actual',rev(c));match(a,c,s,new,'10',op='SUCCESSOR-MATCH')
        self.assertEqual(forecast.matched(s,'receipt-1'),10);self.assertEqual(forecast.residual(s,s.payload['items'][0]),__import__('decimal').Decimal('17.25'))

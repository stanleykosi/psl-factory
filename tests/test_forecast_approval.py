"""The Finance Lead takes the month's cash forecast from start to approval (design engineer, 24 Dec 2026, P77).

Real services and PostgreSQL. QuickBooks is never called: the month's read is stored as the report preparation stores it. Every name and
amount is made up.
"""
import io
import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.documents.models import PublicationReceipt
from apps.finance import forecast, forecast_documents, forecast_gaps, month_forecast, reviewers
from apps.finance.models import ForecastScenario
from apps.finance.report_models import ReportLedgerReading
from apps.policy import forecast_method
from apps.policy.services import register_reference, resolve, reference_values
from apps.workflows import factory, factory_forecast

from tests import test_bid_assignment_work as bid

from .billing_helpers import evidence, policy
from . import settlement_helpers as settlement
from .forecast_helpers import publication
from .helpers import activate, rev
from .test_finance_month_forecast import PERIOD, START, TODAY, MonthForecastBase, account, books

LAST = forecast.approve_by(START.isoformat())


class ForecastApprovalTests(MonthForecastBase):
    def setUp(self):
        real = settlement.draft

        def draft(*args, **kwargs):
            # The sample invoice is due yesterday. On the 1st that is before the forecast starts, so date it from the 2nd.
            with patch('django.utils.timezone.localdate', return_value=max(TODAY, START + timedelta(days=1))):
                return real(*args, **kwargs)

        with patch.object(settlement, 'draft', draft):
            super().setUp()

    def configure(self):
        """Production's set-up: the standard method by its command, the reviewer by the Admin's button, the report's own rules."""
        a, c = self.admin, self.case
        owner = evidence(a, c, 'policy_decision', 'Synthetic explicit forecast policy decision')
        role = register_reference(a, c.pk, 'forecast:finance-role', 'schema:psl/role-assignment/v1', {'role': 'Finance', 'user_id': self.lead.pk}, owner.pk)
        activate(a, c, 'D05.role_principal_assignments', [role.ref], owner)
        # The made-up organisation is a synthetic one; the command itself is tested below on an operational one.
        forecast_method.put_in_force(c.tenant, synthetic=True)
        forecast_method.apply_to_existing_projects(c.tenant, synthetic=True)
        c.refresh_from_db()
        self.configure_profile(owner)

    def configure_profile(self, owner):
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import transition
        a, c = self.admin, self.case
        value = json.loads((settings.BASE_DIR / 'fixtures/factory-forecast.json').read_text(encoding='utf-8'))
        value.pop('classification')
        sender = getattr(self, 'sender', None)
        value.update(provider='synthetic_factory_v1', preparer_id=sender and sender.pk, executor_id=sender and sender.pk)
        self.enterContext(patch('apps.policy.execution_settings.organisation_setting', return_value=True))
        profile = draft_operator_policy(a, c.pk, 'OPS.factory_forecast_execution', value, owner.pk, timezone.now() - timedelta(seconds=1))
        transition(a, profile.pk, 'validated')
        transition(a, profile.pk, 'active')

    def name_reviewer(self):
        state = reviewers.state(self.admin, self.case)
        reviewers.set_missing(self.admin, self.case, {'missing': [r['key'] for r in state['rows'] if not r['set']],
                                                      'expected_lead_ids': state['lead_user_ids']})
        self.case.refresh_from_db()

    def post(self, work, action, user=None, **values):
        self.client.force_login(user or self.lead)
        state = self.client.get(f'/api/v1/work/{work.pk}/forecast').json()
        fields = {key: state[key] for key in ('expected_revision', 'case_revision', 'scenario_id')}
        return self.client.post(f'/api/v1/work/{work.pk}/forecast', {**fields, 'action': action, **values}, content_type='application/json')

    def name_releaser(self):
        """Stands in for PSL's undecided releaser: the workspace owner, who holds the publish right, in a second role the made-up rule names.
        The Finance role stays with one person, who is how the factory knows who prepares."""
        self.assign_roles(('Finance', self.lead), ('CEO', self.admin))
        self.name_audience()

    def assign_roles(self, *people):
        """A new version of who does what."""
        a, c = self.admin, self.case
        c.refresh_from_db()
        proof = evidence(a, c, 'policy_decision', 'Synthetic role decision')
        refs = [register_reference(a, c.pk, f'forecast:{role}-{user.pk}', 'schema:psl/role-assignment/v1', {'role': role, 'user_id': user.pk},
                                   proof.pk).ref for role, user in people]
        activate(a, c, 'D05.role_principal_assignments', refs, proof)

    def name_audience(self):
        """Who receives the cash forecast and which roles release it, on made-up terms."""
        a, c = self.admin, self.case
        c.refresh_from_db()
        projection = json.loads((settings.BASE_DIR / 'fixtures/finance-forecast.json').read_text(encoding='utf-8'))['projection']
        for row in projection['forecast']:
            row['publisher_roles'] = ['Finance', 'CEO']
        policy(a, c, 'D10.audience_projection_rules', projection)
        c.refresh_from_db()

    def ready_to_send(self):
        """A made-up named sender, the report template and the audience, so nothing in the set-up stops the internal version."""
        self.sender = self.admin
        self.configure_profile(evidence(self.admin, self.case, 'policy_decision', 'Synthetic named sender decision'))
        publication(self.admin, self.case)
        self.name_audience()

    def colleague(self, *actions):
        """A second real person, with their own grants on the case."""
        from django.contrib.auth import get_user_model
        from apps.identity.models import Grant
        user = get_user_model().objects.create_user('synthetic-colleague')
        for action in ('case.read', 'finance.read', *actions):
            Grant.objects.create(case=self.case, user=user, action=action)
        return user

    def withdraw(self, user, action, active=False):
        from apps.identity.models import Grant
        self.assertEqual(Grant.objects.filter(case=self.case, user=user, action=action).update(active=active), 1)

    def station(self, work, station, payload, user=None):
        read = self.stations(work)
        self.client.force_login(user or self.lead)
        return self.client.post(f'/api/v1/work/{work.pk}/station-record', {'station': station, 'expected_revision': read['expected_revision'],
                                'case_revision': read['case_revision'], 'payload': payload}, content_type='application/json')

    def drafted(self, savings='500.00', data=None):
        self.read(data or books(savings=savings))
        work = self.started()
        self.run_of(work)
        rows = [self.row(), *[self.row(what=f'Sample nothing {n}-{d}', direction=d, amount='0', why='None expected',
                                       expected_on=(month_forecast.period_start(month_forecast.months(PERIOD)[n]) + timedelta(days=9)).isoformat())
                              for n in (1, 2) for d in ('in', 'out')]]
        saved = self.save_inputs(work, {'changes': [], 'added': rows})
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        run = self.run_of(work)
        self.assertIsNotNone(run, work.finding)
        return work, run

    def approve(self, work, run, calculated_by=None):
        self.assertEqual(run.actor, calculated_by or getattr(self, 'sender', None) or self.lead)   # as production is set up, she approves the calculation that is her own
        response = self.post(work, 'review', run_id=run.pk, role='Finance', verdict='approve', reason='Checked the sample forecast.')
        self.assertEqual(response.status_code, 201, response.content[:500])
        return response

    # --- the reviewer ----------------------------------------------------------------------------------------------------------------

    def test_a_return_only_entry_does_not_configure_approval(self):
        matrix = {'finance': [{'purpose': purpose, 'role': 'Finance', 'actions': ['return']}
                              for purpose in reviewers.MATRIX_PURPOSES['forecast']]}
        with patch.object(reviewers, '_rule', return_value=(None, matrix)):
            self.assertTrue(reviewers.missing(self.case, 'forecast'))
            for entry in matrix['finance']:
                entry['actions'].append('approve')
            self.assertFalse(reviewers.missing(self.case, 'forecast'))

    def test_cash_forecasts_are_named_with_the_other_finance_reviews(self):
        rows = {r['key']: r for r in reviewers.state(self.admin, self.case)['rows']}
        self.assertEqual((rows['forecast']['label'], rows['forecast']['set']), ('Cash forecasts', False))
        self.name_reviewer()
        rows = {r['key']: r for r in reviewers.state(self.admin, self.case)['rows']}
        self.assertTrue(rows['forecast']['set'] and rows['forecast']['who'])
        matrix = reference_values(resolve('D05.decision_action_matrix', self.case).configuration)[0]
        named = {e['purpose'] for e in matrix['finance']}
        self.assertTrue({'forecast', 'forecast_rollover'} <= named)

    # --- approval and time -----------------------------------------------------------------------------------------------------------

    def test_as_production_is_set_up_the_approved_forecast_waits_for_who_sends_it(self):
        """The execution setting names no one, so the Finance Lead prepares and sends; she may not publish Finance documents."""
        publication(self.admin, self.case)
        self.name_releaser()
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual((work.status, work.finding), ('waiting', factory_forecast.SENDER_WAITS))
        self.assertEqual(self.stations(work)['internal_waits'], factory_forecast.SENDER_WAITS)
        # Sending out is a separate right she does not hold either.
        self.assertEqual(self.station(work, 'release', {}).status_code, 403)
        self.assertTrue(forecast.approval_stands(run))

    def test_an_approved_forecast_reads_as_approved_but_not_ready_on_the_monthly_page(self):
        self.name_releaser()
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        factory.run_until_wait(work.pk)
        card = self.card()
        self.assertEqual((card['state'], card['state_label'], card['tone'], card.get('finished')),
                         ('in_progress', 'Approved', 'positive', None))
        hub = self.client.get(f'/api/v1/finance/reports/{self.case.pk}/month/{PERIOD}').json()['hub']
        self.assertEqual(hub['ready']['reports'], 0)
        self.assertTrue(card['text'].startswith('Approved by '), card['text'])
        for word in ('native', 'exact', 'configured', 'digest', 'evidence', 'binding', 'readiness', 'In progress'):
            self.assertNotIn(word, card['text'])

    def test_an_approved_forecast_that_is_held_needs_attention_and_counts_as_no_ready_report(self):
        self.name_releaser()
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        factory.run_until_wait(work.pk)
        before = self.card()
        for status in ('blocked', 'owner_needed', 'configuration_needed'):
            type(work).objects.filter(pk=work.pk).update(status=status)
            card = self.card()
            self.assertEqual((card['state'], card['state_label'], card['tone'], card.get('finished')),
                             ('attention', 'Needs attention', 'warning', None), status)
            self.assertTrue(card['text'].startswith(before['text'].split(', ')[0] + ', '), card['text'])
            self.assertNotIn('It has not been sent yet.', card['text'])
            self.assertEqual(card['text'], before['text'])  # the reason it was waiting is still the reason

    def test_the_walk_from_start_to_the_roll_forward(self):
        # PSL has not said who sends the cash forecast: the workspace owner, who holds the publish right, stands in by name.
        self.sender = self.admin
        self.configure_profile(evidence(self.admin, self.case, 'policy_decision', 'Synthetic named sender decision'))
        publication(self.admin, self.case)
        self.name_releaser()
        self.name_reviewer()
        work, run = self.drafted()
        read = self.stations(work)
        self.assertEqual((read['hold'], read['provisional']), (None, False), read)
        self.approve(work, run, calculated_by=self.sender)
        released = self.station(work, 'release', {}, user=self.admin)
        self.assertEqual(released.status_code, 200, released.content[:500])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=work).count(), 1)
        cash = {'entity': run.scenario.payload['entity'], 'account': '1010', 'currency': run.scenario.payload['currency'], 'basis': 'gross_cash',
                'source': 'supplied-source', 'transaction': 'SAMPLE-1', 'direction': 'outflow', 'amount': '250',
                'occurred_on': START.isoformat()}
        with patch('django.utils.timezone.localdate', return_value=START + timedelta(days=12)):
            source = evidence(self.lead, self.case, 'forecast_actual', json.dumps(cash))
            captured = self.post(work, 'actual', evidence_id=source.pk, lot_id=None)
            self.assertEqual(captured.status_code, 201, captured.content[:500])
            proof = evidence(self.lead, self.case, 'forecast_actual_verification', json.dumps(cash))
            verified = self.post(work, 'verify', actual_id=captured.json()['record_id'], role='Finance', evidence_id=proof.pk)
            self.assertEqual(verified.status_code, 201, verified.content[:500])
            item = next(i['key'] for i in run.result['items'] if i['key'].startswith('added') and Decimal(i['amount']) == 250)
            matching = evidence(self.lead, self.case, 'forecast_match', 'Synthetic exact match.')
            matched = self.post(work, 'match', item_key=item, actual_id=captured.json()['record_id'], amount='250',
                                operation_key='SAMPLE-MATCH', evidence_id=matching.pk)
            self.assertEqual(matched.status_code, 201, matched.content[:500])
            left = self.stations(work)['unsettled']
            rolled = self.station(work, 'roll', {'start': (START + timedelta(days=14)).isoformat(), 'weeks': 13,
                                  'items': [{'key': i['key'], 'new_date': (START + timedelta(days=20)).isoformat(), 'why': 'Still expected'}
                                            for i in left[:1]]})
            # The new actual and match invalidate the released forecast even though its IDs still match.
            self.assertFalse(self.stations(work)['roll']['can_roll'])
            self.assertEqual(rolled.status_code, 422, rolled.content[:500])

    def test_a_sent_forecast_stays_sent_and_approved_after_a_setup_change(self):
        self.sender = self.admin
        self.configure_profile(evidence(self.admin, self.case, 'policy_decision', 'Synthetic named sender decision'))
        publication(self.admin, self.case)
        self.name_releaser()
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run, calculated_by=self.sender)
        self.assertEqual(self.station(work, 'release', {}, user=self.admin).status_code, 200)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        method = resolve(forecast.METHOD, self.case).configuration
        policy(self.admin, self.case, forecast.METHOD, reference_values(method)[0])
        state = self.stations(work)
        self.assertEqual((state['approval_current'], state['approve_again'], state['stage'], state['release']['for_this_forecast'],
                          state['roll']['can_roll']), (True, None, 'complete', True, False), state)
        from apps.workflows.finance_forecast_records import NO_ROLL_AFTER_SENDING
        self.assertEqual(state['roll']['hold'], NO_ROLL_AFTER_SENDING)
        refused = self.station(work, 'roll', {'start': (START + timedelta(days=14)).isoformat(), 'weeks': 13, 'items': []})
        self.assertEqual(refused.status_code, 422, refused.content[:500])
        self.assertIn('Start next month', refused.content.decode())
        card = self.card()
        self.assertEqual((card['state'], card['text'].startswith('Reviewed by ') or card['text'].startswith('Verified ')), ('ready', True), card)
        with self.assertRaises(ValidationError):
            factory_forecast.verify(work, self.sender)

    def test_the_approval_holds_on_later_days_and_lapses_when_a_record_changes(self):
        self.name_reviewer()
        work, run = self.drafted()
        with patch('django.utils.timezone.localdate', return_value=START + timedelta(days=20)):
            self.assertIsNone(forecast_gaps.hold(run))
            self.approve(work, run)
            self.assertTrue(forecast.approval_stands(run))
        with patch('django.utils.timezone.localdate', return_value=START + timedelta(days=75)):
            forecast.approved(run)   # the calendar alone takes nothing away
        saved = self.save_inputs(work, {'changes': [], 'added': [self.row(amount='300')]})
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        newer = self.run_of(work)
        self.assertNotEqual(newer.pk, run.pk)
        with self.assertRaises(ValidationError):
            forecast.approved(run)
        self.assertFalse(forecast.approval_stands(newer))

    def test_corrected_opening_invalidates_approval_but_permits_return_and_rejection(self):
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        self.read(books(savings='500.0'))
        self.assertTrue(forecast.approval_stands(run))
        self.read(books(savings='510.00'))
        self.read(books(complete=False))
        self.assertFalse(forecast.approval_stands(run))
        state = self.stations(work)
        self.assertFalse(state['approval_current'])
        self.assertIsNone(state['review'])
        self.assertFalse(state['release']['can_release'])
        self.assertEqual(state['decisions']['approve'], [])
        from types import SimpleNamespace
        from apps.agents import chat_line_finance
        panel = self.client.get(f'/api/v1/work/{work.pk}/forecast').json()
        self.assertEqual(panel['decisions'], state['decisions'])
        self.assertEqual(chat_line_finance.describe(SimpleNamespace(facts=[]), chat_line_finance.FORECAST, panel), ['return', 'reject'])
        for verdict in ('return', 'reject'):
            self.assertIn('Finance', state['decisions'][verdict])

    def test_corrected_books_redraft_same_work_without_reusing_approval(self):
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        self.read(books(savings='510.00'))
        self.assertEqual(self.card()['action']['kind'], 'start')
        fresh = self.started()
        self.assertEqual(fresh.pk, work.pk)
        updated = self.run_of(fresh)
        self.assertNotEqual(updated.scenario_id, run.scenario_id)
        self.assertEqual(Decimal(updated.result['periods'][0]['opening']), Decimal('1510.00'))
        self.assertFalse(forecast.approval_stands(updated))
        self.assertIsNotNone(forecast.latest_review(run))
        self.assertEqual(self.started().source_head_id, fresh.source_head_id)

    # --- an approved forecast stays approved (design engineer, Dec 2026) ---------------------------------------------------------------

    def assert_stands_but_waits(self, work, run):
        """Approved on the page, refused by the strict check, and said in plain words."""
        self.assertTrue(forecast.approval_stands(run))
        with self.assertRaises((ValidationError, PermissionDenied)):
            forecast.approved(run)
        state = self.stations(work)
        self.assertEqual((state['approval_current'], state['review']['verdict'], state['approve_again'], state['release']['can_release']),
                         (True, 'approve', forecast.APPROVE_AGAIN, False), state)
        self.assertIn('Finance', state['decisions']['approve'])
        for word in ('native', 'exact', 'configured', 'digest', 'evidence', 'binding', 'readiness'):
            self.assertNotIn(word, state['approve_again'])

    def assert_approved_again(self, work, run):
        read = self.client.get(f'/api/v1/work/{work.pk}/forecast').json()
        response = self.post(work, 'review', run_id=read['run_id'], role='Finance', verdict='approve', reason='Approved again.')
        self.assertEqual(response.status_code, 201, response.content[:500])
        work.refresh_from_db()
        fresh = factory_forecast.calculation(work, self.lead)
        self.assertEqual(fresh.scenario_id, run.scenario_id)          # nothing redrafted
        forecast.approved(fresh)
        state = self.stations(work)
        self.assertEqual((state['approval_current'], state['approve_again']), (True, None), state)
        return fresh

    def test_a_setup_change_leaves_the_approval_and_asks_again_before_sending(self):
        self.ready_to_send()
        self.name_releaser()
        self.name_reviewer()
        work, run = self.drafted()
        self.assertEqual(self.stations(work)['approve_by'], LAST.isoformat())
        self.approve(work, run)
        self.assertIsNone(self.stations(work)['approve_by'])
        # A new version of the forecast method with the same values.
        method = resolve(forecast.METHOD, self.case).configuration
        policy(self.admin, self.case, forecast.METHOD, reference_values(method)[0])
        self.assert_stands_but_waits(work, run)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.finding, forecast.APPROVE_AGAIN)
        self.assertIn(forecast.APPROVE_AGAIN, self.card()['text'])
        self.assertNotEqual(self.assert_approved_again(work, run).pk, run.pk)

    def test_a_role_saved_again_or_a_withdrawn_reviewer_leaves_the_approval(self):
        self.ready_to_send()
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        self.name_releaser()                                            # saves the Finance role assignment again
        self.assert_stands_but_waits(work, run)
        self.assertEqual(self.assert_approved_again(work, run).pk, run.pk)
        self.lead.is_active = False
        self.lead.save(update_fields=['is_active'])
        self.assertTrue(forecast.approval_stands(run))
        with self.assertRaises((ValidationError, PermissionDenied)):
            forecast.approved(run)

    def test_a_reworded_gap_keeps_a_provisional_approval_and_shows_what_was_signed(self):
        self.name_reviewer()
        self.read(books(savings='500.00'))
        work = self.started()
        self.run_of(work)
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': [self.row()]}).status_code, 200)
        run = self.run_of(work)
        self.approve(work, run)
        signed = self.stations(work)
        self.assertTrue(signed['provisional'] and signed['not_in'])
        words = forecast_gaps._item
        with patch.object(forecast_gaps, '_item', lambda key, what, instead: words(key, 'New words: ' + what, 'Reworded.')):
            self.assertNotEqual(forecast_gaps.missing(run), signed['not_in'])
            self.assertTrue(forecast.approval_stands(run))
            forecast.approved(run)
            self.assertEqual(self.stations(work)['not_in'], signed['not_in'])

    def test_connecting_the_same_company_again_or_an_empty_account_is_not_a_change(self):
        from apps.core.services import event
        from apps.finance import intuit_connection as oauth
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)

        def connected():
            event(self.admin, self.case, 'finance.intuit_connected', **oauth._consent_identity(self.case, oauth.options(), self.connection))

        connected()
        self.connection.generation = uuid.uuid4()
        self.connection.save(update_fields=['generation'])
        connected()
        data = books(savings='500.00')
        data['accounts'] = [dict(data['accounts'][0], name='Renamed operating account'), *data['accounts'][1:],
                            account('9', '1030', 'Sample unused account', 'Bank', '0.00')]
        self.read(data)
        self.assertFalse(month_forecast.opening_changed(run.scenario))
        self.assertTrue(forecast.approval_stands(run))
        data['accounts'][-1] = account('9', '1030', 'Sample new account', 'Bank', '5.00')
        self.read(data)
        self.assertTrue(month_forecast.opening_changed(run.scenario))
        # Another company's reading is never taken for the same books.
        self.read(books(savings='500.00'))
        self.assertFalse(month_forecast.opening_changed(run.scenario))
        with patch.dict('os.environ', PSL_QBO_REALM_ID='999999999'):
            self.assertTrue(month_forecast.opening_changed(run.scenario))

    def test_a_redraft_keeps_what_she_typed_to_use_again(self):
        self.name_reviewer()
        work, run = self.drafted()
        item = next(i for i in run.result['items'] if not i['key'].startswith('added'))
        saved = self.save_inputs(work, {'changes': [{'key': item['key'], 'amount': '1.00', 'why': 'Part payment agreed'}]})
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        self.run_of(work)
        self.read(books(savings='510.00'))
        fresh = self.started()
        updated = self.run_of(fresh)
        state = self.stations(fresh)
        earlier = {r['label'] if r['added'] else r['key']: r for r in state['earlier']['rows']}
        self.assertEqual((earlier['Sample office rent']['amount'], earlier['Sample office rent']['why'], earlier['Sample office rent']['usable']),
                         ('250', 'Due under the sample lease', True))
        self.assertEqual((Decimal(earlier[item['key']]['amount']), earlier[item['key']]['why']), (Decimal('1'), 'Part payment agreed'))
        # Read only: nothing typed is in the new figures until she saves it.
        self.assertEqual([i for i in updated.result['items'] if i['key'].startswith('added')], [])
        self.assertEqual(next(i for i in updated.result['items'] if i['key'] == item['key'])['amount'], item['amount'])

    def test_owed_account_balance_currency_and_classification_invalidate_approval(self):
        self.name_reviewer()
        data = books(savings='500')
        data['accounts'] += [account('4', '1100', 'Debtors', 'Accounts Receivable', '7000'),
                             account('5', '2100', 'Creditors', 'Accounts Payable', '-500'),
                             account('6', '2110', 'Other payable', 'Other', '-100')]
        work, run = self.drafted(data=data)
        self.approve(work, run)
        self.read(dict(data, accounts=list(reversed(data['accounts']))))
        self.assertTrue(forecast.approval_stands(run))
        for index, change in [(3, {'closing': '4000'}), (4, {'closing': '-400'}), (4, {'currency': 'USD'}),
                              (3, {'type': 'Other'})]:
            rows = list(data['accounts'])
            rows[index] = dict(rows[index], **change)
            self.read(dict(data, accounts=rows))
            self.assertFalse(forecast.approval_stands(run), change)
        # A name is not a figure: the account is matched by its id.
        rows = list(data['accounts'])
        rows[5] = dict(rows[5], name='Other receivable')
        self.read(dict(data, accounts=rows))
        self.assertTrue(forecast.approval_stands(run))

    def test_an_account_reclassified_into_bank_or_owed_is_a_change(self):
        self.name_reviewer()
        data = books(savings='500')
        data['accounts'] += [account('4', '1300', 'Sample clearing', 'Other Current Asset', '700')]
        work, run = self.drafted(data=data)
        self.approve(work, run)
        for kind in ('Bank', 'Accounts Receivable', 'Accounts Payable'):
            rows = list(data['accounts'])
            rows[3] = dict(rows[3], type=kind)
            self.read(dict(data, accounts=rows))
            self.assertFalse(forecast.approval_stands(run), kind)
            with self.assertRaisesMessage(ValidationError, 'balances in the books changed'):
                forecast.approved(run)

    def with_unverified_receipt(self):
        """A receipt awaiting its check, added to what the calculation reads while `on` is set. It moves no figure."""
        on = []
        real = forecast.calculate

        def calculate(*args, **kwargs):
            manifest, result = real(*args, **kwargs)
            if on:
                result['queues']['reported_unverified'] = [{'receipt': 1}]
            return manifest, result

        self.enterContext(patch.object(forecast, 'calculate', calculate))
        return on

    def change_method_version(self, **values):
        method = resolve(forecast.METHOD, self.case).configuration
        policy(self.admin, self.case, forecast.METHOD, dict(reference_values(method)[0], **values))

    def approve_again_after_the_list_changed(self, before, after):
        self.ready_to_send()
        self.name_reviewer()
        arrived = self.with_unverified_receipt()
        arrived[:] = before
        work, run = self.drafted()
        self.approve(work, run)
        arrived[:] = after
        self.change_method_version()
        keys = ['reported_unverified'] if after else []
        state = self.stations(work)
        self.assertEqual((state['approve_again'], state['provisional'], [g['key'] for g in state['not_in']]),
                         (forecast.APPROVE_AGAIN, bool(after), keys), state)
        read = self.client.get(f'/api/v1/work/{work.pk}/forecast').json()
        review = dict(run_id=read['run_id'], role='Finance', verdict='approve', reason='Approved again.')
        # Without what is on screen now, the list seen is the earlier one, and so is it when an out-of-date page sends it.
        for sent in ({}, {'gaps_shown': ['reported_unverified'] if before else []}):
            response = self.post(work, 'review', **review, **sent)
            self.assertEqual(response.status_code, 422, response.content[:500])
            self.assertIn(forecast.GAPS_CHANGED, response.content.decode())
        response = self.post(work, 'review', **review, gaps_shown=keys)
        self.assertEqual(response.status_code, 201, response.content[:500])
        work.refresh_from_db()
        self.assertEqual(forecast_gaps.signed(factory_forecast.calculation(work, self.lead))[0], bool(after))

    def test_approving_again_shows_and_signs_a_gap_that_has_arrived(self):
        self.approve_again_after_the_list_changed([], [1])

    def test_approving_again_shows_and_signs_that_a_gap_has_closed(self):
        self.approve_again_after_the_list_changed([1], [])

    def test_a_second_reviewer_approves_again_what_the_preparer_worked_out(self):
        self.ready_to_send()
        second = self.colleague('factory.read', 'finance.forecast.review')
        self.assign_roles(('Finance', self.lead), ('Finance', second))
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        self.change_method_version()
        self.assertEqual(self.stations(work, second)['decisions']['approve'], ['Finance'])
        read = self.client.get(f'/api/v1/work/{work.pk}/forecast').json()
        response = self.post(work, 'review', user=second, run_id=read['run_id'], role='Finance', verdict='approve', reason='Approved again.')
        self.assertEqual(response.status_code, 201, response.content[:500])
        work.refresh_from_db()
        fresh = factory_forecast.calculation(work, self.lead)
        self.assertEqual((fresh.pk != run.pk, fresh.actor, forecast.approved(fresh).actor), (True, self.sender, second))

    def test_nobody_is_offered_to_approve_again_what_would_be_worked_out_in_their_own_name(self):
        self.ready_to_send()
        second = self.colleague('factory.read', 'finance.forecast.review', 'finance.forecast.calculate')
        self.assign_roles(('Finance', self.lead), ('Finance', second))
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        self.change_method_version()
        with patch.object(factory_forecast, 'works_out', return_value=second):
            self.assertEqual(self.stations(work, second)['decisions']['approve'], [])
            self.assertEqual(self.stations(work, self.lead)['decisions']['approve'], ['Finance'])

    def assert_held_from_approving_again(self, work, run, words):
        self.assertTrue(forecast.approval_stands(run))
        state = self.stations(work)
        self.assertEqual((state['decisions']['approve'], state['approve_again'], state['hold']), ([], forecast.APPROVE_AGAIN, words), state)
        for word in ('native', 'exact', 'configured', 'digest', 'evidence', 'binding', 'readiness'):
            self.assertNotIn(word, words)

    def test_a_method_that_no_longer_allows_gaps_holds_approving_again(self):
        from apps.policy.services import transition
        self.ready_to_send()
        self.name_reviewer()
        work, run = self.drafted(savings=None)
        self.approve(work, run)
        self.change_method_version(partial_publication='hold')
        self.assert_held_from_approving_again(work, run, forecast_gaps.NO_GAPS_ALLOWED)
        self.change_method_version(partial_publication='label_partial')
        self.assertEqual(self.stations(work)['decisions']['approve'], ['Finance'])
        transition(self.admin, resolve(forecast.METHOD, self.case).configuration.pk, 'revoked')
        self.assert_held_from_approving_again(work, run, forecast_gaps.NO_METHOD)

    def test_support_to_confirm_again_holds_approving_again(self):
        self.ready_to_send()
        self.name_reviewer()
        work, run = self.drafted()
        row = run.scenario.payload['items'][0]

        def confirm(previous):
            return forecast.record_support(self.lead, self.case.pk, run.scenario_id, row['key'], previous and previous.pk, row['evidence_id'],
                                           'reaffirmation', row.get('uncertainty', 'unknown'), None, 'Finance', 'Still current.', rev(self.case))

        support = confirm(None)
        run = self.run_of(work)
        self.approve(work, run)
        self.name_releaser()                                            # saves the Finance role assignment again
        self.assert_held_from_approving_again(work, run, forecast_gaps.SUPPORT_TO_CONFIRM)
        confirm(support)                                                # what the page asks for works
        self.assertEqual(self.stations(work)['decisions']['approve'], ['Finance'])
        self.assert_approved_again(work, run)

    def assert_no_approving_again(self, work, run, words):
        self.assertTrue(forecast.approval_stands(run))
        state = self.stations(work)
        self.assertEqual(state['decisions']['approve'], [], state)
        self.assertEqual((state['approval_current'], state['approve_again']), (True, words), state)
        self.assertIn(words, self.card()['text'])
        self.assertEqual(self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']['text'], words)
        with self.assertRaisesMessage(ValidationError, words):
            forecast.for_approval_again(self.lead, run, rev(self.case))

    def test_a_calculator_without_access_means_someone_else_saves_again(self):
        self.ready_to_send()
        self.name_reviewer()
        colleague = self.colleague('finance.forecast.calculate')
        self.read(books(savings='500.00'))
        work = self.started()
        self.run_of(work)
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': [self.row()]}).status_code, 200)
        scenario = ForecastScenario.objects.filter(case=self.case).order_by('-pk').first()
        # The second person works it out before the factory does, so the factory keeps that calculation.
        forecast.prepare(colleague, self.case.pk, scenario.pk, rev(self.case))
        run = self.run_of(work)
        self.assertEqual((run.actor, run.scenario.actor), (colleague, self.lead))
        self.approve(work, run, calculated_by=colleague)
        self.withdraw(colleague, 'finance.forecast.calculate')
        self.assert_no_approving_again(work, run, forecast.SAVE_AGAIN)
        self.assertNotIn('Give them that access', self.stations(work)['approve_again'])
        # What the message offers works: the Finance Lead changes an input and saves, and approves the new calculation.
        key = next(k for k in month_forecast.added_rows(run.scenario))
        saved = self.save_inputs(work, {'changes': [], 'added': [self.row(key=key, amount='260')]})
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        fresh = self.run_of(work)
        self.assertNotEqual(fresh.pk, run.pk)
        self.approve(work, fresh)
        self.assertIsNone(forecast.approve_again(fresh))

    def test_a_drafter_without_access_leaves_only_giving_it_back(self):
        self.ready_to_send()
        self.name_reviewer()
        colleague = self.colleague('factory.read', 'evidence.add', 'finance.forecast.capture')
        self.read(books(savings='500.00'))
        work = self.started()
        self.run_of(work)
        saved = self.save_inputs(work, {'changes': [], 'added': [self.row()]}, user=colleague)
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        run = self.run_of(work)
        self.assertEqual(run.scenario.actor, colleague)
        self.approve(work, run)
        self.withdraw(colleague, 'finance.forecast.capture')
        self.assert_no_approving_again(work, run, forecast.GIVE_ACCESS_BACK)
        # The Finance Lead holds every right, and neither saving again nor preparing from the monthly page gets past it.
        scenarios = ForecastScenario.objects.filter(case=self.case).count()
        key = next(k for k in month_forecast.added_rows(run.scenario))
        refused = self.save_inputs(work, {'changes': [], 'added': [self.row(key=key, amount='260')]})
        self.assertEqual(refused.status_code, 403, refused.content[:500])
        self.assertEqual(self.start().json()['work_id'], work.pk)
        self.assertEqual(ForecastScenario.objects.filter(case=self.case).count(), scenarios)
        self.assert_no_approving_again(work, run, forecast.GIVE_ACCESS_BACK)
        self.withdraw(colleague, 'finance.forecast.capture', active=True)
        self.assertIsNone(forecast.approve_again(run))

    def writer_of_the_intake(self, approve=True):
        """A calculated forecast, approved unless asked otherwise, whose sources a second person saved last."""
        self.ready_to_send()
        self.name_releaser()
        self.name_reviewer()
        colleague = self.colleague('factory.read', 'evidence.add', 'finance.forecast.capture')
        self.read(books(savings='500.00'))
        work = self.started()
        self.run_of(work)
        saved = self.save_inputs(work, {'changes': [], 'added': [self.row()]}, user=colleague)
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        run = self.run_of(work)
        self.assertEqual(work.source_head.created_by, colleague)
        if approve:
            self.approve(work, run)
        return colleague, work, run

    def roll_station(self, work):
        return self.station(work, 'roll', {'start': (START + timedelta(days=14)).isoformat(), 'weeks': 13, 'items': []})

    def test_no_release_while_whoever_wrote_the_intake_has_lost_access(self):
        from apps.workflows import finance_line_records as records
        colleague, work, run = self.writer_of_the_intake()
        self.withdraw(colleague, 'evidence.add')
        forecast.approved(run)          # the approval itself still passes; the intake's sources do not
        from apps.workflows.finance_forecast_records import SOURCES_LOST
        release = self.stations(work, self.admin)['release']
        self.assertEqual((release['can_release'], release['hold']), (False, SOURCES_LOST), release)
        refused = self.station(work, 'release', {}, user=self.admin)
        self.assertEqual(refused.status_code, 403, refused.content[:500])
        self.assertIsNone(records.latest(work, 'release'))

    def test_no_roll_forward_while_whoever_wrote_the_intake_has_lost_access(self):
        from apps.workflows import finance_line_records as records
        colleague, work, run = self.writer_of_the_intake()
        self.assertEqual(self.station(work, 'release', {}, user=self.admin).status_code, 200)
        self.assertTrue(self.stations(work)['roll']['can_roll'])
        self.withdraw(colleague, 'evidence.add')
        self.assertFalse(self.stations(work)['roll']['can_roll'])
        refused = self.roll_station(work)
        self.assertEqual(refused.status_code, 403, refused.content[:500])
        self.assertIsNone(records.latest(work, 'roll'))

    def test_no_new_intake_from_the_same_sources_while_its_writer_has_lost_access(self):
        colleague, work, run = self.writer_of_the_intake(approve=False)
        self.change_method_version()    # the unapproved calculation is stale, which is what lets the same sources be taken again
        self.withdraw(colleague, 'evidence.add')
        work.refresh_from_db()
        selected = json.loads(work.source_head.body)
        with self.assertRaises(PermissionDenied):
            factory_forecast.correct(self.admin, work.pk, work.revision, rev(self.case), selected, 'Taking the same sources again')

    def assert_set_up_reason_first(self, words):
        self.name_reviewer()
        arrived = self.with_unverified_receipt()
        work, run = self.drafted()
        self.approve(work, run)
        arrived[:] = [1]
        with self.assertRaises(ValidationError):
            forecast.approved(run)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.finding, words)
        card = self.card()
        self.assertIn(words, card['text'])
        self.assertNotIn(forecast.APPROVE_AGAIN, card['text'])
        state = self.stations(work)
        self.assertEqual((state['approval_current'], state['approve_again'], state['internal_waits'], state['decisions']['approve']),
                         (True, None, words, []), state)
        self.assertEqual(self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']['text'], words)
        return work, arrived

    def test_nobody_named_to_send_stays_the_reason(self):
        publication(self.admin, self.case)
        self.name_releaser()
        work, arrived = self.assert_set_up_reason_first(factory_forecast.SENDER_WAITS)
        # The person who releases it is not offered a release that would be refused.
        state = self.stations(work, self.admin)
        self.assertEqual((state['release']['configured'], state['release']['can_release'], state['internal_waits']),
                         (True, False, factory_forecast.SENDER_WAITS), state)
        self.assertEqual(self.station(work, 'release', {}, user=self.admin).status_code, 422)
        arrived.clear()
        self.assertTrue(self.stations(work, self.admin)['release']['can_release'])

    def test_a_missing_report_template_stays_the_reason(self):
        self.assert_set_up_reason_first(forecast_documents.waits(self.case, {'template_id': None}))

    def test_replacing_approval_on_the_same_run_requires_another_release(self):
        from apps.agents.chat_scenarios import _current_parent
        from apps.identity.models import Grant
        from apps.policy.services import transition
        from apps.workflows import finance_forecast_records as records
        self.sender = self.admin
        self.configure_profile(evidence(self.admin, self.case, 'policy_decision', 'Synthetic named sender decision'))
        publication(self.admin, self.case)
        self.name_releaser()
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run, calculated_by=self.sender)
        released = self.station(work, 'release', {}, user=self.admin)
        self.assertEqual(released.status_code, 200, released.content[:500])
        self.assertTrue(records.released(work, run))
        self.assertTrue(_current_parent(run))
        access = Grant.objects.filter(case=self.case, user=self.admin, action='factory.read')
        self.assertEqual(access.update(active=False), 1)
        self.assertFalse(records.released(work, run))
        self.assertFalse(_current_parent(run))
        with self.assertRaisesMessage(ValidationError, 'Release the forecast'):
            records.roll_payload(self.lead, work, {})
        access.update(active=True)
        self.assertTrue(records.released(work, run))
        publish = Grant.objects.filter(case=self.case, user=self.admin, action='finance.publish')
        self.assertEqual(publish.update(active=False), 1)
        self.assertFalse(_current_parent(run))
        self.assertFalse(records.released(work, run))
        with self.assertRaisesMessage(ValidationError, 'Release the forecast'):
            records.roll_payload(self.lead, work, {})
        publish.update(active=True)
        self.assertTrue(records.released(work, run))
        self.approve(work, run, calculated_by=self.sender)
        self.assertFalse(records.released(work, run))
        self.assertFalse(self.stations(work)['roll']['can_roll'])
        with self.assertRaisesMessage(ValidationError, 'Release the forecast'):
            records.roll_payload(self.lead, work, {})
        self.assertFalse(_current_parent(run))
        self.assertEqual(self.station(work, 'release', {}, user=self.admin).status_code, 200)
        self.assertTrue(records.released(work, run))
        projection = resolve('D10.audience_projection_rules', self.case).configuration
        transition(self.admin, projection.pk, 'revoked')
        self.assertFalse(records.released(work, run))
        self.assertFalse(_current_parent(run))

    def test_new_template_is_discovered_on_unchanged_save(self):
        self.name_reviewer()
        work, run = self.drafted()
        self.approve(work, run)
        template, _ = publication(self.admin, self.case)
        saved = self.save_inputs(work, {'changes': []})
        self.assertEqual(saved.status_code, 200, saved.content[:400])
        work.refresh_from_db()
        self.assertEqual(factory_forecast.source(work, self.lead)[1]['template_id'], template.pk)
        newer = self.run_of(work)
        self.assertNotEqual(newer.pk, run.pk)
        # The page shows the new calculation, which nobody has approved; the old one can't be sent with the new template.
        self.assertFalse(forecast.approval_stands(newer))
        self.assertFalse(self.stations(work)['approval_current'])
        with self.assertRaises(ValidationError):
            forecast.approved(run)

    def test_template_selection_preserves_existing_support_and_root(self):
        self.name_reviewer()
        work, run = self.drafted()
        row = run.scenario.payload['items'][0]
        support = forecast.record_support(self.lead, self.case.pk, run.scenario_id, row['key'], None, row['evidence_id'],
                                          'reaffirmation', row.get('uncertainty', 'unknown'), None, 'Finance', 'Still current.', rev(self.case))
        cash = json.dumps({'entity': run.scenario.payload['entity'], 'account': '1010', 'currency': run.scenario.payload['currency'],
                           'basis': 'gross_cash', 'source': 'supplied-source', 'transaction': 'SAMPLE-2', 'direction': 'outflow',
                           'amount': '100', 'occurred_on': START.isoformat()})
        source = evidence(self.lead, self.case, 'forecast_actual', cash)
        actual = forecast.capture_actual(self.lead, self.case.pk, source.pk, rev(self.case))
        proof = evidence(self.lead, self.case, 'forecast_actual_verification', cash)
        forecast.verify_actual(self.lead, self.case.pk, actual.pk, 'Finance', proof.pk, rev(self.case))
        item = next(i['key'] for i in run.result['items'] if i['key'].startswith('added') and Decimal(i['amount']) == 250)
        matching = evidence(self.lead, self.case, 'forecast_match', 'Synthetic partial match.')
        forecast.match(self.lead, self.case.pk, run.scenario_id, item, actual.pk, '100', 'PARTIAL', matching.pk, rev(self.case))
        template, _ = publication(self.admin, self.case)
        saved = self.save_inputs(work, {'changes': []})
        self.assertEqual(saved.status_code, 200, saved.content[:400])
        work.refresh_from_db()
        scenario, selected = factory_forecast.source(work, self.lead)
        self.assertEqual((scenario.pk, selected['template_id']), (support.root_id, template.pk))
        updated = self.run_of(work)
        self.assertNotEqual(updated.pk, run.pk)
        self.assertEqual(updated.manifest['item_provenance'][row['key']]['support_id'], support.pk)
        self.assertEqual(updated.manifest['report_selection'], work.source_head_id)
        self.assertEqual(Decimal(next(i['residual'] for i in updated.result['items'] if i['key'] == item)), 150)
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': []}).status_code, 422)

    def test_private_balances_require_ledger_access_and_are_not_truncated(self):
        from apps.identity.models import Grant
        data = books(savings='500.00')
        data['accounts'] += [account(str(n), str(1200+n), f'Private customer {n}', 'Accounts Receivable', '7.00')
                             for n in range(4, 205)]
        self.read(data)
        work = self.started()
        self.run_of(work)
        self.assertEqual(len(self.stations(work)['in_books']), 201)
        # The Finance Lead has a role-based right even without a direct grant.
        # Use the fixture's direct-grant reader to remove just private ledger access.
        from apps.identity.services import can
        Grant.objects.filter(case=self.case, user=self.admin, action='ledger.private.read').update(active=False)
        self.assertTrue(can(self.admin, self.case, 'finance.read'))
        self.assertFalse(can(self.admin, self.case, 'ledger.private.read'))
        state = self.stations(work, self.admin)
        self.assertIsNotNone(state['inputs'])
        self.assertEqual(state['in_books'], [])
        self.assertNotIn('Private customer', json.dumps(state))

    def test_wrong_side_shortfall_and_names_cannot_cover_a_different_account(self):
        data = books(savings='500.00')
        data['accounts'] += [account(str(n), str(1200+n), 'Same', 'Accounts Receivable', '7000.00') for n in (4, 5)]
        self.read(data)
        work = self.started()
        self.run_of(work)
        rows = [self.row(what='Same', direction='in', amount='7000'),
                self.row(what='Same', direction='out', amount='7000', book_key='4'),
                self.row(what='Same', direction='in', amount='6999', book_key='4'),
                self.row(what='Renamed', direction='in', amount='7000', book_key='5')]
        response = self.save_inputs(work, {'changes': [], 'added': rows})
        self.assertEqual(response.status_code, 200, response.content[:400])
        self.assertEqual({b['key']: b['added'] for b in self.stations(work)['in_books']}, {'4': False, '5': True})

    def test_only_the_remainder_is_available_and_excess_blocks_approval(self):
        self.name_reviewer()
        data = books(savings='500.00')
        data['accounts'].append(account('4', '1200', 'Customer', 'Accounts Receivable', '7000.00'))
        self.read(data)
        work = self.started()
        self.run_of(work)
        partial = self.row(what='Part', direction='in', book_key='4', amount='3000')
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': [partial]}).status_code, 200)
        self.run_of(work)
        entry = self.stations(work)['in_books'][0]
        self.assertEqual((entry['balance'], entry['remaining'], entry['added'], entry['excess']), ('7000', '4000', False, False))
        excess = dict(partial, amount='7000')
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': [partial, excess]}).status_code, 200)
        run = self.run_of(work)
        entry = self.stations(work)['in_books'][0]
        self.assertTrue(entry['excess'])
        self.assertFalse(entry['added'])
        self.assertIn('3000', entry['note'])
        self.assertIn('exceeds', forecast_gaps.hold(run))
        self.assertIn('books_excess', [gap['key'] for gap in forecast_gaps.missing(run)])

    def test_the_last_day_to_approve_is_31_days_after_the_first_month_ends(self):
        for starts, last in (('2026-12-01', date(2027, 1, 31)), ('2027-01-01', date(2027, 3, 3)), ('2027-02-01', date(2027, 3, 31)),
                             ('2028-02-01', date(2028, 3, 31)), ('2026-12-15', date(2026, 12, 15))):
            self.assertEqual(forecast.approve_by(starts), last)
            for today, allowed in ((date.fromisoformat(starts) - timedelta(days=1), False), (date.fromisoformat(starts), True),
                                   (last, True), (last + timedelta(days=1), False)):
                with self.subTest(starts=starts, today=today), patch('django.utils.timezone.localdate', return_value=today):
                    self.assertIs(forecast.current_start(starts), allowed)

    def test_a_forecast_is_approved_on_the_last_day_and_the_approval_stays(self):
        self.name_reviewer()
        work, run = self.drafted()
        with patch('django.utils.timezone.localdate', return_value=LAST):
            self.assertIsNone(self.stations(work)['hold'])
            self.approve(work, run)
            self.assertEqual(self.run_of(work).pk, run.pk)   # approved as it was calculated, not calculated again
        with patch('django.utils.timezone.localdate', return_value=LAST + timedelta(days=1)):
            forecast.approved(run)

    def test_after_the_last_day_an_unapproved_forecast_is_held_with_the_reason(self):
        self.name_reviewer()
        work, run = self.drafted()
        with patch('django.utils.timezone.localdate', return_value=LAST + timedelta(days=1)):
            held = forecast_gaps.hold(forecast.prepare(self.lead, self.case.pk, run.scenario_id, rev(self.case)))
            self.assertIn(f'can no longer be approved: the last day was {LAST.day} {LAST:%B %Y}.', held)

    def test_a_forecast_with_gaps_is_approved_as_provisional_and_lists_them(self):
        self.name_reviewer()
        work, run = self.drafted(savings=None)
        read = self.stations(work)
        self.assertEqual((read['provisional'], read['hold']), (True, None), read)
        self.assertEqual(read['not_in'][0]['what'], 'Opening balance of a bank account')
        self.assertTrue(all(p['closing'] is None for p in run.result['periods']))
        self.approve(work, run)
        provisional, not_in = forecast_gaps.signed(run)
        self.assertTrue(provisional)
        self.assertEqual(not_in, read['not_in'])
        card = self.card()
        self.assertEqual((card['state'], card['state_label'], card['tone']), ('in_progress', 'Provisional', 'warning'))
        self.assertIn('Opening balance', card['text'])

    def test_after_the_last_day_the_forecast_can_still_be_returned_or_rejected(self):
        self.name_reviewer()
        work, run = self.drafted()
        with patch('django.utils.timezone.localdate', return_value=LAST + timedelta(days=1)):
            for verdict in ('return', 'reject'):
                self.case.refresh_from_db()
                recorded = forecast.review(self.lead, self.case.pk, run.pk, 'Finance', verdict, None, 'Out of date', rev(self.case))
                self.assertEqual(recorded.verdict, verdict)
            with self.assertRaises(ValidationError):
                forecast.review(self.lead, self.case.pk, run.pk, 'Finance', 'approve', None, 'Out of date', rev(self.case))

    def test_money_the_books_show_as_owed_is_a_gap_until_it_is_added(self):
        self.name_reviewer()
        data = books(savings='500.00')
        data['accounts'] += [account('4', '1200', 'Sample customers', 'Accounts Receivable', '7000.00'),
                             account('5', '2300', 'Sample tax payable', 'Other Current Liability', '-900.00')]
        work, run = self.drafted(data=data)
        read = self.stations(work)
        self.assertEqual((read['provisional'], [i['key'] for i in read['not_in']]), (True, ['books']), read)
        self.assertEqual(read['not_in'][0]['what'], 'Money the books show as owed in one account')
        added = self.row(book_key='4', what='Sample customers', direction='in', amount='7000', why='Expected from the books')
        kept = [{'key': i['key'], **self.row(what=i['label'], direction='out' if i['kind'] == 'outflow' else 'in', amount=i['amount'],
                                            expected_on=i['expected_on'], why=i['why'])} for i in read['inputs']['items'] if i['added']]
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': [*kept, added]}).status_code, 200)
        self.run_of(work)
        read = self.stations(work)
        self.assertEqual((read['provisional'], read['not_in']), (False, []), read)


class ForecastOpenCorrectionTests(TestCase):
    """An approved forecast with an invoice that has a correction still open: the approval stands, and it cannot be approved again yet."""

    def test_approving_again_shows_the_hold_and_offers_no_approve(self):
        from apps.finance import corrections
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import transition
        from apps.workflows.factory_forecast_sources import PROTOCOL
        from . import correction_helpers as fixes
        from .forecast_helpers import configure, payload, review, scenario

        a, c, _, issue, proof = fixes.fixture(identity=True)
        configure(a, c)
        template, _ = publication(a, c)
        value = payload(a, c)
        value['items'][0].update(kind='receivable', issue_id=issue.pk, amount='20', source_ref='invoice')
        chosen = scenario(a, c, value)
        owner = evidence(a, c, 'policy_decision', 'Synthetic scoped forecast factory preparation and delivery')
        profile = json.loads((settings.BASE_DIR / 'fixtures/factory-forecast.json').read_text(encoding='utf-8'))
        profile.pop('classification')
        profile.update(preparer_id=a.pk, executor_id=a.pk)
        configured = draft_operator_policy(a, c.pk, 'OPS.factory_forecast_execution', profile, owner.pk, timezone.now())
        transition(a, configured.pk, 'validated')
        transition(a, configured.pk, 'active')
        selected = {'protocol': PROTOCOL, 'scenario_id': chosen.pk, 'as_of': value['as_of'], 'months': value['months'],
                    'source_ids': sorted({chosen.evidence_id} | {r['evidence_id'] for r in value['items'] + value['openings']}),
                    'template_id': template.pk, 'audience': 'management'}
        work = factory_forecast.start(a, c.pk, 'FORECAST-1', selected, 'Sample cash forecast', rev(c))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        run = factory_forecast.calculation(work, a)
        review(a, c, run, release=False)
        note = fixes.note(a, c, issue, proof)
        fixes.review(a, c, note, proof)
        corrections.reserve(a, c.pk, note.pk, 'adjust', 'Finance', rev(c))
        self.assertTrue(forecast.approval_stands(run))

        self.client.force_login(a)
        response = self.client.get(f'/api/v1/work/{work.pk}/forecast-stations')
        self.assertEqual(response.status_code, 200, response.content[:500])
        state = response.json()
        self.assertEqual(state['decisions']['approve'], [], state)
        self.assertEqual(state['approve_again'], forecast.APPROVE_AGAIN, state)
        self.assertIn('correction still open', state['hold'] or '')
        self.assertIn('pending_corrections', [g['key'] for g in state['not_in']])


class ForecastMethodCommandTests(TestCase):
    """On the operational organisation the execution settings are tested on: a home workspace, a set-up account and a project."""

    setUp_organisation = bid.BidAssignmentWorkTests.setUp_organisation
    url = bid.BidAssignmentWorkTests.url
    read = bid.BidAssignmentWorkTests.read
    send = bid.BidAssignmentWorkTests.send
    draft = bid.BidAssignmentWorkTests.draft
    review = bid.BidAssignmentWorkTests.review
    in_force_rules = bid.BidAssignmentWorkTests.in_force_rules
    setUp = bid.BidAssignmentWorkTests.setUp
    fresh = bid.BidAssignmentWorkTests.fresh
    screen = bid.BidAssignmentWorkTests.screen
    post = bid.BidAssignmentWorkTests.post

    def command(self, **options):
        output = io.StringIO()
        call_command('apply_forecast_method', tenant='acme', stdout=output, **options)
        return output.getvalue()

    def test_unavailable_method_is_never_replaced_by_defaults(self):
        from apps.policy.services import Resolution
        for status in ('REVOKED', 'EXPIRED', 'INVALID'):
            with patch('apps.policy.services.resolve', return_value=Resolution(status, forecast.METHOD)):
                with self.assertRaisesMessage(ValidationError, status):
                    forecast_method.put_in_force('acme')

    def test_refusal_fails_command_even_with_a_legacy_output_encoding(self):
        from django.core.management.base import CommandError
        self.project.title = 'Project ₦'
        out = io.TextIOWrapper(io.BytesIO(), encoding='cp1252')
        with patch.object(forecast_method, 'apply_to_existing_projects', return_value=[(self.project, [], [], '')]):
            with self.assertRaisesMessage(CommandError, 'Projects refused: 1'):
                call_command('apply_forecast_method', tenant='acme', apply=True, stdout=out)
        out.flush()
        self.assertIn(b'not applied', out.buffer.getvalue())

    def test_the_command_lists_first_and_puts_the_method_in_force_without_hand_written_evidence(self):
        rule = 'D10.forecast_inclusion_rule_id'
        self.assertIn('Nothing was changed', self.command())
        self.assertNotEqual(resolve(rule, self.project).status, 'ACTIVE')
        applied = self.command(apply=True)
        self.project.refresh_from_db()
        found = resolve(rule, self.project)
        self.assertEqual(found.status, 'ACTIVE', applied)
        value = reference_values(found.configuration)[0]
        self.assertEqual((value['partial_publication'], value['oracles'][1]['expected']), ('label_partial', None))
        forecast.method(self.project)   # its check cases are the project's own
        self.assertIn('was already in force', self.command(apply=True))

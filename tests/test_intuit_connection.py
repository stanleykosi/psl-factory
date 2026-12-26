import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from adapters import intuit_oauth as provider, quickbooks_online
from apps.core.models import Case
from apps.finance import intuit_connection as oauth, quickbooks_read
from apps.finance.intuit_models import IntuitConnection
from apps.identity import staff
from apps.policy.ledger_validators import RULES
from tests.ledger_helpers import capture, fixture, policy
from tests.test_start_organisation import run

BASE = '/api/v1/setup/accounting-connection'
ORIGIN = 'https://factory.example'
CFG = {'PSL_QBO_ENVIRONMENT': 'sandbox', 'PSL_QBO_TENANT': 'test-tenant', 'PSL_QBO_SYNTHETIC': '1',
       'PSL_QBO_REALM_ID': '123', 'PSL_QBO_CLIENT_ID': 'sample-client', 'PSL_QBO_CLIENT_SECRET': 'sample-secret',
       'PSL_QBO_REDIRECT_URI': ORIGIN + oauth.CALLBACK}


def token_reply(access='sample-access', refresh='sample-refresh'):
    return dict(token_type='bearer', access_token=access, refresh_token=refresh, expires_in=3600,
                x_refresh_token_expires_in=8640000)


class GrantFixture:
    def setUp(self):
        self.enterContext(patch.dict('os.environ', CFG))
        self.enterContext(override_settings(ROOT_URLCONF='config.urls', CSRF_TRUSTED_ORIGINS=[ORIGIN]))
        out = run('--tenant', 'test-tenant', '--synthetic', '--admin-username', 'intuit-admin',
                  '--admin-name', 'Test Admin', '--admin-email', 'admin@example.test')
        self.admin = staff.accept(re.search(r'/staff/join#(\S+)', out).group(1), 'synthetic-password-2026!')
        run('--tenant', 'test-tenant', '--confirm-admin', self.admin.username, '--synthetic')
        self.client.force_login(self.admin)

    def start(self):
        response = self.client.post(BASE + '/authorize', {}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        url = urlsplit(response.json()['authorize_url'])
        self.assertEqual(url.scheme + '://' + url.netloc + url.path, provider.AUTHORIZE)
        fields = parse_qs(url.query)
        self.assertEqual(fields['scope'], [provider.SCOPE])
        self.assertEqual(fields['redirect_uri'], [CFG['PSL_QBO_REDIRECT_URI']])
        return {'state': fields['state'][0], 'code': 'consent-code', 'realmId': '123'}

    def connect(self):
        query = self.start()
        with patch.object(provider, 'fetch', side_effect=[token_reply(), {'CompanyInfo': {'CompanyName': 'Sample'}}]) as send:
            response = self.client.get(oauth.CALLBACK, query)
        self.assertEqual(response.url, oauth.SETUP + '?result=connected')
        exchange, company = [call.args[0] for call in send.call_args_list]
        self.assertEqual(exchange.full_url, provider.TOKEN)
        self.assertEqual(parse_qs(exchange.data.decode())['code'], ['consent-code'])
        self.assertEqual(company.full_url, 'https://sandbox-quickbooks.api.intuit.com/v3/company/123/companyinfo/123')
        self.assertEqual(company.get_header('Authorization'), 'Bearer sample-access')
        return query


class ConsentTests(GrantFixture, TestCase):
    @override_settings(ENVIRONMENT='production', DEBUG=False)
    def test_production_app_requires_a_vault_key_even_for_sandbox_consent(self):
        with patch.dict('os.environ', PSL_QBO_TOKEN_KEY='', PSL_QBO_TOKEN_KEY_FALLBACKS=''):
            self.assertFalse(oauth.ready(oauth.options()))
            with self.assertRaises(ValidationError):
                oauth.seal(IntuitConnection(), ['synthetic'])
            with patch.dict('os.environ', PSL_QBO_TOKEN_KEY='independent-key-'*3):
                self.assertTrue(oauth.ready(oauth.options()))
                self.assertTrue(oauth.seal(IntuitConnection(), ['synthetic']).startswith('v2.'))

    def test_vault_legacy_migration_and_key_rotation_preserve_grant(self):
        with patch.dict('os.environ', PSL_QBO_TOKEN_KEY='', PSL_QBO_TOKEN_KEY_FALLBACKS=''):
            self.connect()
        row = IntuitConnection.objects.get()
        expires = (row.access_until, row.refresh_until, row.generation)
        self.assertEqual(oauth.describe(self.admin, include_refresh=True)['refresh_until'], row.refresh_until)
        with patch.dict('os.environ', PSL_QBO_TOKEN_KEY='dedicated-first-key'*3):
            self.assertEqual(oauth.unseal(row)[0],'sample-access')
            oauth.reencrypt_connection(row.pk)
            row.refresh_from_db()
            self.assertTrue(row.sealed_tokens.startswith('v2.'))
        with patch.dict('os.environ', PSL_QBO_TOKEN_KEY='dedicated-second-key'*3,
                        PSL_QBO_TOKEN_KEY_FALLBACKS='dedicated-first-key'*3):
            oauth.reencrypt_connection(row.pk)
            row.refresh_from_db()
        with patch.dict('os.environ', PSL_QBO_TOKEN_KEY='dedicated-second-key'*3, PSL_QBO_TOKEN_KEY_FALLBACKS=''):
            self.assertEqual(oauth.unseal(row)[1],'sample-refresh')
            self.assertEqual(expires,(row.access_until,row.refresh_until,row.generation))
            self.assertFalse(oauth.ready(dict(oauth.options(),environment='production',synthetic=False)))

    def test_admin_role_and_session_csrf_required(self):
        outsider = Client(enforce_csrf_checks=True)
        self.assertEqual(outsider.get(BASE).status_code, 401)
        outsider.force_login(self.admin)
        self.assertEqual(outsider.post(BASE + '/authorize', {}, content_type='application/json').status_code, 403)
        self.client.force_login(get_user_model().objects.create_user('another-user'))
        for path in ('/authorize', '/disconnect'):
            self.assertEqual(self.client.post(BASE + path, {}, content_type='application/json').status_code, 403)
        self.assertEqual(self.client.get(BASE).status_code, 403)

    def test_status_records_only_what_the_connection_and_reads_hold(self):
        status = self.client.get(BASE).json()
        self.assertEqual((status['status'], status['can_manage'], status['sample']), ('disconnected', True, True))
        for key in ('company_name', 'connected_by', 'connected_at', 'access_until', 'disconnected_at', 'reads'):
            self.assertIsNone(status[key])
        self.assertFalse(status['waiting_at_intuit'])
        self.start()
        self.assertTrue(self.client.get(BASE).json()['waiting_at_intuit'])
        self.connect()
        status = self.client.get(BASE).json()
        self.assertEqual((status['company_name'], status['connected_by']), ('Sample', self.admin.get_full_name() or self.admin.username))
        connection = IntuitConnection.objects.get()
        self.assertEqual(oauth.describe(self.admin)['access_until'], connection.access_until)
        self.assertEqual(connection.refresh_until - connection.access_until, timedelta(seconds=8640000 - 3600))
        self.assertEqual(timezone.datetime.fromisoformat(status['refresh_until']).replace(microsecond=0),
                         connection.refresh_until.replace(microsecond=0))
        self.assertEqual(timezone.datetime.fromisoformat(status['access_until']).replace(microsecond=0),
                         connection.access_until.replace(microsecond=0))
        self.assertTrue(status['connected_at'])
        self.assertFalse(status['waiting_at_intuit'])
        self.assertEqual(status['reads'], {'invoices': None, 'company': None, 'receivables': None})
        with patch.object(provider, 'fetch', return_value={}):
            gone = self.client.post(BASE + '/disconnect', {}, content_type='application/json').json()
        self.assertEqual((gone['status'], gone['company_name'], gone['connected_at'], gone['reads']), ('disconnected', None, None, None))
        self.assertEqual(gone['disconnected_by'], status['connected_by'])
        self.assertTrue(gone['disconnected_at'])

    def test_a_member_who_is_not_an_admin_reads_status_but_cannot_change_it(self):
        self.connect()
        with patch.object(oauth.primary_roles, 'is_admin', return_value=False):
            status = self.client.get(BASE).json()
            self.assertEqual((status['can_manage'], status['status'], status['company_name']), (False, 'connected', 'Sample'))
            self.assertEqual((status['redirect_uri'], status['missing']), (None, []))
            for path in ('/authorize', '/disconnect'):
                self.assertEqual(self.client.post(BASE + path, {}, content_type='application/json').status_code, 403)
        self.assertEqual(IntuitConnection.objects.get().status, 'connected')

    def test_missing_key_is_an_explicit_hold(self):
        with patch.dict('os.environ', {'PSL_QBO_CLIENT_SECRET': ''}):
            self.assertEqual(self.client.get(BASE).json()['missing'], ['PSL_QBO_CLIENT_SECRET'])
            self.assertEqual(self.client.post(BASE+'/authorize', {}, content_type='application/json').status_code, 422)
        self.assertFalse(IntuitConnection.objects.exists())

    def test_state_expires_and_is_bound_to_the_starting_session_and_company(self):
        query = self.start()
        other = Client()
        other.force_login(self.admin)
        with patch.object(provider, 'fetch') as send:
            self.assertIn('result=invalid', other.get(oauth.CALLBACK, query).url)
            self.assertIn('result=invalid', self.client.get(oauth.CALLBACK, {**query, 'realmId': '555'}).url)
            self.assertIn('result=invalid', self.client.get(oauth.CALLBACK, query).url)
            query = self.start()
            IntuitConnection.objects.update(pending_until=timezone.now()-timedelta(minutes=1))
            self.assertIn('result=invalid', self.client.get(oauth.CALLBACK, query).url)
            query = self.start()
            self.assertIn('result=cancelled', self.client.get(oauth.CALLBACK, {'state': query['state'], 'error': 'access_denied'}).url)
            self.assertIn('result=invalid', self.client.get(oauth.CALLBACK, query).url)
            send.assert_not_called()

    def test_callback_rechecks_authority_and_company_read(self):
        query = self.start()
        self.admin.staffmembership_set.filter(active=True).update(active=False)
        with patch.object(provider, 'fetch') as send:
            self.assertIn('result=invalid', self.client.get(oauth.CALLBACK, query).url)
            send.assert_not_called()

    def test_unverified_company_cannot_read_and_has_a_revoke_path(self):
        query = self.start()
        with patch.object(provider, 'fetch', side_effect=[token_reply(), {}]):
            self.assertIn('result=failed', self.client.get(oauth.CALLBACK, query).url)
        self.assertEqual(self.client.get(BASE).json()['status'], 'revocation_pending')
        with patch.object(provider, 'fetch', return_value={}):
            self.assertEqual(self.client.post(BASE+'/disconnect', {}, content_type='application/json').json()['status'], 'disconnected')

    def test_replay_storage_and_revoke_retry(self):
        from apps.finance import report_ledger
        query = self.connect()
        row = IntuitConnection.objects.get()
        first = report_ledger.grant_tag(row.home, row)
        self.assertNotIn('sample-access', row.sealed_tokens)
        self.assertNotIn('sample-refresh', self.client.get(BASE).content.decode())
        with patch.object(provider, 'fetch') as send:
            self.assertIn('result=invalid', self.client.get(oauth.CALLBACK, query).url)
            send.assert_not_called()
        with patch.object(provider, 'fetch', side_effect=provider.ProviderError()):
            self.assertEqual(self.client.post(BASE+'/disconnect', {}, content_type='application/json').status_code, 422)
        self.assertEqual(self.client.get(BASE).json()['status'], 'revocation_pending')
        with patch.object(provider, 'fetch', return_value={}) as send:
            self.assertEqual(self.client.post(BASE+'/disconnect', {}, content_type='application/json').json()['status'], 'disconnected')
        self.assertEqual(send.call_args.args[0].full_url, provider.REVOKE)
        self.assertEqual(json.loads(send.call_args.args[0].data), {'token': 'sample-refresh'})
        row.refresh_from_db()
        self.assertEqual(row.sealed_tokens, '')
        self.connect()
        self.assertNotEqual(IntuitConnection.objects.get().generation, row.generation)
        current = IntuitConnection.objects.get()
        tags = report_ledger.company_grants(row.home, oauth.options())
        self.assertEqual(tags, {first, report_ledger.grant_tag(row.home, current)})
        # Both connection events retain the company even across a client change.
        self.assertTrue(tags <= report_ledger.company_grants(row.home, dict(oauth.options(), client='replacement')))
        self.assertTrue(tags.isdisjoint(report_ledger.company_grants(row.home, dict(oauth.options(), realm='456'))))


class ManagedInvoiceReadTests(GrantFixture, TransactionTestCase):
    def test_rotating_credentials_feed_the_existing_invoice_workflow(self):
        self.connect()
        row = IntuitConnection.objects.get()
        binding = quickbooks_read.binding('psl-oauth')
        generation = str(row.generation)
        IntuitConnection.objects.update(access_until=timezone.now())
        def worker():
            close_old_connections()
            try:
                return oauth.access_token(row.home, binding, generation)
            finally:
                connections.close_all()
        with patch.object(provider, 'fetch', return_value=token_reply('access-next','refresh-next')) as refresh:
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(list(pool.map(lambda _: worker(), range(2))), ['access-next']*2)
            refresh.assert_called_once()
            self.assertEqual(parse_qs(refresh.call_args.args[0].data.decode())['refresh_token'], ['sample-refresh'])
        other = Case.objects.create(tenant='other-organisation', title='Other', kind='project', synthetic=True)
        with self.assertRaises(ValidationError):
            oauth.access_token(other, binding, generation)
        f = fixture()
        f['v']['source'].update(realm='123', entity='Invoice', target_reference='42')
        f['v']['rules'].update(realm='123', entity='Invoice')
        policy(f, RULES, f['v']['rules'])
        lineage = capture(f)
        intent = quickbooks_read.reserve(f['actor'], f['case'].pk, lineage.pk, 'psl-oauth')
        def send(url, token):
            self.assertEqual(token, 'access-next')
            self.assertIn('/company/123/invoice/42?', url)
            return 200, 'application/json', b'{"Invoice":{"Id":"42","SyncToken":"1","TxnDate":"2026-12-11"}}'
        with patch.object(quickbooks_read, 'read', side_effect=lambda *a: quickbooks_online.read(*a, send=send)):
            evidence = quickbooks_read.execute(f['actor'], f['case'].pk, intent.pk)
        self.assertEqual(json.loads(evidence.body)['observation']['status'], 'observed_object')
        self.assertNotIn('access-next', evidence.body)
        IntuitConnection.objects.update(access_until=timezone.now())
        with patch.object(provider, 'fetch', side_effect=provider.ProviderError('invalid_grant')), self.assertRaises(ValidationError):
            oauth.access_token(row.home, binding, generation)
        self.assertEqual(self.client.get(BASE).json()['status'], 'reconnect_required')

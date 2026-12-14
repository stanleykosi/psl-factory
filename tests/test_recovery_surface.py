"""The isolated recovery application must survive removal of ordinary staff pages."""

import re
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.template import TemplateDoesNotExist
from django.template.loader import get_template, render_to_string
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import Resolver404, resolve, reverse

from apps.core.context import recovery_templates
from apps.core.forms import PolicyForm, ReferenceForm
from apps.core.models import Case
from apps.policy.role_forms import DelegationsForm, RoleAssignmentsForm
from apps.workflows import cold_recovery_views, domain_contract_views, native_finance_views, reconstitution_views
from apps.workflows.cold_recovery_models import ColdRecoveryPlan
from config import settings as operational

DIRECTORY = settings.BASE_DIR / 'config' / 'recovery' / 'templates'


@override_settings(ROOT_URLCONF='config.urls', TEMPLATES=operational.TEMPLATES)
class OperationalIsolationTests(SimpleTestCase):
    def test_operational_api_cannot_render_or_route_recovery(self):
        self.assertTrue(DIRECTORY.is_dir())
        for path in DIRECTORY.rglob('*.html'):
            name = path.relative_to(DIRECTORY).as_posix()
            with self.subTest(name=name), self.assertRaises(TemplateDoesNotExist):
                get_template(name)
        for url in ('/accounts/login/', '/accounts/logout/', f'/cases/{uuid4()}/cold-recovery/'):
            with self.subTest(url=url), self.assertRaises(Resolver404):
                resolve(url)


@override_settings(
    ROOT_URLCONF='config.cold_urls',
    TEMPLATES=recovery_templates(DIRECTORY),
    SESSION_COOKIE_NAME='psl_cold_session',
    CSRF_COOKIE_NAME='psl_cold_csrf',
    LOGIN_URL='/accounts/login/',
    LOGIN_REDIRECT_URL='/',
    LOGOUT_REDIRECT_URL='/accounts/login/',
    COLD_RECOVERY={},
    SECURE_SSL_REDIRECT=False,
    ALLOWED_HOSTS=['testserver'],
)
class RecoverySurfaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = uuid4().hex
        cls.actor = get_user_model().objects.create_user(username='recovery-fixture', password=cls.password)
        cls.case = Case.objects.create(tenant='fixture', kind='project', synthetic=True, title='Isolated <case>')

    def test_sign_in_sign_out_and_fresh_identity_boundary(self):
        client = Client(enforce_csrf_checks=True)
        login, logout = reverse('login'), reverse('logout')
        self.assertRedirects(client.get('/'), login + '?next=/', fetch_redirect_response=False)
        page = client.get(login)
        self.assertContains(page, 'Sign in to recovery')
        self.assertNotContains(page, 'password_reset')
        credentials = {'username': self.actor.username, 'password': self.password}
        self.assertEqual(client.post(login, credentials).status_code, 403)
        credentials['csrfmiddlewaretoken'] = client.cookies['psl_cold_csrf'].value
        self.assertRedirects(client.post(login, credentials), '/', fetch_redirect_response=False)
        self.assertIn('psl_cold_session', client.cookies)
        # A session cannot replace the separately provisioned control identity.
        self.assertEqual(client.get('/').status_code, 403)
        self.assertEqual(client.get(logout).status_code, 405)
        self.assertEqual(client.post(logout).status_code, 403)
        token = client.cookies['psl_cold_csrf'].value
        self.assertRedirects(client.post(logout, {'csrfmiddlewaretoken': token}), login)
        self.assertRedirects(client.get('/'), login + '?next=/', fetch_redirect_response=False)
        for path in ('/accounts/password_change/', '/accounts/password_reset/', '/api/v1/', '/factory/', '/sign-in'):
            with self.subTest(path=path), self.assertRaises(Resolver404):
                resolve(path)

    def render_page(self, template, **context):
        request = RequestFactory().get('/')
        request.user = self.actor
        html = render_to_string(template, context, request=request)
        self.assertIn('Isolated &lt;case&gt;', html)
        self.assertEqual(html.count('<form '), html.count('name="csrfmiddlewaretoken"'))
        ids = re.findall(r'\sid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        for target in re.findall(r'<label for="([^"]+)"', html):
            self.assertIn(target, ids)
        for url in re.findall(r'(?:href|action)="([^"]+)"', html):
            self.assertTrue(resolve(url).url_name)
        self.assertNotIn('<script', html)
        return html

    def test_recovery_case_index_and_native_commands(self):
        index = self.render_page('workflows/cold_home.html', cases=[self.case])
        self.assertIn(reverse('cold_recovery', args=[self.case.pk]), index)
        for name, commands in (
            ('cold_recovery', cold_recovery_views.commands(self.case)),
            ('reconstitution', reconstitution_views.commands(self.case)),
            ('domain_contracts', domain_contract_views.commands(self.case)),
            ('native_finance', native_finance_views.commands(self.case, self.actor)),
        ):
            with self.subTest(name=name):
                html = self.render_page(f'workflows/{name}.html', case=self.case, commands=commands,
                                        policy_status='MISSING')
                self.assertIn('MISSING', html)
                self.assertEqual(html.count('name="action"'), len(commands))
                for action, _, form in commands:
                    self.assertIn(f'name="action" value="{action}"', html)
                    for field in form.fields:
                        self.assertIn(f'id="recovery-{action}-{field}"', html)
                        self.assertIn(f'name="{field}"', html)

    def test_bound_command_reopens_and_shows_only_projected_archive_fields(self):
        commands = cold_recovery_views.commands(self.case, {'action': 'capture', 'reference': 'retain-me'})
        plan = ColdRecoveryPlan(pk=7, case=self.case, actor=self.actor, reference='fixture', version=1,
                                payload={'archive_sha256': 'a' * 64, 'source_body': 'PRIVATE BODY'})
        html = self.render_page('workflows/cold_recovery.html', case=self.case, commands=commands, plans=[plan])
        self.assertEqual(html.count('<details open>'), 1)
        self.assertIn('value="retain-me"', html)
        self.assertIn(reverse('cold_recovery_report', args=[self.case.pk, plan.pk]), html)
        self.assertIn('a' * 64, html)
        self.assertNotIn('PRIVATE BODY', html)

    def test_policy_drafts_keep_their_native_actions_and_version_specific_transitions(self):
        states = ('draft', 'validated', 'active', 'revoked', 'superseded')
        configs = [{'pk': n, 'current_state': state} for n, state in enumerate(states, 1)]
        html = self.render_page('policy.html', case=self.case, form=PolicyForm(), reference_form=ReferenceForm(),
                                role_form=RoleAssignmentsForm(self.case), delegation_form=DelegationsForm(self.case),
                                configs=configs)
        self.assertEqual(re.findall(r'name="action" value="([^"]+)"', html), [
            'reference', 'draft', 'roles_draft', 'delegations_draft', 'validated', 'active', 'revoked',
        ])
        self.assertEqual(re.findall(r'name="configuration" value="([^"]+)"', html), ['1', '2', '3'])

"""PostgreSQL workbench paging, bounded transfer and exact command regressions."""
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import RequestFactory

from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.documents import template_current as current, template_lists as lists
from apps.documents.controlled import register_template
from apps.documents.models import Template, TemplateClaim, TemplateResolution, TemplateScope
from apps.identity.models import Grant
from .document_helpers import DEFINITION
from .helpers import rev, setup_case
from .test_template_current import configure, scope


class TemplateWorkbenchListTests(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.policy = add_evidence(self.actor, self.case.pk, 'policy_decision', 'Synthetic decision', 'synthetic:policy')
        self.template = register_template(self.actor, self.case.pk, 'Early template', DEFINITION, self.policy.pk, rev(self.case))
        self.scope = scope(self.actor, self.case, self.policy, document_type='status_report')
        self.reader = self.actor

    def read(self, query='', **values):
        request = RequestFactory().get('/' + query, values or None)
        request.user = self.reader
        return lists.read_workbench(request, self.case)

    def test_large_inventory_pages_and_exact_off_page_form_submission(self):
        with CaptureQueriesContext(connection) as small:
            self.read()
        TemplateScope.objects.bulk_create([
            TemplateScope(case=self.case, document_type='status_report', audience='client', purpose=f'Synthetic purpose {i}',
                          context='Exact project', source_owner='Synthetic owner', evidence=self.policy, actor=self.actor)
            for i in range(80)
        ])
        Evidence.objects.bulk_create([
            Evidence(case=self.case, kind=current.SOURCE_KIND, version=i + 1, body='PRIVATE LARGE BODY' * 300,
                     source=f'synthetic:list-{i}', sha256='0' * 64, created_by=self.actor)
            for i in range(160)
        ])
        Template.objects.bulk_create([
            Template(case=self.case, name=f'Template {i}', version=1, evidence=self.policy,
                     definition=DEFINITION, created_by=self.actor)
            for i in range(120)
        ])
        with CaptureQueriesContext(connection) as large:
            page = self.read()
        self.assertEqual(len(page['rows']), lists.SCOPE_PAGE)
        self.assertEqual(len(page['sources']), lists.LIST_PAGE)
        self.assertEqual(len(page['templates']), lists.LIST_PAGE)
        self.assertEqual(len(large), len(small))
        print(f'Workbench list rehearsal: {len(small)} SQL queries for both small and large inventories')
        self.assertFalse(any('"core_evidence"."body"' in entry['sql'] for entry in large.captured_queries))
        self.assertTrue(all('body' in row.get_deferred_fields() for row in page['sources']))
        self.assertNotIn(self.template.pk, [row.pk for row in page['templates']])
        for key, items in [('scopes', 'scopes'), ('sources', 'sources'), ('templates', 'templates')]:
            with self.subTest(section=key):
                subsequent = self.read(page[f'more_{key}'])
                self.assertTrue({row.pk for row in page[items]}.isdisjoint(
                    row.pk for row in subsequent[items]
                ))
        with self.assertRaises(ValidationError):
            self.read(scopes='tampered')
        current.claim_current(self.actor, self.case.pk, self.scope.pk, self.template.pk, self.policy.pk,
                              'Off-page exact records', rev(self.case))
        self.assertTrue(TemplateClaim.objects.filter(scope=self.scope, template=self.template, evidence=self.policy).exists())

    def test_history_pages_keep_complete_resolution_review_separate(self):
        policy = configure(self.actor, self.case, self.policy, [self.template], [(self.scope, self.actor)])
        history = TemplateClaim.objects.bulk_create([
            TemplateClaim(scope=self.scope, template=self.template, actor=self.actor,
                          evidence=self.policy, note=f'Synthetic claim {i}')
            for i in range(40)
        ])
        ids = [row.pk for row in history]
        TemplateResolution.objects.bulk_create([
            TemplateResolution(scope=self.scope, selected_claim=history[0], claim_ids=ids,
                               evidence=self.policy, actor=self.actor, owner_policy=policy, note=f'Historical decision {i}')
            for i in range(32)
        ])
        main = self.read()
        self.assertEqual(len(main['scopes'][0].shown_claims), lists.HISTORY_PREVIEW)
        self.assertEqual(len(main['scopes'][0].shown_decisions), lists.HISTORY_PREVIEW)
        self.assertNotIn(history[0], main['scopes'][0].shown_claims)
        with CaptureQueriesContext(connection) as queries:
            focus = self.read(scope=self.scope.pk)
        self.assertEqual(len(focus['scopes'][0].shown_claims), lists.LIST_PAGE)
        self.assertEqual(len(focus['scopes'][0].shown_decisions), lists.LIST_PAGE)
        self.assertFalse(any('"documents_templateresolution"."claim_ids"' in entry['sql'] for entry in queries.captured_queries))
        self.assertIn(history[0], self.read(focus['more_claims'])['scopes'][0].shown_claims)
        self.assertIn('Historical decision 0', [row.note for row in self.read(focus['more_decisions'])['scopes'][0].shown_decisions])
        complete = self.read(scope=self.scope.pk, review='1')
        self.assertEqual(complete['rows'][0][1]['status'], 'CURRENT')
        self.assertEqual(json.loads(complete['rows'][0][1]['claim_ids_json']), ids)

    def test_paged_visibility_and_cursor_binding(self):
        private = TemplateScope.objects.create(case=self.case, document_type='finance_report', audience='internal',
            purpose='PRIVATE FINANCE SCOPE', context='Restricted', source_owner='Synthetic', evidence=self.policy, actor=self.actor)
        observer = get_user_model().objects.create_user(username='list-observer')
        for action in ('case.read', 'document.read'):
            Grant.objects.create(case=self.case, user=observer, action=action)
        with patch.object(lists, 'SCOPE_PAGE', 1):
            page = self.read()
        cursor = page['more_scopes']
        self.reader = observer
        with self.assertRaises(ValidationError):
            self.read(cursor)
        with self.assertRaises(ValidationError):
            self.read(scopes='x' * 513)
        with self.assertRaises(Http404):
            self.read(scope=private.pk)
        self.assertNotIn(private, self.read()['scopes'])
        with patch.object(lists, 'LIST_QUERY_LIMIT', 1):
            with self.assertRaises(lists.ReadLimit):
                self.read()

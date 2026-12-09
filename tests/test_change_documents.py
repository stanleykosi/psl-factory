"""9 Dec 2026: a project needs no per-project set-up for the change notice (layout, recipients, storage).

Real services and PostgreSQL. The organisation holds one plain notice template; a project gets its copy, a recipient rule and a
storage rule when a change starts, and nothing it already has is replaced.
"""
from django.test import TestCase

from apps.core.models import Case
from apps.documents.models import Template
from apps.identity import intake
from apps.pmo import change_documents
from apps.policy.services import reference_values, resolve
from tests.test_organisation_templates import OrganisationTemplatesTests


class ChangeDocumentsTests(TestCase):
    tenant = 'acme'
    start = OrganisationTemplatesTests.start

    def test_a_new_project_gets_the_notice_template_recipients_and_storage_without_set_up(self):
        self.start()
        project = intake.create_case(self.ada, self.tenant, 'ACME-P1', 'Kora · tracker', 'project')
        self.assertIsNone(change_documents.current(project))
        template = change_documents.prepare(project, self.ada)
        self.assertEqual((template.name, template.case_id), (change_documents.NAME, project.pk))
        self.assertTrue(Template.objects.filter(case_id=self.home.pk, name=change_documents.NAME).exists())
        for component in (change_documents.RECIPIENTS, change_documents.STORAGE):
            self.assertEqual(resolve(component, project).status, 'ACTIVE', component)
        rows = reference_values(resolve(change_documents.RECIPIENTS, project).configuration)
        self.assertEqual({row['audience'] for row in rows}, {'client', 'internal'})
        self.assertEqual({row['user_id'] for row in rows}, {self.ada.pk})
        storage = reference_values(resolve(change_documents.STORAGE, project).configuration)[0]
        self.assertIn(template.pk, storage['template_ids'])
        self.assertEqual(storage['repository'], 'internal-versioned')
        # A second change adds nothing new.
        from apps.policy.models import Configuration
        before = (Template.objects.filter(case=project).count(), Configuration.objects.filter(case=project).count())
        again = change_documents.prepare(project, self.ada)
        self.assertEqual(again.pk, template.pk)
        self.assertEqual((Template.objects.filter(case=project).count(), Configuration.objects.filter(case=project).count()), before)

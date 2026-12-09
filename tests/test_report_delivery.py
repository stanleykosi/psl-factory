"""9 Dec 2026: weekly reports and minutes reach the PM's inbox on a project whose storage rule lacks their template.

Real services and PostgreSQL. The project already has the change notice delivery (a storage rule naming only that template).
"""
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from apps.core.models import Case
from apps.documents.controlled import publication_requirements
from apps.documents.models import Document, Version
from apps.identity import intake
from apps.pmo import change_documents, minutes_template, weekly_template
from apps.policy.services import reference_values, resolve
from tests import test_organisation_templates


class ReportDeliveryTests(TestCase):
    tenant = 'acme'

    def setUp(self):
        # The project manager's inbox grant comes from a role assignment these tests do not set up; the delivery rules are under test.
        for target in ('apps.identity.services.can', 'apps.documents.controlled.require'):
            patcher = patch(target, return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)
    start = test_organisation_templates.OrganisationTemplatesTests.start

    def version(self, project, template):
        document = Document.objects.create(case=project, title=template.name, owner=self.ada)
        return Version.objects.create(document=document, number=1, template=template, audience='client', fields={}, source_manifest={},
                                      baseline_manifest={}, payload={}, payload_sha256='0' * 64, created_by=self.ada)

    def stored(self, project):
        return reference_values(resolve(change_documents.STORAGE, project).configuration)[0]['template_ids']

    def test_weekly_report_and_minutes_publish_to_the_pm_inbox_and_the_repair_command_adds_them(self):
        self.start()
        project = intake.create_case(self.ada, self.tenant, 'ACME-P1', 'Kora · tracker', 'project')
        notice = change_documents.prepare(project, self.ada)
        minutes, weekly = minutes_template.ensure(project), weekly_template.ensure(project)
        project.refresh_from_db()
        self.assertEqual(self.stored(project), [notice.pk])
        for template in (minutes, weekly):
            with self.assertRaisesMessage(Exception, 'not enabled by current document policy'):
                publication_requirements(project, self.version(project, template))

        out = StringIO()
        pm = patch('apps.pmo.management.commands.apply_report_delivery_defaults.project_manager', return_value=self.ada)
        pm.start()
        self.addCleanup(pm.stop)
        call_command('apply_report_delivery_defaults', '--tenant', self.tenant, stdout=out)
        self.assertIn('would check', out.getvalue())
        self.assertEqual(self.stored(project), [notice.pk])   # listing changes nothing

        call_command('apply_report_delivery_defaults', '--tenant', self.tenant, '--apply', stdout=out)
        project.refresh_from_db()
        self.assertEqual(set(self.stored(project)), {notice.pk, minutes.pk, weekly.pk})
        for template in (minutes, weekly):
            _, recipients, retention = publication_requirements(project, self.version(project, template))
            self.assertEqual((recipients, retention), ([self.ada.pk], 30))

    def test_a_new_start_enables_the_template_without_replacing_what_the_project_has(self):
        self.start()
        project = intake.create_case(self.ada, self.tenant, 'ACME-P1', 'Kora · tracker', 'project')
        notice = change_documents.prepare(project, self.ada)
        minutes = minutes_template.ensure(project)
        project.refresh_from_db()
        self.assertTrue(change_documents.ensure_report_delivery(project, self.ada, minutes.pk))
        self.assertFalse(change_documents.ensure_report_delivery(project, self.ada, minutes.pk))
        self.assertEqual(set(self.stored(project)), {notice.pk, minutes.pk})
        self.assertFalse(change_documents.ensure_report_delivery(project, self.ada, None))

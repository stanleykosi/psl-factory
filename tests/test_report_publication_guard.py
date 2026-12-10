"""9 Dec 2026 (D-245): an approved weekly report and client minutes publish with the PM from Who does what as publisher.

Real services and PostgreSQL, on an operational organisation whose execution settings name nobody (D-218): the PM comes from
Who does what at each run. Until workflows 0128 the database guards compared the publisher with the empty setting and refused
every publication; the worker then retried the same step until the work's agent steps ran out. Delivery is the PM-inbox
stand-in (PR #301). No model call is made.
"""
import json
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase
from django.utils import timezone

from apps.agents import weekly_draft_checks
from apps.core.models import Audit
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.documents.controlled import publication_requirements, validate_review
from apps.documents.models import Publication, PublicationJob, PublicationReceipt
from apps.pmo.meetings import record_meeting
from apps.pmo import change_documents, minutes_template, weekly_template
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import reference_values, register_reference, resolve, transition
from apps.workflows import factory, factory_escalation as escalation, factory_minutes as minutes, factory_reporting as reporting
from apps.workflows.models import FactoryAttempt, FactoryProgress, FactoryWork
from tests import test_execution_settings as organisation
from tests import test_factory_escalation as escalations
from tests.helpers import activate, rev

REFUSED = 'Exact same-case registered factory publication references required'


def project_pm(case):
    with connection.cursor() as cursor:
        cursor.execute('SELECT psl_project_pm(%s)', [str(case.pk)])
        return cursor.fetchone()[0]


def publish_as(work, version, user):
    """Insert the publication the worker would reserve, with `user` as publisher, straight at the database guard."""
    policies, recipients, retention = publication_requirements(work.case, version)
    with transaction.atomic():
        return Publication.objects.create(
            version=version, review=validate_review(work.case, version), actor=user, policies=policies,
            recipient_ids=recipients, retention_days=retention, operation_key=f'guard-check:{version.pk}',
            factory_work=work, factory_policy_id=work.policy_id, factory_source_id=work.source_head_id)


class ReportPublicationGuardTests(TestCase):
    setUp_organisation = organisation.ExecutionSettingsTests.setUp_organisation
    in_force_rules = organisation.ExecutionSettingsTests.in_force_rules
    fresh = organisation.ExecutionSettingsTests.fresh
    command = organisation.ExecutionSettingsTests.command
    post = organisation.ExecutionSettingsTests.post
    url = organisation.ExecutionSettingsTests.url
    read = organisation.ExecutionSettingsTests.read
    send = organisation.ExecutionSettingsTests.send
    draft = organisation.ExecutionSettingsTests.draft
    review = organisation.ExecutionSettingsTests.review
    screen = organisation.ExecutionSettingsTests.screen

    def setUp(self):
        organisation.ExecutionSettingsTests.setUp(self)
        self.command('--apply')
        self.post(self.camala)   # the PMO Lead names Camala the project's PM in Who does what
        self.project.refresh_from_db()
        self.notes = add_evidence(self.camala, self.project.pk, 'meeting_notes', 'Agree the pilot plan.\nCheck the client test data.',
                                  'upload:minutes-notes')

    def advance(self, work):
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        return work

    # -- client minutes ---------------------------------------------------------------------------------------------------

    def api(self, work, suffix=''):
        return f'/api/v1/work/{work.pk}/minutes{suffix}'

    def minutes_read(self, work, user):
        self.client.force_login(user)
        response = self.client.get(self.api(work))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def minutes_send(self, work, user, suffix, body):
        read = self.minutes_read(work, user)
        response = self.client.post(self.api(work, suffix), {'expected_revision': read['expected_revision'],
                                    'case_revision': read['case_revision'], **body}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def approved_minutes(self):
        """Client minutes the PM confirmed and the PMO Lead approved, as on live (work 10)."""
        template = minutes_template.ensure(self.project)
        change_documents.ensure_report_delivery(self.project, self.camala, template.pk)   # what Start work does
        self.project.refresh_from_db()
        data = {'protocol': minutes.PROTOCOL, 'meeting_version_id': None, 'evidence_id': self.notes.pk, 'template_id': template.pk,
                'audience': 'client', 'publish': True}
        work = minutes.start(self.camala, self.project.pk, 'MINUTES-1', minutes_template.next_reference(self.project), data,
                             rev(self.project))
        self.advance(work)
        read = self.minutes_read(work, self.camala)
        fields = {'kind': 'status', 'occurred_at': (timezone.now() - timedelta(hours=1)).isoformat(),
                  'purpose': 'Agree the pilot plan', 'summary': 'The pilot plan was agreed.', 'participant_ids': [self.camala.pk],
                  'decisions': [{'text': 'Agree the pilot plan.', 'evidence_id': self.notes.pk, 'change_evidence_id': None}],
                  'actions': [], 'existing_action_ids': []}
        self.minutes_send(work, self.camala, '/confirmation', {'minutes': fields, 'extraction_id': read['extraction_id']})
        self.advance(work)
        self.minutes_send(work, self.camala, '/review-request', {'version_id': self.minutes_read(work, self.camala)['document']['version_id']})
        self.advance(work)
        version_id = self.minutes_read(work, self.camala)['document']['version_id']
        read = self.minutes_read(work, self.pat)
        response = self.client.post(f'/api/v1/work/{work.pk}/reviews', {
            'kind': 'document', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
            'version_id': version_id, 'verdict': 'approve', 'note': 'Reviewed.'}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        work.refresh_from_db()
        return work, minutes.document(work).version

    # -- weekly report ----------------------------------------------------------------------------------------------------

    def approved_weekly(self):
        """A weekly client report the PM's work drafted from her own words and the PMO Lead approved, as on live (work 11)."""
        template = weekly_template.ensure(self.project)
        change_documents.ensure_report_delivery(self.project, self.camala, template.pk)
        self.project.refresh_from_db()
        self.project.refresh_from_db()
        record_meeting(self.camala, self.project.pk, 'STATUS-001', 'status', timezone.now() - timedelta(hours=2), 'Agree the pilot plan',
                       'The pilot plan was agreed.', [self.camala.pk], [{'text': 'Agree the pilot plan.', 'evidence_id': self.notes.pk}],
                       self.notes.pk, rev(self.project))
        sections = {'status': 'The pilot plan was agreed.', 'risks': 'Client test data is still to arrive.',
                    'timeline': 'The pilot milestone is under review.', 'next_steps': 'The PM confirms the test data date.'}
        content = add_evidence(self.camala, self.project.pk, 'agent_private_report_content', json.dumps({
            'protocol': 'pmo-weekly-client-content/v1',
            'sections': {topic: {'text': text, 'evidence_ids': [self.notes.pk]} for topic, text in sections.items()}}),
            'upload:weekly-content')
        now = timezone.now()
        inputs = reporting.derive_start(self.project, {'start_at': (now - timedelta(days=7)).isoformat(), 'end_at': now.isoformat(),
                                                       'content_id': content.pk})
        self.project.refresh_from_db()
        work = reporting.start(self.camala, self.project.pk, 'WEEKLY-1', inputs, 'Weekly report', rev(self.project))
        self.advance(work)
        version = reporting.document(work)
        self.assertIsNotNone(version, work.finding)
        checks = weekly_draft_checks.for_review(work, version, self.pat)
        self.assertTrue(checks['token'], checks['details'])
        self.project.refresh_from_db()
        reporting.review(self.pat, work.pk, work.revision, rev(self.project), version.pk, 'approve', 'Reviewed.',
                         source_check=checks['token'])
        work.refresh_from_db()
        return work, version

    # -- the guard --------------------------------------------------------------------------------------------------------

    def publish_as(self, work, version, user):
        return publish_as(work, version, user)

    def assert_published_and_verified(self, work, version):
        work = self.advance(work)
        self.assertEqual(work.status, 'verified', work.finding)
        publication = Publication.objects.get(factory_work=work)
        self.assertEqual((publication.version_id, publication.actor_id, publication.recipient_ids),
                         (version.pk, self.camala.pk, [self.camala.pk]))
        self.assertEqual(PublicationJob.objects.get(publication=publication).status, 'confirmed')
        self.assertEqual(list(PublicationReceipt.objects.filter(publication=publication).values_list('recipient_id', flat=True)),
                         [self.camala.pk])
        return work

    def test_approved_client_minutes_publish_with_the_pm_as_publisher_and_are_verified(self):
        work, version = self.approved_minutes()
        self.assertIsNone(reference_values(work.policy)[0]['executor_id'])   # the setting names nobody (D-218)
        self.assert_published_and_verified(work, version)

    def test_approved_weekly_report_publishes_with_the_pm_as_publisher_and_is_verified(self):
        work, version = self.approved_weekly()
        self.assertEqual(version.created_by_id, self.camala.pk)   # the PM's work prepared it
        work = self.assert_published_and_verified(work, version)
        self.assertEqual(reporting.verify(work)['publication'], Publication.objects.get(factory_work=work).pk)

    def test_someone_who_is_not_the_projects_pm_is_still_refused_as_publisher(self):
        # The PMO Lead may publish documents on the project, but the setting's publisher is the PM: the guard keeps refusing.
        for work, version in (self.approved_minutes(), self.approved_weekly()):
            with self.assertRaisesMessage(DatabaseError, REFUSED):
                self.publish_as(work, version, self.pat)
            self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        # The PM is accepted by the same guard.
        self.assertEqual(self.publish_as(work, version, self.camala).actor_id, self.camala.pk)

    def test_a_publication_bound_to_another_work_stays_refused(self):
        minutes_work, minutes_version = self.approved_minutes()
        weekly_work, _ = self.approved_weekly()
        with self.assertRaisesMessage(DatabaseError, REFUSED):
            self.publish_as(weekly_work, minutes_version, self.camala)
        self.assertFalse(Publication.objects.filter(version=minutes_version).exists())

    # -- carrying on a work the refusal stopped ---------------------------------------------------------------------------

    def test_the_command_records_refused_tries_gives_their_steps_back_and_the_work_carries_on_by_itself(self):
        work, version = self.approved_minutes()
        FactoryProgress.objects.create(work=work, requested_by=self.camala, status='held', available_at=timezone.now())
        # The refusal, as before 0128: a database error the worker does not handle, three times.
        refused = 0
        with patch('apps.documents.controlled.reserve_publication', side_effect=DatabaseError(REFUSED)):
            for _ in range(10):
                try:
                    factory.run_once(work.pk)
                except DatabaseError:
                    refused += 1
                    FactoryWork.objects.filter(pk=work.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
                    if refused == 3:
                        break
        self.assertEqual(refused, 3)
        work.refresh_from_db()
        steps = work.plan_revision - 3   # each refused try took a step

        out = StringIO()
        call_command('resume_report_publications', '--tenant', 'acme', stdout=out)
        self.assertIn(f'Work {work.pk} ', out.getvalue())
        self.assertIn('3 interrupted try(s) to give back', out.getvalue())
        self.assertIn('Nothing was changed', out.getvalue())
        work.refresh_from_db()
        self.assertEqual(work.plan_revision, steps + 3)   # listing changes nothing
        with self.assertRaisesMessage(CommandError, 'needs --apply'):
            call_command('resume_report_publications', '--tenant', 'acme', '--resume-work', str(work.pk))
        with self.assertRaisesMessage(CommandError, 'not an unfinished weekly report or minutes work'):
            call_command('resume_report_publications', '--tenant', 'acme', '--apply', '--resume-work', '999999')

        started = FactoryAttempt.objects.filter(activity__work=work, phase='started').count()
        call_command('resume_report_publications', '--tenant', 'acme', '--apply', '--resume-work', str(work.pk), stdout=out)
        work.refresh_from_db()
        self.assertEqual((work.plan_revision, work.status), (steps, 'ready'))
        self.assertEqual(FactoryAttempt.objects.filter(activity__work=work, phase='started').count(), started)   # nothing removed
        self.assertEqual(FactoryAttempt.objects.filter(activity__work=work, phase='failed', result__reason__icontains='d-245').count(), 3)
        self.assertEqual(FactoryProgress.objects.get(work=work).status, 'waiting')   # no "Continue background work" needed
        self.assertTrue(Audit.objects.filter(action='factory.refused_publication_resumed', data__work=work.pk).exists())
        # Running it again gives nothing more back.
        call_command('resume_report_publications', '--tenant', 'acme', '--apply', '--resume-work', str(work.pk), stdout=out)
        work.refresh_from_db()
        self.assertEqual(work.plan_revision, steps)
        self.assert_published_and_verified(work, version)


class EscalationPublicationGuardTests(TestCase):
    """The escalation setting stores no person: the guard accepts the project's single PM, and only the PM (D-245)."""
    setUp = escalations.FactoryEscalationTests.setUp
    start = escalations.FactoryEscalationTests.start
    advance = escalations.FactoryEscalationTests.advance
    decision = escalations.FactoryEscalationTests.decision
    review = escalations.FactoryEscalationTests.review
    ready = escalations.FactoryEscalationTests.ready

    def test_with_no_named_publisher_the_projects_pm_is_accepted_and_anyone_else_refused(self):
        self.ready()
        version = escalation.document(self.w)
        # The project's setting now names nobody, as the organisation's settings do; the work adopts it.
        value = json.loads(Path('fixtures/factory-escalation.json').read_text())
        value.pop('classification')
        value.update(preparer_id=None, executor_id=None)
        config = draft_operator_policy(self.a, self.c.pk, 'OPS.factory_escalation_execution', value, self.owner.pk, timezone.now())
        transition(self.a, config.pk, 'validated')
        transition(self.a, config.pk, 'active')
        self.w.refresh_from_db()
        factory.adopt_profile(self.a, self.w.pk, self.w.revision, config.pk, 'The setting names nobody; the PM publishes.')
        self.w.refresh_from_db()
        other = get_user_model().objects.create_user('not-the-pm')
        Grant.objects.bulk_create([Grant(case=self.c, user=other, action=g.action) for g in Grant.objects.filter(case=self.c, user=self.a, active=True)])
        self.assertEqual(self.w.policy_id, config.pk)
        self.assertIsNone(reference_values(config)[0]['executor_id'])
        # The fixture's Who does what names this person the project's PM; `other` holds the same permissions but no PM role.
        self.assertEqual(resolve('D05.role_principal_assignments', self.c).status, 'ACTIVE')
        with self.assertRaisesMessage(DatabaseError, REFUSED):
            publish_as(self.w, version, other)
        self.assertFalse(Publication.objects.filter(factory_work=self.w).exists())
        self.assertEqual(publish_as(self.w, version, self.a).actor_id, self.a.pk)
        self.assertEqual(project_pm(self.c), self.a.pk)
        # A second PM in Who does what: the guard names no single PM, so it would accept nobody.
        assignment = resolve('D05.role_principal_assignments', self.c).configuration
        second = register_reference(self.a, self.c.pk, 'escalation:second-pm', 'schema:psl/role-assignment/v1',
                                    {'role': 'PM', 'user_id': other.pk}, self.owner.pk)
        activate(self.a, self.c, 'D05.role_principal_assignments', assignment.envelope['value'] + [second.ref], self.owner)
        self.assertIsNone(project_pm(self.c))

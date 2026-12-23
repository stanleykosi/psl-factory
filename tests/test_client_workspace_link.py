from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from apps.core import client_workspace_links as links
from apps.core.client_contacts import save as save_contact
from apps.core.evidence_access import CLIENT_WORKSPACE_LINK_PROOF, public_evidence, public_timeline
from apps.core.models import Case, ClientWorkspaceLink
from apps.identity.models import Grant
from tests.billing_helpers import coverage
from tests.helpers import rev


class ClientWorkspaceLinkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.maker = users.create_user('sample-client-link-preparer')
        cls.reviewer = users.create_user('sample-client-link-reviewer')
        cls.reader = users.create_user('sample-client-link-reader')
        cls.project_only = users.create_user('sample-client-link-project-reader')
        cls.first, cls.first_scope = cls.projects('scope-one', 'Sample installation work')
        cls.second, cls.second_scope = cls.projects('scope-one', 'Sample follow-up work')
        cls.hidden, cls.hidden_scope = cls.projects('scope-one', 'Sample other restricted project')
        cls.foreign, cls.foreign_scope = cls.projects('scope-two', 'Sample independent tenant project')
        cls.unlinked, _ = cls.projects('scope-one', 'Sample unrelated unlinked project')
        for project in (cls.first, cls.second, cls.foreign, cls.unlinked):
            Grant.objects.bulk_create([Grant(user=cls.reader, case=project, action=action)
                                       for action in ('case.read', 'finance.read')])
        Grant.objects.bulk_create([Grant(user=cls.project_only, case=cls.first, action=action)
                                   for action in ('case.read', 'engagement.read')])
        save_contact(cls.maker, cls.first, 'billing', {'revision': rev(cls.first), 'evidence': cls.first_scope.evidence,
            'customer': cls.first_scope.customer, 'client_name': 'Sample shared display name', 'name': 'Sample office',
            'email': 'sample-office@example.invalid', 'role': 'Billing'})
        coverage(cls.maker, cls.first, customer='OTHER-LOCAL', reference='independent-bill')

    @classmethod
    def projects(cls, tenant, title, *, synthetic=True):
        project = Case.objects.create(tenant=tenant, kind='project', synthetic=synthetic, title=title)
        Grant.objects.bulk_create([
            *[Grant(user=cls.maker, case=project, action=action) for action in
              ('case.read', 'finance.read', 'finance.billing.register', 'evidence.add', 'policy.activate')],
            *[Grant(user=cls.reviewer, case=project, action=action) for action in
              ('case.read', 'finance.read', 'policy.activate')],
        ])
        return project, coverage(cls.maker, project, customer='C1', reference='billing')

    def proposal(self, project, scope, reference='SAMPLE-MASTER-001'):
        return links.propose(self.maker, project, rev(project), action='link', coverage_id=scope.pk,
                             issuer='sample.customer.register', reference=reference, name='Sample shared display name',
                             source='Synthetic original customer register entry')

    def test_current_groups_use_only_reviewed_same_tenant_visible_projects(self):
        self.assertEqual(connection.vendor, 'postgresql')
        detail = f'/api/v1/clients/{self.first.pk}/workspace-link'
        index = '/api/v1/clients'
        self.client.force_login(self.maker)
        proposal = self.client.post(detail, {'revision': rev(self.first), 'action': 'link',
            'coverage_id': self.first_scope.pk, 'issuer': 'sample.customer.register', 'reference': 'SAMPLE-MASTER-001',
            'name': 'Sample shared display name', 'source': 'Synthetic first coverage proof'}, content_type='application/json')
        self.assertEqual(proposal.status_code, 201, proposal.content)
        proof = self.first.evidence.get(kind=CLIENT_WORKSPACE_LINK_PROOF)
        self.assertFalse(public_evidence(self.first.evidence.filter(pk=proof.pk)).exists())
        self.assertFalse(self.client.get(detail).json()['proposals'][0]['can_confirm'])
        self.assertFalse(ClientWorkspaceLink.objects.exists())
        confirm = f'{detail}/{proof.pk}/confirmation'
        self.assertEqual(self.client.post(confirm, {'revision': rev(self.first)}, content_type='application/json').status_code, 403)

        self.client.force_login(self.reviewer)
        self.assertContains(self.client.get(detail), 'SAMPLE-MASTER-001')
        self.assertTrue(self.client.get(detail).json()['proposals'][0]['can_confirm'])
        self.assertEqual(self.client.post(confirm, {'revision': rev(self.first)}, content_type='application/json').status_code, 201)
        first = ClientWorkspaceLink.objects.get(case=self.first)
        self.assertFalse(public_timeline(self.first).filter(action='client.workspace_link_reviewed').exists())
        for project, scope in ((self.second, self.second_scope), (self.hidden, self.hidden_scope),
                               (self.foreign, self.foreign_scope)):
            proposed = self.proposal(project, scope)
            links.confirm(self.reviewer, project, rev(project), proposed.pk)
        other_tenant = ClientWorkspaceLink.objects.get(case=self.foreign)
        self.assertNotEqual(first.group_key, other_tenant.group_key)
        self.client.force_login(self.reader)
        page = self.client.get(index, {'q': self.first.title, 'billing': 'needed'})
        groups = list(page.json()['groups'])
        self.assertEqual([(row['key'], row['project_count'], row['contacts_needed']) for row in groups],
                         [(first.group_key, 2, 1)])
        self.assertNotContains(page, self.hidden.title)
        self.assertNotContains(page, 'SAMPLE-MASTER-001')
        grouped = self.client.get(f'/api/v1/clients/groups/{first.group_key}')
        self.assertEqual({row['case_id'] for row in grouped.json()['projects']}, {str(self.first.pk), str(self.second.pk)})
        self.assertContains(grouped, self.first.title)
        self.assertNotContains(grouped, self.hidden.title)
        self.assertNotContains(grouped, self.foreign.title)
        self.assertContains(self.client.get(index), self.unlinked.title)
        self.client.force_login(self.project_only)
        self.assertEqual(self.client.get(f'/api/v1/clients/groups/{first.group_key}').status_code, 404)
        self.assertContains(self.client.get(index), self.first.title)
        self.assertNotContains(self.client.get(index), 'Sample shared display name')

    def test_exact_source_successor_and_independent_removal_preserve_link_history(self):
        pending = self.proposal(self.first, self.first_scope)
        competing = self.proposal(self.first, self.first_scope, reference='OTHER-MASTER-REF')
        with self.assertRaises(ValidationError):
            links.confirm(self.reviewer, self.second, rev(self.second), pending.pk)
        first = links.confirm(self.reviewer, self.first, rev(self.first), pending.pk)
        self.assertEqual(links.confirm(self.reviewer, self.first, rev(self.first), pending.pk), first)
        with self.assertRaisesMessage(ValidationError, 'client link changed'):
            links.confirm(self.reviewer, self.first, rev(self.first), competing.pk)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ClientWorkspaceLink.objects.filter(pk=first.pk).update(group_key='f' * 64)
        amended_scope = coverage(self.maker, self.first, customer=self.first_scope.customer,
                                  reference=self.first_scope.reference)
        self.assertEqual(amended_scope.version, self.first_scope.version + 1)
        self.client.force_login(self.reader)
        index = '/api/v1/clients'
        group = f'/api/v1/clients/groups/{first.group_key}'
        self.assertEqual(self.client.get(group).status_code, 404)
        unlinked = self.client.get(index)
        self.assertIn(str(self.first.pk), [item['case_id'] for item in unlinked.json()['projects']])

        revised = self.proposal(self.first, amended_scope)
        current = links.confirm(self.reviewer, self.first, rev(self.first), revised.pk)
        self.assertEqual((current.group_key, current.previous_id, current.number), (first.group_key, first.pk, 2))
        removal = links.propose(self.maker, self.first, rev(self.first), action='unlink',
                                source='Sample instruction to remove this exact project link')
        removed = links.confirm(self.reviewer, self.first, rev(self.first), removal.pk)
        self.assertEqual((removed.previous_id, removed.number, removed.coverage_id), (current.pk, 3, None))
        self.assertEqual(self.client.get(group).status_code, 404)
        self.assertEqual(ClientWorkspaceLink.objects.get(pk=first.pk).coverage_id, self.first_scope.pk)

    def test_synthetic_and_operational_client_groups_stay_separate(self):
        real = Case.objects.create(tenant='scope-one', kind='project', synthetic=False, title='Live client engagement')
        Grant.objects.bulk_create([
            *[Grant(user=self.maker, case=real, action=action) for action in
              ('case.read', 'finance.read', 'finance.billing.register', 'evidence.add', 'policy.activate')],
            *[Grant(user=self.reviewer, case=real, action=action) for action in
              ('case.read', 'finance.read', 'policy.activate')],
            *[Grant(user=self.reader, case=real, action=action) for action in ('case.read', 'finance.read')],
        ])
        real_scope = coverage(self.maker, real, customer='C1', reference='billing')
        sample_proof = self.proposal(self.first, self.first_scope)
        real_proof = self.proposal(real, real_scope)
        sample_link = links.confirm(self.reviewer, self.first, rev(self.first), sample_proof.pk)
        real_link = links.confirm(self.reviewer, real, rev(real), real_proof.pk)
        self.assertNotEqual(sample_link.group_key, real_link.group_key)
        self.assertEqual(real_link.group_key, links.group_key('scope-one', 'sample.customer.register', 'SAMPLE-MASTER-001'))
        self.assertEqual(sample_link.group_key, links.group_key('scope-one', 'sample.customer.register', 'SAMPLE-MASTER-001', synthetic=True))

        self.client.force_login(self.reader)
        listing = self.client.get('/api/v1/clients', {'q': 'Sample shared display name'}).json()['groups']
        counts = {row['key']: row['project_count'] for row in listing}
        self.assertEqual(counts[sample_link.group_key], 1)
        self.assertEqual(counts[real_link.group_key], 1)
        self.assertEqual([r['case_id'] for r in self.client.get(f'/api/v1/clients/groups/{real_link.group_key}').json()['projects']], [str(real.pk)])
        self.assertEqual([r['case_id'] for r in self.client.get(f'/api/v1/clients/groups/{sample_link.group_key}').json()['projects']], [str(self.first.pk)])

        bad_proof = self.proposal(self.second, self.second_scope)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ClientWorkspaceLink.objects.create(
                case=self.second, tenant=self.second.tenant, coverage=self.second_scope, number=1,
                previous=None, group_key=real_link.group_key, client_label='Sample shared display name',
                evidence=bad_proof, reviewer=self.reviewer,
            )
        with self.assertRaises(DatabaseError), transaction.atomic():
            Case.objects.filter(pk=self.first.pk).update(synthetic=False)

    def test_pre_0010_mixed_key_and_new_synthetic_link_share_only_their_classification(self):
        from importlib import import_module
        migration = import_module('apps.core.migrations.0010_client_workspace_link_synthetic')
        real, scope = self.projects('scope-one', 'Operational workspace', synthetic=False)
        Grant.objects.bulk_create([Grant(user=self.reader, case=real, action=a) for a in ('case.read', 'finance.read')])
        old_key = links.group_key(real.tenant, 'sample.customer.register', 'SAMPLE-MASTER-001')
        # Exercise the actual previous insert trigger and then upgrade, without altering history.
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
            cursor.execute(migration.OLD_GUARD)
            for project, source in ((real, scope), (self.first, self.first_scope)):
                proof = self.proposal(project, source)
                ClientWorkspaceLink.objects.create(case=project, tenant=project.tenant, number=1, coverage=source,
                    evidence=proof, reviewer=self.reviewer, group_key=old_key, client_label='Sample shared display name')
            cursor.execute(migration.NEW_GUARD)
        proof = self.proposal(self.second, self.second_scope)
        new = links.confirm(self.reviewer, self.second, rev(self.second), proof.pk)
        self.client.force_login(self.reader)
        groups = self.client.get('/api/v1/clients').json()['groups']
        self.assertEqual(len({row['api_url'] for row in groups}), 2)
        self.assertEqual({row['key']: row['project_count'] for row in groups}, {old_key: 1, new.group_key: 2})
        for row in groups:
            expected = [real] if row['key'] == old_key else [self.first, self.second]
            detail = self.client.get(row['api_url']).json()
            self.assertCountEqual([p['case_id'] for p in detail['projects']], [str(p.pk) for p in expected])
            if detail['debt']:
                self.assertEqual(detail['debt']['workspace_count'], len(expected))
        self.assertEqual(ClientWorkspaceLink.objects.get(case=self.first).group_key, old_key)

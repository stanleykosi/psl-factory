"""The client page records the project (primary) contact through the existing contacts endpoints, on the server's own permissions."""

import json

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.core.models import ClientContactRevision
from apps.core.services import add_evidence
from apps.identity.models import Grant
from tests.helpers import rev, setup_case


class ClientProjectContactApiTests(TestCase):
    def test_options_save_and_readback_follow_the_server_permissions(self):
        self.assertEqual(connection.vendor, 'postgresql')
        owner, case = setup_case()
        won = add_evidence(owner, case.pk, 'rfp_outcome', 'Synthetic won bid outcome', 'synthetic:project-contact')
        create = get_user_model().objects.create_user
        writer, reader, outsider = create('project-contact-writer'), create('project-contact-reader'), create('project-contact-outsider')
        for user, actions in ((writer, ('case.read', 'engagement.read', 'engagement.capture')), (reader, ('case.read', 'engagement.read'))):
            Grant.objects.bulk_create([Grant(case=case, user=user, action=action) for action in actions])
        url = f'/api/v1/clients/{case.pk}/contacts'

        # A reader sees the list but the options read (which the add control depends on) is refused; saving is refused too.
        self.client.force_login(reader)
        self.assertEqual(self.client.get(url + '/options', {'purpose': 'project'}).status_code, 403)
        body = {'purpose': 'project', 'customer': '', 'client_name': 'Sample Client', 'name': 'A. Contact', 'email': '',
                'role': 'Sponsor', 'evidence_id': won.pk, 'expected_revision': rev(case)}
        self.assertEqual(self.client.post(url, body, content_type='application/json').status_code, 403)
        self.assertEqual(self.client.get(f'/api/v1/clients/{case.pk}').json()['contacts'], [])
        self.client.force_login(outsider)
        self.assertIn(self.client.get(url + '/options', {'purpose': 'project'}).status_code, (403, 404))

        # The person who may record it gets the project's own proof records to choose from and records the contact.
        self.client.force_login(writer)
        options = self.client.get(url + '/options', {'purpose': 'project'})
        self.assertEqual(options.status_code, 200, options.content)
        self.assertEqual([(row['id'], row['kind']) for row in options.json()['proofs']], [(won.pk, 'rfp_outcome')])
        saved = self.client.post(url, {**body, 'expected_revision': options.json()['revision']}, content_type='application/json')
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertEqual((saved.json()['name'], saved.json()['purpose'], saved.json()['version']), ('A. Contact', 'project', 1))
        self.assertEqual(ClientContactRevision.objects.get(case=case, purpose='project').actor_id, writer.pk)

        # The reader now sees it in the list; a stale revision and a proof from nowhere are refused and write nothing.
        self.client.force_login(reader)
        self.assertEqual([c['name'] for c in self.client.get(f'/api/v1/clients/{case.pk}').json()['contacts']], ['A. Contact'])
        self.client.force_login(writer)
        stale = self.client.post(url, {**body, 'name': 'Another'}, content_type='application/json')
        self.assertGreaterEqual(stale.status_code, 400, stale.content)
        missing = self.client.post(url, {**body, 'expected_revision': rev(case), 'evidence_id': 999999999}, content_type='application/json')
        self.assertEqual(missing.status_code, 422, missing.content)
        self.assertEqual(ClientContactRevision.objects.filter(case=case, purpose='project').count(), 1)

    def test_options_titles_come_from_the_records_and_a_won_bid_and_sow_come_first(self):
        owner, case = setup_case()
        for index in range(13):
            add_evidence(owner, case.pk, 'policy_decision', f'Synthetic setting number {index} recorded.', 'synthetic:titles')
        add_evidence(owner, case.pk, 'policy_decision', 'Statement of work approved by the PMO Lead.\n\nMore detail.', 'synthetic:titles')
        add_evidence(owner, case.pk, 'policy_decision', json.dumps({'decision_reference': 'PD-77', 'checked': True}), 'synthetic:titles')
        add_evidence(owner, case.pk, 'policy_decision', 'x' * 200, 'synthetic:titles')
        lost = add_evidence(owner, case.pk, 'rfp_outcome', json.dumps({'outcome': 'lost'}), 'synthetic:titles')
        won = add_evidence(owner, case.pk, 'rfp_outcome', json.dumps({'outcome': 'won'}), 'synthetic:titles')
        plain = add_evidence(owner, case.pk, 'engagement_source', 'Original request text', 'synthetic:titles')
        add_evidence(owner, case.pk, 'policy_decision', json.dumps({'unrelated': 1}), 'synthetic:titles')
        self.client.force_login(owner)
        response = self.client.get(f'/api/v1/clients/{case.pk}/contacts/options', {'purpose': 'project'})
        self.assertEqual(response.status_code, 200, response.content)
        proofs = response.json()['proofs']
        day = f'{timezone.localtime().day} {timezone.localtime():%b %Y}'
        titles = [row['title'] for row in proofs]
        self.assertEqual(titles[:2], [f'Bid outcome · Won · {day}', f'Statement of work approved by the PMO Lead · {day}'])
        self.assertEqual(proofs[0]['id'], won.pk)
        self.assertIn(f'Bid outcome · Lost · {day}', titles)
        self.assertIn(f'Recorded decision · PD-77 · {day}', titles)
        self.assertIn(f'Recorded decision · {day}', titles)
        self.assertIn(f'Original client request · {day}', titles)
        self.assertIn('x' * 77 + f'… · {day}', titles)
        self.assertEqual(len(titles), 20)
        rest = [row['id'] for row in proofs[2:]]
        self.assertEqual(rest, sorted(rest, reverse=True))
        self.assertTrue({lost.pk, plain.pk} <= set(rest))
        # Saving accepts any listed proof, and the won bid is among those the server will take.
        saved = self.client.post(f'/api/v1/clients/{case.pk}/contacts', {
            'purpose': 'project', 'customer': '', 'client_name': 'Sample', 'name': 'A. Contact', 'email': '', 'role': '',
            'evidence_id': won.pk, 'expected_revision': response.json()['revision']}, content_type='application/json')
        self.assertEqual(saved.status_code, 200, saved.content)

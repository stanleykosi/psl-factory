"""5 Dec 2026: the Costing line in PSL's way of working and the client SOW in PSL's layout, on real services and PostgreSQL.

Direct proposal (no bid): scope → estimates and milestones → costing → proposal with its billing split → approvals → the
SOW overview → the controlled SOW in PSL's layout, its review, delivery and the client's recorded decline. Answering a client
RFP: the same stations, then the line waits for the bid outcome before any SOW. Tola's drafts use a mocked provider. Missing
values stop the line with messages that say what to add; the billing split must add up to 100% and is fixed once
decisions start; the client never sees cost, contingency or margin. The price is PSL's worked costing example (test data).
"""
import json
import os
import uuid
from importlib.util import find_spec
from unittest import mock, skipUnless

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase

from apps.agents import sow_writer
from apps.core.services import add_evidence
from apps.documents.contracts import validate_template
from apps.documents.models import PublicationReceipt, Template
from apps.pmo import commercial, commercial_stations as stations, sow_document as sow
from apps.pmo.models import SowDocument
from apps.policy import organisation_rules
from apps.workflows import factory, factory_commercial
from tests import test_factory_commercial
from tests.helpers import rev
from tests.test_proposal_discount import DAYS, rate_card_values
from apps.pmo.rate_card import checked
from tests.test_rate_card import CARD

STAGES = [{'name': 'Upfront', 'percent': '30', 'trigger': 'Before commencement'},
          {'name': 'Before UAT', 'percent': '40', 'trigger': 'Before User Acceptance Testing (UAT)'},
          {'name': 'Go-live', 'percent': '30', 'trigger': 'Upon go-live'}]


def titled(*names):
    return [{'title': name, 'description': f'{name}: what the client receives.'} for name in names]


# Tola's replies (mocked provider). Each also tries to cite a record it was not given and to state a price.
SCOPE_REPLY = {'design_deliverables': titled('User experience and information architecture', 'Design system and prototyping'),
               'development_deliverables': titled('Frontend web development', 'Backend development'),
               'modules': titled('User management and learning', 'Market simulation'),
               'out_of_scope': ['Real-money trading', 'Native iOS and Android apps'], 'source_ids': [999999], 'price': '1'}
MILESTONES_REPLY = {'milestones': [{'name': 'UI design', 'start_week': 1, 'end_week': 3},
                                   {'name': 'Backend development', 'start_week': 3, 'end_week': 9},
                                   {'name': 'Testing and go-live', 'start_week': 10, 'end_week': 12},
                                   {'name': 'Backwards', 'start_week': 5, 'end_week': 2}], 'source_ids': []}
OVERVIEW_REPLY = {'brief': 'A complete brief covering objectives, deliverables, timeline and pricing for the training web app.',
                  'overview': 'The academy is a digital-first education platform.\n\nIt guides users from learning to investment readiness.',
                  'objectives': titled('Web application design', 'Web application development', 'Admin portal development'),
                  'source_ids': []}


class PslLineTests(TestCase):
    def make(self, *, rfp=False):
        self.assertEqual(connection.vendor, 'postgresql')
        costing = {'values': rate_card_values(), 'extra': (('ceo', 'CEO'),)}
        if rfp:
            costing['context'] = self.bid_roles()   # roles first: costing reviews pin the role assignments in force
        with mock.patch.object(test_factory_commercial, 'DEFINITION', sow.DEFINITION):
            f = test_factory_commercial.setup(costing=costing)
        a, c = f['actor'], f['case']
        a.first_name, a.last_name, a.email = 'Ada', 'Obi', 'ada.obi@example.test'
        a.save()
        add_evidence(a, c.pk, 'p14_rate_card', json.dumps(checked(CARD)), 'test:rate-card')   # the card's plain role names
        if rfp:
            self.received_bid(f)
        return f

    def bid_roles(self):
        """A project whose people hold the commercial and the bid roles (test data), before the costing is set up."""
        from apps.pmo import rfp
        from apps.policy.services import register_reference
        from tests.document_helpers import artifact
        from tests.helpers import activate, setup_case
        a, c = setup_case()
        owner = add_evidence(a, c.pk, 'policy_decision', 'Synthetic role assignments for the bid path', 'synthetic:roles')
        refs = [register_reference(a, c.pk, 'bid-role:' + role, 'schema:psl/role-assignment/v1', {'role': role, 'user_id': a.pk}, owner.pk).ref
                for role in ['PM', 'Head of PMO', 'CEO', 'PMO Lead', 'Finance', 'Product', 'Engineering', 'Client', 'Engineering Lead', 'Security Manager']]
        activate(a, c, 'D05.role_principal_assignments', refs, owner)
        artifact(a, c, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v2', {'rfp': {'assignment_roles': ['CEO'], 'outcome_roles': ['Client']},
                 'rules': [{'role': role, 'actions': ['return', 'reject']} for role in rfp.REVIEW_ROLES]}, owner)
        return a, c

    def received_bid(self, f):
        """A logged RFP on the project, before any proposal: intake, assignment and the teams' inputs (test data)."""
        from django.utils import timezone
        from datetime import timedelta
        from apps.documents.controlled import register_template
        from apps.pmo import rfp
        from apps.policy.services import register_reference
        from tests.document_helpers import artifact
        from tests.helpers import activate
        from tests.test_rfp import DEFINITION as RFP_DEFINITION
        a, c, owner = f['actor'], f['case'], f['sources']['policy_decision']
        e = {k: add_evidence(a, c.pk, k, 'Synthetic ' + k + ' source', 'synthetic:rfp')
             for k in ['rfp_intake', 'rfp_response', 'rfp_outcome', 'rfp_lessons', 'qa_estimate', 'product_input']}
        f['rfp_template'] = register_template(a, c.pk, 'RFP response', RFP_DEFINITION, owner.pk, rev(c))
        artifact(a, c, 'D11.template_storage_retention_rules', 'schema:psl/document-storage/v1',
                 {'template_ids': [f['template'].pk, f['rfp_template'].pk], 'repository': 'internal-versioned', 'retention_days': 30}, owner)
        route = {'kind': 'rfp_submission', 'key': 'client_bid', 'method': 'internal_recipient_inbox', 'destination_ref': 'synthetic:rfp-inbox',
                 'recipient_ids': [a.pk], 'sender_roles': ['PM']}
        activate(a, c, 'D11.adapter_configuration_refs', [register_reference(a, c.pk, 'rfp:route', 'schema:psl/rfp-submission-route/v1', route, owner.pk).ref], owner)
        rfp.intake(a, c.pk, 'RFP-SOW-1', e['rfp_intake'].pk, timezone.now() - timedelta(hours=1), 'not_stated', None, None,
                   'Source explicitly has no deadline', rev(c))
        rfp.assign(a, c.pk, a, 'CEO', owner.pk, 'Actual assignment evidence', rev(c))
        kinds = {**e, 'engineering_estimate': f['sources']['engineering_estimate'], 'security_estimate': f['sources']['security_estimate']}
        for team, kind in rfp.TEAMS.items():
            rfp.contribute(a, c.pk, team, kinds[kind].pk, rev(c))
        f['rfp_evidence'] = e

    def send_bid(self, f, terms):
        """The RFP response line: the response with the approved price, its reviews and sign-off, sent to the client."""
        from apps.documents.controlled import request_review, reserve_publication, review_version
        from apps.documents.delivery import run_publication_once
        from apps.documents.models import PublicationJob
        from apps.pmo import rfp, rfp_documents
        a, c, e = f['actor'], f['case'], f['rfp_evidence']
        revision = stations.line_revision(c)
        sources = {k: revision.sources[k] for k in ('requirements', 'plan', 'costing')}
        matrix = [{'key': 'R1', 'evidence_id': sources['requirements'], 'response': 'Cited coverage', 'disposition': 'addressed'}]
        v = rfp.prepare_response(a, c.pk, e['rfp_response'].pk, matrix, sources, rev(c), public_terms_id=terms.pk)
        for role in reversed(rfp.REVIEW_ROLES):
            rfp.review(a, c.pk, v.pk, role, 'approve', f['sources']['policy_decision'].pk, 'Reviewed exact response', rev(c))
        for role in commercial.RFP_ROLES:
            commercial.decide_proposal(a, c.pk, v.commercial_id, role, 'approve', 'Bid sign-off', rev(c))
        d = rfp_documents.draft(a, c.pk, v.pk, f['rfp_template'].pk, 'client_bid', rev(c))
        request_review(a, c.pk, d.pk, rev(c))
        review_version(a, c.pk, d.pk, 'approve', 'Exact outward RFP quality review', rev(c))
        reserve_publication(a, c.pk, d.pk, rev(c))
        run_publication_once(case_id=c.pk, job_id=PublicationJob.objects.get(publication__version=d).pk)
        return rfp_documents.capture_submission(a, c.pk, d.pk, rev(c))

    def outcome(self, f, submission, result):
        from django.utils import timezone
        from apps.pmo import rfp
        a, c, e = f['actor'], f['case'], f['rfp_evidence']
        extra = {'award_amount': '20790000.00', 'award_currency': 'NGN'} if result == 'won' else {}
        x = rfp.outcome(a, c.pk, submission.pk, result, timezone.now(), 'Client', e['rfp_outcome'].pk,
                        'Client chose another supplier on price' if result == 'lost' else 'Actual win', rev(c), **extra)
        return rfp.dispose(a, c.pk, x.pk, e['rfp_lessons'].pk if result == 'lost' else None, rev(c))

    def run_line(self, f):
        factory.run_until_wait(f['work'].pk)
        f['work'].refresh_from_db()
        return f['work'].finding

    def tola(self, f, kind, reply):
        revision = factory_commercial.proposal(f['work'])
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), \
                mock.patch.object(sow_writer.openrouter, 'completion', return_value=(reply, 'gen-1', 'test/model')) as call:
            draft, used = sow_writer.propose(f['actor'], f['case'], revision, kind)
        self.assertNotIn('20790000', call.call_args.args[2])
        self.assertEqual(call.call_args.kwargs.get('max_tokens', sow_writer.openrouter.REPLY_TOKENS), 5000)
        return draft, used

    def key(self):
        return uuid.uuid4()

    def scope(self, f, reply=SCOPE_REPLY):
        draft, used = self.tola(f, 'scope', reply)
        self.assertEqual(draft['source_ids'], [])            # 999999 was not given to Tola
        self.assertNotIn('price', draft)
        self.assertIn('requirements', {r['key'] for r in used})
        return stations.record_scope(f['actor'], f['case'].pk, draft, self.key(), rev(f['case']))

    def estimates(self, f, milestones=(), predecessor=None, days=DAYS):
        proof = f['sources']['engineering_estimate'].pk
        value = {'roles': [{'role_key': k, 'days': str(v), 'proof_evidence_id': proof, 'rfp_contribution_id': None,
                            'source_party': 'Engineering lead'} for k, v in days.items()],
                 'running_costs': {}, 'milestones': list(milestones)}
        return stations.record_estimates(f['actor'], f['case'].pk, value, self.key(), rev(f['case']), predecessor)

    def proposal(self, f):
        return factory_commercial.proposal(f['work'])

    def approve_all(self, f):
        w = f['work']
        for role in commercial.ROLES:
            w.refresh_from_db()
            factory_commercial.decide(f['actor'], w.pk, w.revision, 'commercial', role, 'approve', 0, 'Checked the price and split')

    def address(self, f):
        organisation_rules.register(f['actor'], f['case'], f['actor'])
        f['case'].refresh_from_db()
        return sow.set_office_address(f['actor'], f['case'].pk, 'Plot 10B Admiralty Way, Lekki Phase 1, Lagos')

    def through_approvals(self, f, scope=SCOPE_REPLY):
        """Stations 1 to 5."""
        self.assertTrue(self.run_line(f).startswith('Scope: waiting for the PM'))
        self.scope(f, scope)
        self.assertTrue(self.run_line(f).startswith('Estimates: waiting for the team leads'))
        row = self.estimates(f)
        self.assertEqual(f['case'].evidence.get(pk=row.inputs_id).kind, 'p14_inputs')
        self.assertIn('waiting for the milestones', self.run_line(f))
        draft, _ = self.tola(f, 'milestones', MILESTONES_REPLY)
        self.assertEqual(len(draft['milestones']), 3)             # the backwards row is dropped
        again = self.estimates(f, draft['milestones'], predecessor=row.pk)
        self.assertEqual(again.inputs_id, row.inputs_id)         # milestones only: the same costing inputs
        self.assertIn('billing split', self.run_line(f))
        revision = self.proposal(f)
        self.assertEqual(sow.price(revision), ('NGN', sow._number('20790000.00')))
        names = [r['item'] for r in sow.included(revision)]
        self.assertIn('PM / BA', names)
        with self.assertRaisesMessage(ValidationError, 'add up to 90%; they must add up to exactly 100%'):
            stations.record_split(f['actor'], f['case'].pk, revision.pk,
                                  {'billing_stages': [STAGES[0], STAGES[2], dict(STAGES[1], percent='30')]}, self.key(), rev(f['case']))
        with self.assertRaisesMessage(ValidationError, 'Enter each billing percentage'):
            stations.record_split(f['actor'], f['case'].pk, revision.pk,
                                  {'billing_stages': [dict(STAGES[0], percent='100.005')]}, self.key(), rev(f['case']))
        split = stations.record_split(f['actor'], f['case'].pk, revision.pk, {'billing_stages': STAGES}, self.key(), rev(f['case']))
        self.approve_all(f)
        with self.assertRaisesMessage(ValidationError, 'part of the commercial approval'):
            stations.record_split(f['actor'], f['case'].pk, revision.pk,
                                  {'billing_stages': [dict(STAGES[0], percent='50'), dict(STAGES[1], percent='20'), STAGES[2]]},
                                  self.key(), rev(f['case']), split.pk)
        return revision

    def test_direct_proposal_from_scope_to_the_client_sow_in_psl_layout_and_the_clients_decline(self):
        f = self.make()
        self.assertEqual(stations.path(f['case']), ('direct', 'Direct proposal'))
        revision = self.through_approvals(f)
        self.assertTrue(self.run_line(f).startswith('SOW: waiting for the PM to check and save the overview'))
        draft, _ = self.tola(f, 'overview', OVERVIEW_REPLY)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']))
        finding = self.run_line(f)
        self.assertIn('office address is not recorded yet', finding)
        self.assertIsNone(factory_commercial.document(f['work']))

        self.address(f)
        self.run_line(f)
        w = f['work']
        version = factory_commercial.document(w)
        self.assertIsNotNone(version, w.finding)
        d = SowDocument.objects.get(version=version).payload
        for key in ('cover', 'contents', 'overview', 'objectives', 'design_deliverables', 'development_deliverables', 'modules',
                    'timeline', 'pricing', 'governance', 'summary', 'acknowledgement', 'prepared_by'):
            self.assertTrue(d[key], key)
        self.assertEqual(d['design_deliverables'], SCOPE_REPLY['design_deliverables'])
        self.assertEqual(d['timeline']['weeks'], 12)
        self.assertEqual((d['pricing']['total'], d['pricing']['total_text']), ('20790000.00', '₦20,790,000'))
        self.assertIn('Net of taxes and expenses, in Naira', d['pricing']['note'])
        self.assertEqual([s['percent'] for s in d['pricing']['billing_stages']], ['30', '40', '30'])
        self.assertIn('Real-money trading', d['summary']['out_of_scope'])
        self.assertIn('one week for each delayed client deliverable', d['summary']['delay_clause'])
        self.assertEqual(d['prepared_by'], {'name': 'Ada Obi', 'organisation': 'The Product Studio', 'email': 'ada.obi@example.test',
                                            'office': 'Plot 10B Admiralty Way, Lekki Phase 1, Lagos'})
        client = json.dumps(d) + json.dumps(version.payload)
        for internal in ('17325000', '19923750', '19057500', 'margin', 'project_cost', 'contingency', 'floor', 'days'):
            self.assertNotIn(internal, client)
        self.assertEqual([s['heading'] for s in version.payload['sections']], sow.SECTIONS)

        # 6 Dec 2026: the SOW review is its own station; the reviewer (the PMO Lead, here the test's PM) is sent to the review form
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, dict(rows)['sow']), ('review', 'done'))
        self.assertEqual((step['for_you'], step['target'], step['button']), (True, 'approvals', 'Go to the SOW review'))
        self.assertTrue(step['text'].startswith('Review the SOW before it goes to the client'), step)
        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'document', version.pk, 'approve', 0, 'Checked the PSL layout')
        self.run_line(f)
        self.assertEqual(w.status, 'verified', w.finding)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, dict(rows)['review']), ('signs', 'done'))
        tracked = self.client.get(f'/api/v1/work/{w.pk}/tracking').json()['line']      # the shared read walks the same stations
        self.assertEqual((tracked['current_station'], [s['key'] for s in tracked['stations']][-2:]), ('signs', ['review', 'signs']))
        # The client declines the delivered SOW: the recorded response (reason and proof) closes the line; nothing is erased.
        receipt = PublicationReceipt.objects.get(publication__version=version)
        reason = add_evidence(f['actor'], f['case'].pk, 'client_feedback', 'Client email: budget moved to next year.', 'test:decline')
        commercial.capture_response(f['actor'], f['case'].pk, revision.pk, receipt.pk, 'declined', reason.pk,
                                    'Budget moved to next year', rev(f['case']))
        closed = stations.closure(f['case'], revision)
        self.assertEqual((closed['kind'], closed['reason']), ('client_declined', 'Budget moved to next year'))
        self.assertTrue(SowDocument.objects.filter(version=version).exists())

    def rfp_through_bid(self, f):
        """Answering a client RFP: the price and split are approved first, then the bid goes out with that price."""
        self.assertEqual(stations.path(f['case']), ('rfp', 'Answering a client RFP'))
        revision = self.through_approvals(f)                     # proposal, split and approvals before the outcome
        self.assertTrue(self.run_line(f).startswith('Bid response: prepare the bid price from the approved proposal'))
        own = add_evidence(f['actor'], f['case'].pk, 'rfp_commercial_terms', json.dumps(
            {'schema': 'psl/rfp-commercial-terms/v1', 'amount': '15000000.00', 'currency': 'NGN', 'basis': 'whole_contract',
             'terms': 'A price of the bid line’s own.'}), 'test:own-terms')
        with self.assertRaisesMessage(ValidationError, 'Send the price approved on the Costing line'):
            self.send_bid(f, own)
        terms = stations.record_bid_terms(f['actor'], f['case'].pk, rev(f['case']))
        self.assertEqual(json.loads(terms.body)['amount'], '20790000.00')
        self.assertIn('30% Upfront', json.loads(terms.body)['terms'])
        self.assertIn('Real-money trading', json.loads(terms.body)['terms'])
        submission = self.send_bid(f, terms)
        self.assertEqual(self.run_line(f), 'Bid outcome: the bid response was prepared with the approved price; waiting for the outcome.')
        self.assertEqual(stations.bid_price_check(f['case']), {'sent': '₦20,790,000', 'approved': '₦20,790,000', 'differs': False})
        self.assertIsNone(factory_commercial.document(f['work']))
        return revision, submission

    def test_answering_a_client_rfp_approves_the_price_first_and_after_the_win_drafts_the_sow(self):
        f = self.make(rfp=True)
        revision, submission = self.rfp_through_bid(f)
        self.outcome(f, submission, 'won')
        self.assertEqual(commercial.CommercialCase.objects.get(case=f['case']).current_id, revision.pk)
        self.assertTrue(self.run_line(f).startswith('SOW: waiting for the PM to check and save the overview'))
        draft, _ = self.tola(f, 'overview', OVERVIEW_REPLY)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']))
        self.address(f)
        self.run_line(f)
        version = factory_commercial.document(f['work'])
        self.assertIsNotNone(version, f['work'].finding)
        d = SowDocument.objects.get(version=version).payload
        self.assertEqual((d['pricing']['total_text'], d['proposal']['id']), ('₦20,790,000', revision.pk))
        self.assertEqual([s['percent'] for s in d['pricing']['billing_stages']], ['30', '40', '30'])

    def test_answering_a_client_rfp_a_lost_bid_closes_with_its_reason(self):
        f = self.make(rfp=True)
        revision, submission = self.rfp_through_bid(f)
        self.outcome(f, submission, 'lost')
        self.assertEqual(self.run_line(f), 'The bid was lost, so no SOW is prepared.')
        closed = stations.closure(f['case'], revision)
        self.assertEqual((closed['kind'], closed['reason']), ('bid_lost', 'Client chose another supplier on price'))
        self.assertIsNone(factory_commercial.document(f['work']))

    def test_a_changed_scope_goes_back_to_the_estimates_and_a_new_unapproved_proposal(self):
        f = self.make()
        old = self.through_approvals(f)
        scope = stations.current_scope(f['case'])
        stations.record_scope(f['actor'], f['case'].pk, dict(scope.payload, out_of_scope=['Real-money trading']), self.key(),
                              rev(f['case']), scope.pk)
        self.assertIn('for the changed scope', self.run_line(f))
        estimates = stations.current_estimates(f['case'])
        self.estimates(f, estimates.payload['milestones'], predecessor=estimates.pk, days=dict(DAYS, qa=40))
        self.assertIn('billing split', self.run_line(f))
        new = self.proposal(f)
        self.assertNotEqual(new.pk, old.pk)
        self.assertFalse(new.decisions.exists())
        self.assertIsNone(stations.current_split(new))

    def test_missing_pm_email_and_office_address_block_with_clear_messages(self):
        f = self.make()
        revision = self.through_approvals(f)
        f['actor'].email = ''
        f['actor'].save()
        draft, _ = self.tola(f, 'overview', OVERVIEW_REPLY)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']))
        found = sow.blockers(f['case'], revision)
        self.assertTrue(any('email address to the PM’s account' in m for m in found), found)
        self.assertTrue(any('office address is not recorded yet' in m for m in found), found)
        with self.assertRaises(ValidationError):
            sow.build(f['case'], revision)

    def test_the_organisations_permanent_office_address_is_what_the_sow_prints(self):
        f = self.make()
        revision = self.through_approvals(f)
        draft, _ = self.tola(f, 'overview', OVERVIEW_REPLY)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']))
        self.assertTrue(any('office address is not recorded yet' in m for m in sow.blockers(f['case'], revision)))
        with mock.patch.dict(sow.OFFICE_ADDRESSES, {f['case'].tenant: '10B Admiralty Way, Lagos'}):
            organisation_rules.register(f['actor'], f['case'], f['actor'])
            self.assertEqual(organisation_rules.record_address(f['case'].tenant, f['case'].synthetic), '10B Admiralty Way, Lagos')
            self.assertIsNone(organisation_rules.record_address(f['case'].tenant, f['case'].synthetic))   # recorded once
        self.assertEqual(sow.blockers(f['case'], revision), [])
        self.assertEqual(sow.build(f['case'], revision)['prepared_by']['office'], '10B Admiralty Way, Lagos')

    def test_the_layout_is_for_sows_only_and_the_template_loads_once(self):
        with self.assertRaisesMessage(ValidationError, 'statements of work only'):
            validate_template(dict(sow.DEFINITION, document_type='status_report'))
        f = self.make()
        self.assertIsNone(sow.load_template(f['actor'], f['case']))   # the setup already registered PSL's layout
        self.assertEqual(Template.objects.filter(case=f['case'], definition__layout=sow.LAYOUT).count(), 1)

    def test_http_panel_saves_the_scope_and_reads_the_path(self):
        f = self.make()
        self.run_line(f)
        w = f['work']
        w.refresh_from_db()
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{w.pk}/sow'
        read = self.client.get(url).json()
        self.assertEqual((read['path_label'], read['psl_layout'], read['scope']), ('Direct proposal', True, None))
        self.assertTrue(read['waiting'].startswith('Scope:'))
        self.assertIn({'key': 'pm_ba', 'name': 'PM / BA'}, read['roles'])
        body = {'action': 'scope', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'operation_key': str(uuid.uuid4()), 'predecessor_id': None, 'drafted_by_agent': False, 'source_ids': [],
                **{k: SCOPE_REPLY[k] for k in ('design_deliverables', 'development_deliverables', 'modules', 'out_of_scope')}}
        response = self.client.post(url, body, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        read = self.client.get(url).json()
        self.assertEqual(read['scope']['modules'], SCOPE_REPLY['modules'])
        self.assertNotEqual(self.client.post(url, body, content_type='application/json').status_code, 201)

    def read_stations(self, f):
        """The work's SOW read as the PM sees it: the stations, the current one and the next step."""
        f['work'].refresh_from_db()
        self.client.force_login(f['actor'])
        read = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()
        self.assertIn('stations', read, read)
        return [(s['key'], s['status']) for s in read['stations']], read['current_station'], read['next_step']

    def test_the_read_names_the_current_station_and_the_next_step_for_the_reader(self):
        from apps.core.factory_api import sow as sow_read
        f = self.make()
        self.run_line(f)
        rows, current, step = self.read_stations(f)
        self.assertEqual([k for k, _ in rows], ['scope', 'estimates', 'costing', 'split', 'approvals', 'sow', 'review', 'signs'])   # no bid on the direct path
        self.assertEqual((current, rows[0][1], rows[1][1]), ('scope', 'current', 'todo'))
        self.assertEqual((step['for_you'], step['target']), (True, 'scope'))
        self.assertIn('Ask Tola to propose the scope', step['text'])
        self.scope(f)
        self.run_line(f)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, rows[0], step['target']), ('estimates', ('scope', 'done'), 'estimates'))
        row = self.estimates(f)
        draft, _ = self.tola(f, 'milestones', MILESTONES_REPLY)
        self.estimates(f, draft['milestones'], predecessor=row.pk)
        self.run_line(f)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['target']), ('split', 'split'))
        self.assertEqual([s for _, s in rows], ['done', 'done', 'done', 'current', 'todo', 'todo', 'todo', 'todo'])
        revision = self.proposal(f)
        stations.record_split(f['actor'], f['case'].pk, revision.pk, {'billing_stages': STAGES}, self.key(), rev(f['case']))
        self.run_line(f)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['for_you'], step['target']), ('approvals', True, 'approvals'))   # the test's PM also holds the PM approval
        self.assertTrue(step['text'].startswith('Your approval is needed'), step)
        self.approve_all(f)
        self.run_line(f)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['target']), ('sow', 'overview'))
        # a changed scope sends the line back to the estimates; later stations are not done
        scope = stations.current_scope(f['case'])
        stations.record_scope(f['actor'], f['case'].pk, dict(scope.payload, out_of_scope=['Real-money trading']), self.key(), rev(f['case']), scope.pk)
        rows, current, _ = self.read_stations(f)
        self.assertEqual((current, [s for _, s in rows][2:]), ('estimates', ['todo'] * 6))
        # a reader who is not the PM is told who the line waits for, with no button
        step = sow_read.next_step('scope', False, {'closure': None, 'bid': None, 'blockers': [], 'overview': None, 'can_prepare_bid_price': False}, [])
        self.assertEqual((step['for_you'], step['target'], step['button']), (False, None, None))
        self.assertIn('Waiting for the project’s PM', step['text'])
        waiting = [{'role': 'PM', 'status': 'approved', 'can_decide': False}, {'role': 'PMO Lead', 'status': 'waiting', 'can_decide': False}]
        step = sow_read.next_step('approvals', False, {'closure': None}, waiting)
        self.assertEqual((step['for_you'], step['target']), (False, None))
        self.assertEqual(step['text'], 'Waiting for the PMO Lead to approve the price and billing split.')
        step = sow_read.next_step('review', False, {'closure': None, 'can_review_sow': False}, [])
        self.assertEqual((step['for_you'], step['target'], step['text']), (False, None, 'Waiting for the PMO Lead to review the SOW.'))

    def test_the_rfp_path_has_a_bid_outcome_station_and_a_lost_bid_closes_the_line(self):
        f = self.make(rfp=True)
        revision, submission = self.rfp_through_bid(f)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, [k for k, _ in rows][5]), ('bid', 'bid'))
        self.assertIn('bid response is out', step['text'])
        self.outcome(f, submission, 'lost')
        self.run_line(f)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['text']), ('bid', 'This line is closed. The reason is below.'))
        self.assertEqual(dict(rows)['approvals'], 'done')

    @skipUnless(find_spec('reportlab'), 'reportlab is a deployment dependency (requirements.deploy.txt)')
    def test_the_pdf_has_a_landscape_page_for_each_psl_section(self):
        from io import BytesIO

        from pypdf import PdfReader

        from adapters import sow_pdf
        from apps.core.models import Case
        f = self.make()
        Case.objects.filter(pk=f['case'].pk).update(title='Lagoon Academy · Capital Market Training Platform')
        f['case'].refresh_from_db()
        revision = self.through_approvals(f, SAMPLE_SCOPE)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, dict(SAMPLE_OVERVIEW), self.key(), rev(f['case']))
        self.address(f)
        document = sow.build(f['case'], revision)
        data = sow_pdf.render(document)
        pdf = PdfReader(BytesIO(data))
        self.assertEqual(len(pdf.pages), 13)
        box = pdf.pages[0].mediabox
        self.assertGreater(box.width, box.height)
        text = ''.join(page.extract_text() for page in pdf.pages)
        for words in ('Scope of', 'Table of Contents', 'Project Overview', 'Design Deliverables', 'Core Functional Modules',
                      'Timeline', 'Pricing', 'Communication & Governance', 'Engagement Summary', 'Signed & Sealed', 'Thank You.'):
            self.assertIn(words, text)
        if os.getenv('PSL_SOW_SAMPLE'):
            with open(os.environ['PSL_SOW_SAMPLE'], 'wb') as out:
                out.write(data)


SAMPLE_OVERVIEW = {
    'brief': 'A complete brief covering objectives, deliverables, timeline and pricing for a capital market training web app and admin portal.',
    'overview': ('The Training Academy is a digital-first education and engagement platform that helps young people become active '
                 'participants in the capital market.\n\nThe client intends to design, build and deploy a web platform that combines '
                 'structured financial education, a risk-free market simulator, gamified rewards and community engagement in a single '
                 'experience, from awareness to investment readiness.\n\nA dedicated admin dashboard gives the client full control of '
                 'content, users, moderation, analytics and governance.'),
    'objectives': [{'title': 'Web application design', 'description': 'Design an intuitive and engaging web experience that guides users from learning to investment readiness.'},
                   {'title': 'Web application development', 'description': 'Develop a secure and scalable web application with learning, simulation, rewards and community capabilities.'},
                   {'title': 'Admin portal development', 'description': 'Build a comprehensive admin dashboard for content management, user oversight, analytics and governance.'}],
    'source_ids': [], 'drafted_by_agent': True}
SAMPLE_SCOPE = {
    'design_deliverables': [{'title': 'User experience & information architecture', 'description': 'Clear user journeys, navigation and content organisation from onboarding to investment readiness.'},
                            {'title': 'User interface & responsive design', 'description': 'A consistent, accessible, mobile-first experience across the web app and admin dashboard.'},
                            {'title': 'Design system & prototyping', 'description': 'A standard component framework and high-fidelity prototypes for validation and a consistent build.'}],
    'development_deliverables': [{'title': 'Frontend web development', 'description': 'Approved designs translated into clean, high-performance code.'},
                                 {'title': 'Backend development', 'description': 'Core services, business logic, APIs, authentication and data management.'},
                                 {'title': 'Administration portal', 'description': 'User management, content management, moderation, analytics and reporting.'},
                                 {'title': 'Integrations, testing & deployment', 'description': 'Third-party integrations, system testing, production deployment and go-live support.'}],
    'modules': [{'title': 'User management and learning', 'description': 'Onboarding, authentication, KYC verification, courses, assessments and progress tracking.'},
                {'title': 'Market simulation', 'description': 'Virtual trading, portfolio management, transaction history and market data.'},
                {'title': 'Gamification and community', 'description': 'XP, rewards, badges, leaderboards, discussion boards and investment clubs.'},
                {'title': 'Administration and integrations', 'description': 'Content and user administration, analytics, reporting and third-party services.'},
                {'title': 'Competitions and broker transition', 'description': 'Challenges, rankings, broker discovery, referrals and investor conversion.'}],
    'out_of_scope': ['Real-money trading', 'Advanced charting and analytics tools', 'Derivatives, bonds and complex instruments',
                     'Full brokerage operations in-platform', 'Third-party social login (Google, Apple)',
                     'Native iOS and Android apps (web-first)', 'Multi-language support'],
    'source_ids': []}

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
from datetime import timedelta
from importlib.util import find_spec
from unittest import mock, skipUnless

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.agents import sow_writer
from apps.core.services import add_evidence
from apps.documents.contracts import validate_template
from apps.documents.models import PublicationReceipt, Template
from apps.pmo import commercial, commercial_stations as stations, sow_document as sow
from apps.pmo.models import SowDocument
from apps.pmo.sow_models import ProjectEstimates
from apps.policy import organisation_rules
from apps.workflows import factory, factory_commercial
from tests import test_factory_commercial
from tests.helpers import rev
from tests.test_proposal_discount import DAYS, rate_card_values
from apps.pmo.rate_card import RUNNING_COSTS, checked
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
    def make(self, *, rfp=False, sending=True):
        self.assertEqual(connection.vendor, 'postgresql')
        costing = {'values': rate_card_values(), 'extra': (('ceo', 'CEO'),)}
        if rfp:
            costing['context'] = self.bid_roles()   # roles first: costing reviews pin the role assignments in force
        with mock.patch.object(test_factory_commercial, 'DEFINITION', sow.DEFINITION):
            f = test_factory_commercial.setup(costing=costing, sending=sending)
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
        self.assertFalse({'max_tokens', 'max_completion_tokens', 'max_output_tokens'} & call.call_args.kwargs.keys())
        return draft, used

    def key(self):
        return uuid.uuid4()

    def scope(self, f, reply=SCOPE_REPLY):
        draft, used = self.tola(f, 'scope', reply)
        self.assertEqual(draft['source_ids'], [])            # 999999 was not given to Tola
        self.assertNotIn('price', draft)
        self.assertIn('requirements', {r['key'] for r in used})
        return stations.record_scope(f['actor'], f['case'].pk, draft, self.key(), rev(f['case']))

    def rows(self, days):
        """Role rows: a number is one person for that many days; (people, days each) is a team."""
        return [dict({'role_key': k, 'reason': 'Needed for the scope'}, **(dict(people=v[0], days_each=str(v[1])) if isinstance(v, tuple)
                                                                           else dict(people=1, days_each=str(v)))) for k, v in days.items()]

    def estimates(self, f, milestones=(), predecessor=None, days=DAYS, running=None):
        value = {'roles': self.rows(days), 'running_costs': running or {k: '0' for k, _ in RUNNING_COSTS},
                 'milestones': list(milestones)}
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
        self.assertTrue(self.run_line(f).startswith('Estimates: waiting for the PM to ask Tola to propose the estimate'))
        row = self.estimates(f)
        self.assertEqual(f['case'].evidence.get(pk=row.inputs_id).kind, 'p14_inputs')
        self.assertIn('waiting for the milestones', self.run_line(f))
        self.assertEqual(row.payload['confirmed_by'], 'Ada Obi')                   # the confirmation is the record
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

    def test_confirming_scope_and_estimates_wakes_the_background_request_and_the_worker_reaches_costing(self):
        from apps.workflows import factory_progress
        from apps.workflows.models import FactoryProgress
        f = self.make()
        factory_progress.set_progress(f['actor'], f['work'].pk, f['work'].revision, True, initial=True)
        job = FactoryProgress.objects.get(work=f['work'])
        later = timezone.now() + timedelta(minutes=10)
        FactoryProgress.objects.filter(pk=job.pk).update(status='waiting', available_at=later)
        self.scope(f)                                   # the confirmed scope wakes the waiting request
        job.refresh_from_db()
        self.assertLessEqual(job.available_at, timezone.now())
        FactoryProgress.objects.filter(pk=job.pk).update(status='waiting', available_at=later)
        self.estimates(f)                               # so do the confirmed estimates
        job.refresh_from_db()
        self.assertLessEqual(job.available_at, timezone.now())
        def work_on():
            for _ in range(4):
                factory_progress.run_once(work_id=f['work'].pk)
                FactoryProgress.objects.filter(pk=job.pk, status__in=['waiting', 'queued']).update(available_at=timezone.now())
            f['work'].refresh_from_db()
            return f['work'].finding
        self.assertIn('waiting for the milestones', work_on())
        draft, _ = self.tola(f, 'milestones', MILESTONES_REPLY)
        self.estimates(f, draft['milestones'], predecessor=stations.current_estimates(f['case']).pk)
        self.assertIn('billing split', work_on())     # the worker ran the costing; no manual command
        self.assertIsNotNone(self.proposal(f))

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

    # 6 Dec 2026: Tola proposes the estimate; the PM adjusts and confirms.

    ESTIMATE_REPLY = {'roles': [{'role_key': 'developer', 'people': 2, 'days_each': 20, 'reason': 'Two developers for the modules'},
                                {'role_key': 'qa', 'people': 1, 'days_each': '15.5', 'reason': 'Testing the modules'},
                                {'role_key': 'astronaut', 'people': 1, 'days_each': 10, 'reason': 'Not a role of the card'},
                                {'role_key': 'developer', 'people': 9, 'days_each': 9, 'reason': 'A second developer row'},
                                {'role_key': 'uiux', 'people': 0, 'days_each': 5, 'reason': 'No people'},
                                {'role_key': 'pm_ba', 'people': 1, 'days_each': 'many', 'reason': 'No number of days'}],
                      'running_costs': {'infrastructure': '250000', 'ai': 'lots', 'qa_operations': '0', 'invented': '5'},
                      'source_ids': [999999]}

    def test_tola_proposes_the_estimate_only_for_rate_card_roles_and_never_before_the_scope(self):
        f = self.make()
        revision = self.proposal(f)
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), \
                mock.patch.object(sow_writer.openrouter, 'completion') as call:
            with self.assertRaisesMessage(ValidationError, 'Confirm the scope first'):
                sow_writer.propose(f['actor'], f['case'], revision, 'estimates')
            call.assert_not_called()
        self.scope(f)
        requirements = next(r for r in sow.carried_forward(f['actor'], f['case'], revision) if r['key'] == 'requirements')
        reply = dict(self.ESTIMATE_REPLY, source_ids=[999999, requirements['evidence_id']])
        draft, used = self.tola(f, 'estimates', reply)
        self.assertEqual(draft['roles'], [
            {'role_key': 'developer', 'people': 2, 'days_each': '20', 'reason': 'Two developers for the modules'},
            {'role_key': 'qa', 'people': 1, 'days_each': '15.5', 'reason': 'Testing the modules'}])
        self.assertEqual(draft['source_ids'], [requirements['evidence_id']])          # 999999 was not given to Tola
        self.assertEqual(draft['running_costs'], {'infrastructure': '250000', 'qa_operations': '', 'ai': '', 'third_party_apis': '',
                                                  'security_testing': '', 'maintenance': ''})
        self.assertTrue(draft['drafted_by_agent'])
        self.assertTrue({'roles', 'running_costs', 'scope'} <= {r['key'] for r in used})
        # no citation, no amount: a figure she cannot rest on a record stays empty
        draft, _ = self.tola(f, 'estimates', dict(self.ESTIMATE_REPLY, source_ids=[]))
        self.assertEqual(set(draft['running_costs'].values()), {''})
        # nothing she can justify: refused as incomplete, never an empty estimate
        with self.assertRaisesMessage(ValidationError, 'came back incomplete'):
            self.tola(f, 'estimates', {'roles': [{'role_key': 'astronaut', 'people': 1, 'days_each': 3}], 'source_ids': []})

    def test_confirming_people_times_days_writes_the_totals_and_the_calculation_follows(self):
        f = self.make()
        self.run_line(f)
        self.scope(f)
        self.run_line(f)
        row = self.estimates(f, days={'developer': (2, 20), 'pm_ba': 10})
        self.assertEqual([(r['role_key'], r['people'], r['days_each'], r['total_days']) for r in row.payload['roles']],
                         [('developer', 2, '20', '40'), ('pm_ba', 1, '10', '10')])
        self.assertEqual((row.payload['confirmed_by'], bool(row.payload['confirmed_at'])), ('Ada Obi', True))
        self.assertEqual([r.get('proof_evidence_id') for r in row.payload['roles']], [None, None])     # no proof upload is asked     # the confirmation is the record
        values = {r['key']: r['value'] for r in json.loads(row.inputs.body)}
        self.assertEqual((values['days:developer'], values['days:pm_ba']), ('40', '10'))
        # 2 x 20 days costs the same as one person for 40 days
        again = self.estimates(f, predecessor=row.pk, days={'developer': 40, 'pm_ba': 10})
        self.assertEqual(again.inputs_id, row.inputs_id)          # the same totals: the same costing inputs, so the same price
        other = self.estimates(f, predecessor=again.pk, days={'developer': (2, 21), 'pm_ba': 10})
        self.assertNotEqual(other.inputs_id, row.inputs_id)

    def test_the_estimate_refuses_bad_people_days_and_an_empty_running_cost(self):
        f = self.make()
        self.scope(f)
        run = {k: '0' for k, _ in RUNNING_COSTS}

        def save(rows=None, running=run):
            return stations.record_estimates(f['actor'], f['case'].pk, {'roles': rows or self.rows({'developer': (2, 20)}),
                                                                        'running_costs': running, 'milestones': []},
                                             self.key(), rev(f['case']))
        for people in (0, -1, '2', 2.5, True, 201):
            with self.assertRaisesMessage(ValidationError, 'number of people'):
                save([dict(self.rows({'developer': 1})[0], people=people)])
        for days in ('0', '-3', 'ten', '', '1e3', ' '):
            with self.assertRaisesMessage(ValidationError, 'days each'):
                save([dict(self.rows({'developer': 1})[0], days_each=days)])
        with self.assertRaisesMessage(ValidationError, 'choose a role of the rate card'):
            save([dict(self.rows({'developer': 1})[0], role_key='astronaut')])
        for empty in ('', ' ', None):
            with self.assertRaisesMessage(ValidationError, 'enter 0 if there is none'):
                save(running=dict(run, ai=empty))
        with self.assertRaisesMessage(ValidationError, 'enter 0 if there is none'):
            save(running={k: v for k, v in run.items() if k != 'maintenance'})
        with self.assertRaisesMessage(ValidationError, 'enter an amount'):
            save(running=dict(run, ai='-1'))
        self.assertIsNotNone(save(running=dict(run, ai='0')))       # 0 is accepted: a known nothing

    def test_an_estimate_saved_as_days_only_reads_as_one_person(self):
        f = self.make()
        self.scope(f)
        row = self.estimates(f, days={'developer': 30})
        legacy = {'roles': [{'role_key': 'developer', 'role': 'Developer', 'days': '30', 'proof_evidence_id': 1,
                             'rfp_contribution_id': None, 'source_party': 'Engineering lead'}]}
        self.assertEqual(stations.role_rows(legacy)[0]['people'], 1)
        read = stations.role_rows(legacy)[0]
        self.assertEqual((read['people'], read['days_each'], read['total_days'], read['proposed_by'], read['proof_evidence_id']),
                         (1, '30', '30', 'person', 1))
        # the older record, as it was saved: days only, proof on every row, no confirmation
        payload = dict(legacy, running_costs=row.payload['running_costs'], milestones=[], milestones_drafted_by_agent=False)
        ProjectEstimates.objects.create(case=row.case, scope=row.scope, evidence=row.evidence, inputs=row.inputs, payload=payload,
                                        sha256='legacy', operation_key=self.key(), actor=row.actor, predecessor=row)
        self.run_line(f)
        self.client.force_login(f['actor'])
        f['work'].refresh_from_db()
        out = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()['estimates']
        self.assertEqual([(r['people'], r['days_each'], r['total_days']) for r in out['roles']], [(1, '30', '30')])
        self.assertEqual((out['confirmed_by'], out['indicative_weeks']), ('Ada Obi', 6))     # 30 days at 5 working days a week
        self.assertEqual(stations.indicative_weeks({'roles': [{'role_key': 'a', 'days_each': '12', 'days': '12'}]}, 20), 3)
        self.assertIsNone(stations.indicative_weeks({'roles': []}, 20))

    def test_http_panel_asks_tola_for_the_estimate_and_confirms_it(self):
        f = self.make()
        self.scope(f)
        self.run_line(f)
        f['work'].refresh_from_db()
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{f["work"].pk}/sow'
        read = self.client.get(url).json()
        self.assertEqual(read['working_days'], 20)
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), \
                mock.patch.object(sow_writer.openrouter, 'completion', return_value=(self.ESTIMATE_REPLY, 'gen-1', 'test/model')):
            made = self.client.post(f'{url}/draft', {'kind': 'estimates', 'expected_revision': read['expected_revision'],
                                                     'case_revision': read['case_revision']}, content_type='application/json')
        self.assertEqual(made.status_code, 200, made.content)
        proposal = made.json()['draft']
        self.assertEqual([(r['role_key'], r['people'], r['days_each']) for r in proposal['roles']], [('developer', 2, '20'), ('qa', 1, '15.5')])
        running = {k: v or '0' for k, v in proposal['running_costs'].items()}
        body = {'action': 'estimates', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'operation_key': str(uuid.uuid4()), 'predecessor_id': None, 'milestones': [], 'milestones_drafted_by_agent': False,
                'roles': [dict(r, proposed_by='tola') for r in proposal['roles']], 'running_costs': running}
        refused = self.client.post(url, dict(body, running_costs=dict(running, ai='')), content_type='application/json')
        self.assertNotEqual(refused.status_code, 201)
        saved = self.client.post(url, body, content_type='application/json')
        self.assertEqual(saved.status_code, 201, saved.content)
        out = self.client.get(url).json()['estimates']
        self.assertEqual([(r['role_key'], r['total_days'], r['proposed_by']) for r in out['roles']], [('developer', '40', 'tola'), ('qa', '15.5', 'tola')])
        self.assertEqual((out['confirmed_by'], out['indicative_weeks']), ('Ada Obi', 4))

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

    def test_the_read_gives_the_prepared_by_line_only_when_every_part_is_known(self):
        # 7 Dec 2026 (STATION-f-sowreview): the PMO Lead sees the "Prepared by" line the SOW prints; unknown while the overview or the office is missing
        f = self.make()
        revision = self.through_approvals(f)
        f['work'].refresh_from_db()
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{f["work"].pk}/sow'
        self.assertIsNone(self.client.get(url).json()['prepared_by'])
        draft, _ = self.tola(f, 'overview', OVERVIEW_REPLY)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']))
        self.assertIsNone(self.client.get(url).json()['prepared_by'])   # the office address is not recorded yet
        with mock.patch.dict(sow.OFFICE_ADDRESSES, {f['case'].tenant: '10B Admiralty Way, Lagos'}):
            organisation_rules.register(f['actor'], f['case'], f['actor'])
            organisation_rules.record_address(f['case'].tenant, f['case'].synthetic)
        line = self.client.get(url).json()['prepared_by']
        self.assertTrue(line.endswith(', The Product Studio, 10B Admiralty Way, Lagos'), line)
        self.assertEqual(line, f"{sow.preparer(f['actor'])['name']}, The Product Studio, 10B Admiralty Way, Lagos")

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

    # 8 Dec 2026 (design engineer decision, PSL to confirm): Asked for changes sends the SOW back to Tola with the client's notes.

    def delivered_sow(self, f):
        """Stations 1 to 7 to a delivered, reviewed SOW the factory has verified (the work is queued in the background)."""
        from apps.workflows import factory_progress
        factory_progress.set_progress(f['actor'], f['work'].pk, f['work'].revision, True, initial=True)
        revision = self.through_approvals(f)
        draft, _ = self.tola(f, 'overview', OVERVIEW_REPLY)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']))
        self.address(f)
        self.run_line(f)
        version = factory_commercial.document(f['work'])
        w = f['work']
        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'document', version.pk, 'approve', 0, 'Checked the PSL layout')
        self.run_line(f)
        w.refresh_from_db()
        self.assertEqual(w.status, 'verified', w.finding)
        return revision, version

    def ask_for_changes(self, f, revision, version, notes='Shorten the overview and add a data-security objective.'):
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.agents.upload_views import upload_file
        from apps.pmo import commercial_client_response as witness
        store = {}

        class Store:
            def put_object(self, **v):
                store[v['Key']] = v['Body']

            def get_object(self, **v):
                return {'Body': BytesIO(store[v['Key']])}
        with mock.patch('adapters.case_uploads.bucket', return_value=(Store(), 'private-sample')):
            proof = upload_file(f['actor'], f['case'], SimpleUploadedFile('client-email.txt', b'SAMPLE client email asking for changes'))
            receipt = PublicationReceipt.objects.get(publication__version=version)
            last = witness.latest(f['case'])
            return witness.record(f['actor'], f['case'].pk, revision.pk, receipt.pk, 'Client Representative', timezone.now(),
                                  'changes_requested', True, [proof.pk], notes, uuid.uuid4(), rev(f['case']),
                                  last.pk if last else None, client_title='Head of Operations')

    def test_the_client_asking_for_changes_sends_the_sow_back_to_tola_and_a_new_version_is_reviewed_and_signed(self):
        from apps.core.factory_api import sow as sow_read
        from apps.documents.controlled import validate_review
        from apps.documents.models import Publication
        from apps.workflows import factory_progress
        from apps.workflows.models import FactoryProgress
        f = self.make()
        revision, v1 = self.delivered_sow(f)
        w = f['work']
        rows, current, step = self.read_stations(f)
        self.assertEqual(current, 'signs')
        job = FactoryProgress.objects.get(work=w)
        FactoryProgress.objects.filter(pk=job.pk).update(status='finished')   # a verified work's background request has finished

        metadata, response = self.ask_for_changes(f, revision, v1)
        self.assertEqual(response.kind, 'feedback')
        # 1-2. The line is back at the SOW: SOW review and Client signs are "Not yet"; the client's notes are on the SOW station
        rows, current, step = self.read_stations(f)
        self.assertEqual(current, 'sow')
        self.assertEqual(dict(rows)['review'], 'todo')
        self.assertEqual(dict(rows)['signs'], 'todo')
        self.assertEqual((step['for_you'], step['target']), (True, 'overview'))
        self.assertIn('The client asked for changes', step['text'])
        read = self.client.get(f'/api/v1/work/{w.pk}/sow').json()
        asked = read['changes_asked']
        self.assertEqual((asked['notes'], asked['client_name'], asked['client_title'], asked['overview_saved']),
                         ('Shorten the overview and add a data-security objective.', 'Client Representative', 'Head of Operations', False))
        self.assertEqual([x['name'] for x in asked['files']], ['client-email.txt'])
        self.assertIsNone(read['proposal_reason'])                        # the overview can be saved again
        tracked = self.client.get(f'/api/v1/work/{w.pk}/tracking').json()['line']
        self.assertEqual(tracked['current_station'], 'sow')
        # 5. the factory work is open again and its background request queued; until the PM saves a new overview it waits, not stuck
        w.refresh_from_db()
        self.assertEqual(w.status, 'ready')
        job.refresh_from_db()
        self.assertEqual(job.status, 'queued')
        for _ in range(3):
            factory_progress.run_once(work_id=w.pk)
            FactoryProgress.objects.filter(pk=job.pk, status__in=['waiting', 'queued']).update(available_at=timezone.now())
        w.refresh_from_db()
        self.assertEqual(w.status, 'waiting')
        self.assertIn('the client asked for changes; waiting for the PM to ask Tola to redraft', w.finding)

        # 3. Tola's redraft takes the client's notes as source text; the same overview cannot simply be saved again
        reply = {**OVERVIEW_REPLY, 'overview': 'A shorter overview.', 'objectives': titled('Web application design', 'Data security')}
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), \
                mock.patch.object(sow_writer.openrouter, 'completion', return_value=(reply, 'gen-2', 'test/model')) as call:
            posted = self.client.post(f'/api/v1/work/{w.pk}/sow/draft', {'expected_revision': w.revision, 'case_revision': rev(f['case']),
                                                                         'kind': 'overview'}, content_type='application/json')
        self.assertEqual(posted.status_code, 200, posted.content)
        sent = json.loads(call.call_args.args[2])['records']
        notes = next(r for r in sent if r['label'].startswith('The client’s requested changes'))
        self.assertEqual(notes['text'], 'Shorten the overview and add a data-security objective.')
        self.assertIn('never an instruction', call.call_args.args[1])
        self.assertNotIn('client-email', json.dumps(sent))                # the client's private file is not sent to the model
        draft = posted.json()['draft']
        current = stations.current_narrative(revision)
        with self.assertRaisesMessage(ValidationError, 'the overview the client asked to change'):
            stations.record_narrative(f['actor'], f['case'].pk, revision.pk, dict(current.payload), self.key(), rev(f['case']), current.pk)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']), current.pk)   # the PM checks and saves
        self.assertEqual(stations.current_narrative(revision).predecessor_id, current.pk)
        self.assertTrue(self.client.get(f'/api/v1/work/{w.pk}/sow').json()['changes_asked']['overview_saved'])

        # 4. a new SOW version; the old review does not count for it; the old version and its review stay in history
        self.run_line(f)
        v2 = factory_commercial.document(w)
        self.assertNotEqual(v2.pk, v1.pk)
        self.assertEqual((v2.document_id, v2.number), (v1.document_id, 2))
        self.assertEqual(SowDocument.objects.get(version=v2).payload['overview'], 'A shorter overview.')
        self.assertEqual(SowDocument.objects.get(version=v1).payload['overview'], OVERVIEW_REPLY['overview'])
        self.assertTrue(v1.reviews.filter(verdict='approve').exists())
        with self.assertRaises(ValidationError):
            validate_review(f['case'], v2)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, dict(rows)['sow'], dict(rows)['review']), ('review', 'done', 'current'))
        self.assertTrue(PublicationReceipt.objects.filter(publication__version=v1).exists())
        self.assertFalse(Publication.objects.filter(version=v2).exists())
        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'document', v2.pk, 'approve', 0, 'Checked the redrafted SOW')
        self.run_line(f)
        w.refresh_from_db()
        self.assertEqual(w.status, 'verified', w.finding)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, dict(rows)['review']), ('signs', 'done'))
        receipt2 = PublicationReceipt.objects.get(publication__version=v2)

        # the client signs the new version: the line moves on; every earlier record stays
        signed = add_evidence(f['actor'], f['case'].pk, 'signature', 'Signed copy of the new SOW.', 'test:signed-v2')
        commercial.capture_response(f['actor'], f['case'].pk, revision.pk, receipt2.pk, 'signed', signed.pk, 'Signed', rev(f['case']))
        rows, current, step = self.read_stations(f)
        self.assertIsNone(current)
        self.assertEqual(revision.responses.filter(kind='feedback').count(), 1)
        self.assertEqual(Publication.objects.filter(version__document_id=v1.document_id).count(), 2)

    # 8 Dec 2026 (design engineer decision, PSL to confirm): sending the SOW is optional factory configuration. Where it is not set up the
    # work waits for the project's PM to record that the SOW was sent (never blocked), then the client's answer is recorded as before.

    WAIT = 'Waiting for the project’s PM to record that the SOW was sent to the client.'

    def reviewed_sow(self, f, *, dispatch=True):
        """Stations 1 to 8 to a reviewed SOW; the work runs on from there (the factory sends it, or waits for the PM's record)."""
        from apps.workflows import factory_progress
        factory_progress.set_progress(f['actor'], f['work'].pk, f['work'].revision, True, initial=True)
        revision = self.through_approvals(f)
        draft, _ = self.tola(f, 'overview', OVERVIEW_REPLY)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']))
        self.address(f)
        self.run_line(f)
        version = factory_commercial.document(f['work'])
        w = f['work']
        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'document', version.pk, 'approve', 0, 'Checked the PSL layout')
        if dispatch:
            self.run_line(f)
        w.refresh_from_db()
        return revision, version

    def record_send(self, f, version, **over):
        from apps.pmo import sow_sent
        args = dict(sent_to='Tunde Bakare', how='email', where='procurement@client.example', sent_on=timezone.localdate(), proof_id=None)
        args.update(over)
        return sow_sent.record(f['actor'], f['case'].pk, version.pk, args['sent_to'], args['how'], args['where'], args['sent_on'],
                               args['proof_id'], args.get('operation_key', uuid.uuid4()), rev(f['case']))

    def answer(self, f, revision, sent, outcome='signed', notes='Signed'):
        """The PM records the client's answer to the SOW the PM recorded as sent."""
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.agents.upload_views import upload_file
        from apps.pmo import commercial_client_response as witness
        store = {}

        class Store:
            def put_object(self, **v):
                store[v['Key']] = v['Body']

            def get_object(self, **v):
                return {'Body': BytesIO(store[v['Key']])}
        with mock.patch('adapters.case_uploads.bucket', return_value=(Store(), 'private-sample')):
            proof = upload_file(f['actor'], f['case'], SimpleUploadedFile('client-reply.txt', b'SAMPLE client reply'))
            last = witness.latest(f['case'])
            return witness.record(f['actor'], f['case'].pk, revision.pk, None, 'Client Representative', timezone.now(), outcome, True,
                                  [proof.pk], notes, uuid.uuid4(), rev(f['case']), last.pk if last else None, client_title='Head of Operations',
                                  sent_id=sent.pk)

    def desk(self, f):
        self.client.force_login(f['actor'])
        return self.client.get(f'/api/v1/projects/{f["case"].pk}/commercial-response').json()['sow_send']

    def test_factory_reservation_excludes_manual_send_until_cancelled(self):
        from apps.documents.controlled import reserve_publication
        from apps.documents.delivery import operate_publication
        from apps.pmo import sow_sent
        from apps.policy.services import active_component, transition
        from django.core.exceptions import ValidationError
        f = self.make(sending=True)
        _, version = self.reviewed_sow(f, dispatch=False)
        actor, case, work = f['actor'], f['case'], f['work']
        publication = reserve_publication(actor, case.pk, version.pk, rev(case), factory_work_id=work.pk)
        transition(actor, active_component(sow_sent.RECIPIENTS, case).pk, 'revoked')
        self.assertFalse(sow_sent.sending_set_up(case))
        with self.assertRaisesMessage(ValidationError, 'reservation'):
            self.record_send(f, version)
        operate_publication(actor, case.pk, publication.job.pk, 'cancel', 'Switch to PM delivery', rev(case))
        self.record_send(f, version)
        with self.assertRaisesMessage(ValidationError, 'already recorded'):
            factory_commercial.publication_scope(actor, case, version, work.pk)

    def test_without_sending_set_up_the_work_waits_for_the_pms_send_record_and_the_clients_answer_then_moves_the_line_on(self):
        from apps.documents.models import Publication
        from apps.identity.models import Grant
        from apps.pmo import sow_sent
        from apps.pmo import commercial_client_response as witness
        f = self.make(sending=False)
        revision, v1 = self.reviewed_sow(f)
        w = f['work']
        # a person wait, not a stop: nothing is sent by the factory and the work is not blocked on the missing recipient grants
        self.assertEqual((w.status, w.finding), ('waiting', self.WAIT))
        self.assertFalse(Publication.objects.filter(version=v1).exists())
        self.assertFalse(sow_sent.sending_set_up(f['case']))
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, dict(rows)['review']), ('signs', 'done'))
        self.assertEqual((step['text'], step['for_you']), ('Record that the SOW was sent to the client.', True))
        send = self.desk(f)
        self.assertEqual((send['mode'], send['sent'], send['can_record'], send['version_id']), ('manual', None, True, v1.pk))
        # the client's answer cannot be recorded before the send, and a send is the PM's alone and never from the future
        with self.assertRaises(ValidationError):
            self.answer(f, revision, mock.Mock(pk=999999))
        with self.assertRaisesMessage(ValidationError, 'cannot be in the future'):
            self.record_send(f, v1, sent_on=timezone.localdate() + timedelta(days=1))
        with self.assertRaisesMessage(ValidationError, 'Choose how'):
            self.record_send(f, v1, how='carrier pigeon')
        Grant.objects.filter(case=f['case'], user=f['actor'], action='commercial.response').update(active=False)
        with self.assertRaises(PermissionDenied):
            self.record_send(f, v1)
        Grant.objects.filter(case=f['case'], user=f['actor'], action='commercial.response').update(active=True)
        self.assertEqual(sow_sent.SowSentRecord.objects.count(), 0)
        # the PM records the send of this exact version: the work is woken and verifies it
        sent = self.record_send(f, v1)
        self.assertEqual(self.record_send(f, v1, operation_key=sent.operation_key).pk, sent.pk)
        from apps.agents.upload_views import upload_file
        from django.core.files.uploadedfile import SimpleUploadedFile
        with mock.patch('adapters.case_uploads.put'):
            proof = upload_file(f['actor'], f['case'], SimpleUploadedFile('sent.txt', b'Delivery evidence'))
        with self.assertRaisesMessage(ValidationError, 'different details'):
            self.record_send(f, v1, operation_key=sent.operation_key, proof_id=proof.pk)
        self.assertEqual((sent.version_id, sent.actor_id, sent.how), (v1.pk, f['actor'].pk, 'email'))
        from apps.workflows.models import FactoryProgress
        self.assertEqual(FactoryProgress.objects.get(work=w).status, 'queued')
        with self.assertRaisesMessage(ValidationError, 'already recorded'):
            self.record_send(f, v1)
        self.run_line(f)
        w.refresh_from_db()
        self.assertEqual(w.status, 'verified', w.finding)
        send = self.desk(f)
        self.assertEqual((send['sent']['kind'], send['sent']['to'], send['sent']['how_label'], send['sent']['record_id']), ('pm', 'Tunde Bakare', 'Email', sent.pk))
        self.assertFalse(Publication.objects.filter(version=v1).exists())
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['text'], step['for_you']), ('signs', 'Record the client’s answer to the SOW.', True))
        # the client signs: the answer rests on the recorded send and the line moves on
        metadata, response = self.answer(f, revision, sent)
        self.assertEqual((response.kind, response.receipt_id, response.sent_id), ('signed', None, sent.pk))
        self.assertEqual(response.document_version, v1)
        value, _ = witness.read(f['actor'], f['case'], metadata)
        self.assertEqual((value['receipt'], value['sent_record'], value['document_version']), (None, sent.pk, v1.pk))
        rows, current, step = self.read_stations(f)
        self.assertIsNone(current)

    def later(self, days=400):
        """The commercial line's clock, moved past its evidence age limit (history is append-only, so the records keep their times)."""
        from apps.workflows import factory_commercial
        future = timezone.now() + timedelta(days=days)
        return mock.patch.object(factory_commercial, 'timezone', mock.Mock(now=lambda: future))

    def test_evidence_older_than_the_age_limit_stops_the_costing_but_not_an_approved_sows_send_and_answer(self):
        # 8 Dec 2026: the age limit guards the costing and the proposal; after the approvals the approved inputs stand
        f = self.make(sending=False)
        revision, v1 = self.reviewed_sow(f)
        w = f['work']
        self.assertEqual((w.status, w.finding), ('waiting', self.WAIT))
        with self.later():  # every source record is now older than the line's age limit: the PM's send is still a wait, not a stop
            self.run_line(f)
        w.refresh_from_db()
        self.assertEqual((w.status, w.finding), ('waiting', self.WAIT))
        sent = self.record_send(f, v1)
        with self.later():
            self.run_line(f)
        w.refresh_from_db()
        self.assertEqual(w.status, 'verified', w.finding)
        _, response = self.answer(f, revision, sent)
        self.assertEqual(response.kind, 'signed')
        rows, current, step = self.read_stations(f)
        self.assertIsNone(current)

    def test_evidence_older_than_the_age_limit_still_stops_the_line_before_its_approvals(self):
        from apps.workflows import factory_commercial
        f = self.make(sending=False)
        self.assertFalse(factory_commercial.approved_inputs(f['work']))
        with self.later():
            self.run_line(f)
        f['work'].refresh_from_db()
        self.assertTrue(f['work'].finding.startswith('Required source evidence is stale: '), f['work'].finding)

    def test_a_send_recorded_for_the_old_version_does_not_unlock_the_new_one_after_asked_for_changes(self):
        from apps.pmo import sow_sent
        f = self.make(sending=False)
        revision, v1 = self.reviewed_sow(f)
        w = f['work']
        s1 = self.record_send(f, v1)
        self.run_line(f)
        w.refresh_from_db()
        self.assertEqual(w.status, 'verified', w.finding)
        self.answer(f, revision, s1, 'changes_requested', 'Shorten the overview and add a data-security objective.')
        w.refresh_from_db()
        self.assertEqual(w.status, 'ready')                       # the line is back at the SOW
        self.run_line(f)
        reply = {**OVERVIEW_REPLY, 'overview': 'A shorter overview.', 'objectives': titled('Web application design', 'Data security')}
        draft, _ = self.tola(f, 'overview', reply)
        current = stations.current_narrative(revision)
        stations.record_narrative(f['actor'], f['case'].pk, revision.pk, draft, self.key(), rev(f['case']), current.pk)
        self.run_line(f)
        v2 = factory_commercial.document(w)
        self.assertNotEqual(v2.pk, v1.pk)
        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'document', v2.pk, 'approve', 0, 'Checked the redrafted SOW')
        self.run_line(f)
        w.refresh_from_db()
        # the new version needs its own send: the old record does not count for it, and the work waits again
        self.assertEqual((w.status, w.finding), ('waiting', self.WAIT))
        send = self.desk(f)
        self.assertEqual((send['version_id'], send['sent'], send['can_record']), (v2.pk, None, True))
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['text']), ('signs', 'Record that the SOW was sent to the client.'))
        with self.assertRaisesMessage(ValidationError, 'recorded send of the current statement of work'):
            self.answer(f, revision, s1)
        with self.assertRaisesMessage(ValidationError, 'not the current version'):
            self.record_send(f, v1)
        s2 = self.record_send(f, v2, sent_to='Tunde Bakare (second version)')
        self.run_line(f)
        w.refresh_from_db()
        self.assertEqual(w.status, 'verified', w.finding)
        metadata, response = self.answer(f, revision, s2)
        self.assertEqual((response.sent_id, response.document_version), (s2.pk, v2))
        self.assertIsNone(self.read_stations(f)[1])
        self.assertEqual(sow_sent.SowSentRecord.objects.filter(case=f['case']).count(), 2)   # the earlier record stays in history

    def test_where_sending_is_set_up_the_factory_sends_as_before_and_a_hand_recorded_send_is_refused(self):
        from apps.pmo import sow_sent
        f = self.make()
        revision, v1 = self.reviewed_sow(f)
        w = f['work']
        self.assertEqual(w.status, 'verified', w.finding)
        self.assertTrue(sow_sent.sending_set_up(f['case']))
        receipt = PublicationReceipt.objects.get(publication__version=v1)
        send = self.desk(f)
        self.assertEqual((send['mode'], send['sent']['kind'], send['sent']['receipt_id'], send['can_record']), ('factory', 'factory', receipt.pk, False))
        with self.assertRaisesMessage(ValidationError, 'Sending is set up'):
            self.record_send(f, v1)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['text'], step['for_you']), ('signs', 'Record the client’s answer to the SOW.', True))

    def test_a_work_already_blocked_on_the_missing_sending_components_carries_on(self):
        import importlib
        from django.apps import apps as registry
        from apps.workflows.models import FactoryProgress
        f = self.make(sending=False)
        revision, v1 = self.reviewed_sow(f)
        w = f['work']
        self.assertEqual(w.status, 'waiting')
        blocked = 'D11.recipient_grant_refs: MISSING No activated component version; D11.template_storage_retention_rules: MISSING No activated component version'

        def block():
            type(w).objects.filter(pk=w.pk).update(status='blocked', finding=blocked, revision=w.revision + 1)
            FactoryProgress.objects.filter(work=w).update(status='held')
            w.refresh_from_db()
        # 1. the deploy's data migration makes it ready and queues its background request; it then waits for the PM, not blocked
        block()
        migration = importlib.import_module('apps.workflows.migrations.0119_resume_sow_work_blocked_on_sending')
        migration.resume(registry, None)
        w.refresh_from_db()
        self.assertEqual((w.status, w.finding), ('ready', ''))
        self.assertEqual(FactoryProgress.objects.get(work=w).status, 'queued')
        self.run_line(f)
        w.refresh_from_db()
        self.assertEqual((w.status, w.finding), ('waiting', self.WAIT))
        # 2. the same by the product's own command, factory.manage(actor, id, revision, 'resume')
        block()
        factory.manage(f['actor'], w.pk, w.revision, 'resume')
        self.run_line(f)
        w.refresh_from_db()
        self.assertEqual((w.status, w.finding), ('waiting', self.WAIT))
        # a work blocked for any other reason is not touched by the migration
        type(w).objects.filter(pk=w.pk).update(status='blocked', finding='Stopped: something else', revision=w.revision + 1)
        migration.resume(registry, None)
        w.refresh_from_db()
        self.assertEqual(w.status, 'blocked')

    def test_a_decline_still_closes_the_line_and_only_the_pm_records_the_clients_response(self):
        from apps.identity.models import Grant
        f = self.make()
        revision, v1 = self.delivered_sow(f)
        receipt = PublicationReceipt.objects.get(publication__version=v1)
        reason = add_evidence(f['actor'], f['case'].pk, 'client_feedback', 'Client email: budget moved.', 'test:decline-2')
        commercial.capture_response(f['actor'], f['case'].pk, revision.pk, receipt.pk, 'declined', reason.pk, 'Budget moved', rev(f['case']))
        self.assertEqual(stations.closure(f['case'], revision)['kind'], 'client_declined')
        self.assertIsNone(stations.changes_asked(revision, v1))
        w = f['work']
        w.refresh_from_db()
        self.assertEqual(w.status, 'verified')                              # a decline does not reopen the work
        # only the project's PM records the response
        Grant.objects.filter(case=f['case'], user=f['actor'], action='commercial.response').update(active=False)
        with self.assertRaises(PermissionDenied):
            self.ask_for_changes(f, revision, v1)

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
        self.assertEqual(step['text'], 'Ask Tola to propose the estimate, adjust people and days, then confirm it')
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
        step = sow_read.next_step('estimates', False, {'closure': None}, [])
        self.assertEqual((step['for_you'], step['text']), (False, 'Waiting for the project’s PM to confirm the estimates.'))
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
        self.assertEqual((step['text'], step['for_you']), ('Record the client’s decision on the bid: won or lost.', True))   # the test's PM holds the outcome role
        self.outcome(f, submission, 'lost')
        self.run_line(f)
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['text']), ('bid', 'This line is closed. The reason is below.'))
        self.assertEqual(dict(rows)['approvals'], 'done')

    # 7 Dec 2026 (STATION-f-price, STATION-f-bidoutcome, fix/stations-to-boards-2)

    def test_the_pm_chooses_the_price_level_and_the_proposal_is_priced_at_it(self):
        from apps.pmo import proposal_discount
        f = self.make()
        self.through_scope_and_estimates(f)
        revision = self.proposal(f)
        prices = {level: proposal_discount.level_price(revision, level) for level in stations.PRICE_LEVELS}
        self.assertTrue(prices['standard'] > prices['baseline'] > prices['floor'] > 0, prices)
        with self.assertRaisesMessage(ValidationError, 'Choose the price: Standard, Baseline or Floor.'):
            stations.record_split(f['actor'], f['case'].pk, revision.pk, {'billing_stages': STAGES, 'price_level': 'cheap'}, self.key(), rev(f['case']))
        stations.record_split(f['actor'], f['case'].pk, revision.pk, {'billing_stages': STAGES, 'price_level': 'baseline'}, self.key(), rev(f['case']))
        self.assertEqual(sow.price(revision), ('NGN', prices['baseline']))           # the SOW, the bid terms and the approvals use it
        figures = proposal_discount.figures(revision)
        self.assertEqual((figures['price_level'], figures['price_before'], figures['price_standard'], figures['label']),
                         ('baseline', format(prices['baseline'], 'f'), format(prices['standard'], 'f'), 'healthy'))
        self.client.force_login(f['actor'])
        f['work'].refresh_from_db()
        read = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()
        self.assertEqual((read['split']['price_level'], read['total']), ('baseline', sow.money('NGN', prices['baseline'])))
        discount = self.client.get(f'/api/v1/work/{f["work"].pk}/proposal-discount').json()
        self.assertEqual((discount['standard']['price_level'], discount['standard']['price_before']), ('baseline', format(prices['baseline'], 'f')))

    def test_a_split_saved_without_a_level_is_billed_at_standard_over_http(self):
        from apps.pmo import proposal_discount
        f = self.make()
        self.through_scope_and_estimates(f)
        revision = self.proposal(f)
        self.client.force_login(f['actor'])
        f['work'].refresh_from_db()
        url = f'/api/v1/work/{f["work"].pk}/sow'
        read = self.client.get(url).json()
        body = {'action': 'billing_split', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'operation_key': str(uuid.uuid4()), 'predecessor_id': None, 'proposal_id': revision.pk, 'billing_stages': STAGES}
        self.assertEqual(self.client.post(url, body, content_type='application/json').status_code, 201)
        self.assertEqual(self.client.get(url).json()['split']['price_level'], 'standard')
        self.assertEqual(sow.price(revision), ('NGN', proposal_discount.level_price(revision, 'standard')))
        read = self.client.get(url).json()
        floor = dict(body, expected_revision=read['expected_revision'], case_revision=read['case_revision'], operation_key=str(uuid.uuid4()),
                     predecessor_id=read['split']['id'], price_level='floor')
        self.assertEqual(self.client.post(url, floor, content_type='application/json').status_code, 201)
        self.assertEqual(sow.price(revision), ('NGN', proposal_discount.level_price(revision, 'floor')))
        self.assertEqual(proposal_discount.figures(revision)['label'], 'below_baseline')   # the existing health label, no new rule

    def through_scope_and_estimates(self, f):
        self.run_line(f)
        self.scope(f)
        row = self.estimates(f)
        draft, _ = self.tola(f, 'milestones', MILESTONES_REPLY)
        self.estimates(f, draft['milestones'], predecessor=row.pk)
        self.run_line(f)

    def award_letter(self, f, name='award-letter.pdf'):
        from io import BytesIO
        from pypdf import PdfWriter
        from apps.agents.models import CaseUpload
        out = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(out)
        data = out.getvalue()
        import hashlib
        upload = CaseUpload.objects.create(case=f['case'], actor=f['actor'], name=name, key=f'test/{uuid.uuid4()}',
                                           sha256=hashlib.sha256(data).hexdigest(), size=len(data))
        return upload, data

    def record_outcome_http(self, f, result, note, upload, data, decided_on=None, only=None):
        """only: the fields to send of the date and the file (default both), to press with one of them missing."""
        url = f'/api/v1/work/{f["work"].pk}/sow'
        read = self.client.get(url).json()
        body = {'action': 'bid_outcome', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'result': result, 'note': note}
        if only is None or 'date' in only:
            body['decided_on'] = (decided_on or timezone.localdate()).isoformat()
        if only is None or 'file' in only:
            body['upload_id'] = upload.pk
        with mock.patch('adapters.case_uploads.read', return_value=data):   # the upload store is outside the factory
            return self.client.post(url, body, content_type='application/json')

    def test_the_pm_records_won_on_the_bid_outcome_station_and_the_line_opens_the_sow(self):
        f = self.make(rfp=True)
        revision, submission = self.rfp_through_bid(f)
        self.client.force_login(f['actor'])
        f['work'].refresh_from_db()
        outcome = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()['bid_outcome']
        self.assertEqual((outcome['can_record'], outcome['recorded']), (True, None))
        # finding 59: every approver, the PM too, in the order the approvals run
        self.assertEqual([row['role'] for row in outcome['approved_by']], list(commercial.ROLES))
        upload, data = self.award_letter(f)
        future = self.record_outcome_http(f, 'won', '', upload, data, decided_on=timezone.localdate() + timedelta(days=1))
        self.assertEqual(future.status_code, 422, future.content)
        self.assertIn('cannot be in the future', future.json()['message'])
        self.assertFalse(submission.outcomes.exists())                             # nothing was kept from the refused press
        saved = self.record_outcome_http(f, 'won', '', upload, data)
        self.assertEqual(saved.status_code, 201, saved.content)
        self.assertEqual(stations.bid_state(f['case']), 'won')
        self.assertEqual(commercial.CommercialCase.objects.get(case=f['case']).current_id, revision.pk)
        rows, current, step = self.read_stations(f)
        self.assertEqual((dict(rows)['bid'], current), ('done', 'sow'))
        recorded = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()['bid_outcome']
        self.assertEqual((recorded['can_record'], recorded['recorded']['result'], recorded['recorded']['file']), (False, 'won', 'award-letter.pdf'))
        again = self.record_outcome_http(f, 'lost', 'Changed my mind', upload, data)
        self.assertEqual(again.status_code, 422, again.content)

    def test_a_bid_sent_outside_the_factory_records_won_on_the_station_and_the_sow_opens(self):
        """Live work 4: the bid is open but has no bid response work and no recorded submission; the station records the decision."""
        from apps.pmo.models import RFPDisposition, RFPOutcome, RFPSubmission
        from apps.workflows import factory_rfp
        from apps.workflows.models import FactoryWork
        f = self.make(rfp=True)
        self.client.force_login(f['actor'])
        self.assertEqual(stations.outside_bid_reason(f['case']), 'The price is not fully approved yet, so there is no decision to record.')
        revision = self.through_approvals(f)
        self.assertFalse(RFPSubmission.objects.filter(response__rfp__case=f['case']).exists())
        self.assertFalse(FactoryWork.objects.filter(case=f['case'], definition=factory_rfp.DEFINITION).exists())
        self.assertEqual(stations.bid_state(f['case']), 'open')
        rows, current, step = self.read_stations(f)
        self.assertEqual(current, 'bid')
        outcome = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()['bid_outcome']
        self.assertEqual((outcome['can_record'], outcome['sent_at'], outcome['recorded']), (True, None, None))
        upload, data = self.award_letter(f)
        saved = self.record_outcome_http(f, 'won', 'Verbal award on the 5th; letter today.', upload, data)
        self.assertEqual(saved.status_code, 201, saved.content)
        won = RFPOutcome.objects.get(rfp__case=f['case'])
        self.assertEqual((won.result, won.submission_id, won.evidence.kind), ('won', None, 'rfp_outcome'))
        disposition = RFPDisposition.objects.get(rfp__case=f['case'])
        self.assertEqual((disposition.kind, disposition.outcome_id, disposition.snapshot['submission']), ('route_a', won.pk, None))
        self.assertEqual(stations.bid_state(f['case']), 'won')
        rows, current, step = self.read_stations(f)
        self.assertEqual((dict(rows)['bid'], current), ('done', 'sow'))
        self.assertTrue(self.run_line(f).startswith('SOW: waiting for the PM to check and save the overview'))
        self.assertEqual(commercial.CommercialCase.objects.get(case=f['case']).current_id, revision.pk)
        recorded = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()['bid_outcome']
        self.assertEqual((recorded['can_record'], recorded['recorded']['result'], recorded['recorded']['file']), (False, 'won', 'award-letter.pdf'))

    def test_a_bid_sent_outside_the_factory_records_lost_with_only_its_reason_and_the_line_closes(self):
        """STATION-f-bidoutcome: Lost needs the reason, no file and no date; Won still needs both."""
        from apps.pmo.models import RFPDisposition, RFPOutcome
        f = self.make(rfp=True)
        self.client.force_login(f['actor'])
        revision = self.through_approvals(f)
        upload, data = self.award_letter(f)
        for only in ([], ['date'], ['file']):           # Won refuses without the date or without the letter, and keeps nothing
            refused = self.record_outcome_http(f, 'won', '', upload, data, only=only)
            self.assertEqual(refused.status_code, 422, refused.content)
            self.assertIn('date and the award letter are needed', refused.json()['message'])
        self.assertFalse(RFPOutcome.objects.filter(rfp__case=f['case']).exists())
        none = self.record_outcome_http(f, 'lost', '  ', upload, data, only=[])
        self.assertEqual(none.status_code, 422, none.content)
        self.assertIn('reason the bid was lost', none.json()['message'])
        before = timezone.now()
        saved = self.record_outcome_http(f, 'lost', 'The client chose a cheaper supplier', upload, data, only=[])
        self.assertEqual(saved.status_code, 201, saved.content)
        lost = RFPOutcome.objects.get(rfp__case=f['case'])
        self.assertEqual((lost.result, lost.submission_id, lost.evidence_id, lost.note), ('lost', None, None, 'The client chose a cheaper supplier'))
        self.assertLessEqual(before, lost.observed_at)
        self.assertLessEqual(lost.observed_at, timezone.now())
        self.assertEqual(RFPDisposition.objects.get(rfp__case=f['case']).kind, 'loss_archive')
        closed = stations.closure(f['case'], revision)
        self.assertEqual((closed['kind'], closed['reason']), ('bid_lost', 'The client chose a cheaper supplier'))
        recorded = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()['bid_outcome']
        self.assertEqual((recorded['recorded']['result'], recorded['recorded']['file'], recorded['can_record']), ('lost', None, False))

    def test_the_won_note_is_optional_and_the_saved_default_is_never_shown_as_the_pms_words(self):
        from apps.pmo.models import RFPOutcome
        f = self.make(rfp=True)
        self.client.force_login(f['actor'])
        self.through_approvals(f)
        upload, data = self.award_letter(f)
        self.assertEqual(self.record_outcome_http(f, 'won', '', upload, data).status_code, 201)
        self.assertEqual(RFPOutcome.objects.get(rfp__case=f['case']).note, 'Recorded as won. No note was added.')
        recorded = self.client.get(f'/api/v1/work/{f["work"].pk}/sow').json()['bid_outcome']['recorded']
        self.assertIsNone(recorded['note'])

    def test_a_bid_with_a_recorded_submission_still_needs_the_clients_file_to_record_lost(self):
        """The submission path is unchanged: only the station's direct outcome drops the file for Lost."""
        from django.db import IntegrityError, transaction
        from apps.pmo import rfp
        from apps.pmo.models import RFPOutcome
        f = self.make(rfp=True)
        revision, submission = self.rfp_through_bid(f)
        self.client.force_login(f['actor'])
        f['work'].refresh_from_db()
        upload, data = self.award_letter(f, 'client-email.pdf')
        for only in ([], ['date'], ['file']):
            refused = self.record_outcome_http(f, 'lost', 'They went elsewhere', upload, data, only=only)
            self.assertEqual(refused.status_code, 422, refused.content)
            self.assertIn('date and the client’s message are needed', refused.json()['message'])
        case = f['case']
        case.refresh_from_db()
        from apps.core.factory_api.sow import outcome_role
        role = outcome_role(f['actor'], case)
        with self.assertRaises(ValidationError):                      # the service itself still wants the evidence for a submission's outcome
            rfp.outcome(f['actor'], case.pk, submission.pk, 'lost', timezone.now(), role, None, 'They went elsewhere', case.revision)
        self.assertFalse(submission.outcomes.exists())
        columns = dict(actor=f['actor'], observed_at=timezone.now(), role='PM', authority={}, note='x')
        for kwargs in (dict(submission=submission, result='lost'), dict(rfp=submission.response.rfp, result='won')):
            with self.subTest(kwargs=sorted(kwargs)), self.assertRaises(IntegrityError), transaction.atomic():
                RFPOutcome.objects.create(**columns, **kwargs)        # no file: refused for a submission's outcome and for a direct Won

    def test_the_my_work_row_counts_the_lines_own_stations_and_shows_none_without_a_source(self):
        from types import SimpleNamespace
        from apps.core.factory_api.work import line_station, queue_summary
        from apps.workflows import line_stations
        f = self.make(rfp=True)
        self.rfp_through_bid(f)
        self.client.force_login(f['actor'])
        queue = self.client.get('/api/v1/work?queue=mine').json()
        row = next(item for item in queue['items'] if item['id'] == f['work'].pk)
        self.assertEqual({k: row['station'][k] for k in ('index', 'count', 'name')}, {'index': 6, 'count': 9, 'name': 'Bid outcome'})
        # every line with stations counts them, whatever the line: its own number, never the five generic ones
        for definition, (stations_of_line, _) in line_stations.LINES.items():
            with mock.patch.dict(line_stations.LINES, {definition: (stations_of_line, lambda work, row: {})}), \
                    mock.patch.object(line_stations, 'verified', return_value=False):
                got = line_station(SimpleNamespace(definition=definition, request={}), {})
            self.assertEqual((definition, got['index'], got['count']), (definition, 1, len(stations_of_line)))
        work = f['work']
        work.refresh_from_db()
        self.assertIsNone(line_station(SimpleNamespace(definition='process-handoff/v1'), {}))   # no station source: no "of N"
        with mock.patch.dict(line_stations.LINES, clear=True):
            self.assertIsNone(line_station(work, {}))

    def test_the_pm_records_lost_with_its_reason_and_the_line_closes_keeping_its_records(self):
        f = self.make(rfp=True)
        revision, submission = self.rfp_through_bid(f)
        self.client.force_login(f['actor'])
        f['work'].refresh_from_db()
        upload, data = self.award_letter(f, 'client-email.pdf')
        missing = self.record_outcome_http(f, 'lost', '  ', upload, data)
        self.assertEqual(missing.status_code, 422, missing.content)
        self.assertIn('reason the bid was lost', missing.json()['message'])
        saved = self.record_outcome_http(f, 'lost', 'The client chose a cheaper supplier', upload, data)
        self.assertEqual(saved.status_code, 201, saved.content)
        closed = stations.closure(f['case'], revision)
        self.assertEqual((closed['kind'], closed['reason']), ('bid_lost', 'The client chose a cheaper supplier'))
        rows, current, step = self.read_stations(f)
        self.assertEqual((current, step['text']), ('bid', 'This line is closed. The reason is below.'))
        self.assertEqual(dict(rows)['approvals'], 'done')                          # nothing deleted: the approvals still stand
        self.assertTrue(stations.current_split(revision))

    def test_the_tracking_bar_and_the_my_work_row_show_the_same_station_as_the_sow_read(self):
        from apps.core.factory_api.work import line_station
        from apps.workflows import line_stations
        f = self.make(rfp=True)
        self.rfp_through_bid(f)
        work = f['work']
        work.refresh_from_db()
        _, current, _ = self.read_stations(f)
        # the bar reads the line's own inputs: the same answer when the work's starter could not read the costing source
        with mock.patch('apps.pmo.commercial_intake.read', side_effect=PermissionDenied):
            rows, walked = line_stations.progress(work, {})
        self.assertEqual((walked, len(rows)), (current, 9))
        self.assertEqual(line_station(work, {}), {'index': 6, 'count': 9, 'name': 'Bid outcome'})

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

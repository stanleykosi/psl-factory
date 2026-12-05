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
from apps.pmo.models import RFPCase, SowDocument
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
        with mock.patch.object(test_factory_commercial, 'DEFINITION', sow.DEFINITION):
            f = test_factory_commercial.setup(costing={'values': rate_card_values(), 'extra': (('ceo', 'CEO'),)})
        a, c = f['actor'], f['case']
        a.first_name, a.last_name, a.email = 'Ada', 'Obi', 'ada.obi@example.test'
        a.save()
        add_evidence(a, c.pk, 'p14_rate_card', json.dumps(checked(CARD)), 'test:rate-card')   # the card's plain role names
        if rfp:
            RFPCase.objects.create(case=c, tenant=c.tenant, reference='RFP-SOW-1')
        return f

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
        self.assertIn('Add the organisation’s office address in Setup', finding)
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

        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'document', version.pk, 'approve', 0, 'Checked the PSL layout')
        self.run_line(f)
        self.assertEqual(w.status, 'verified', w.finding)
        # The client declines the delivered SOW: the recorded response (reason and proof) closes the line; nothing is erased.
        receipt = PublicationReceipt.objects.get(publication__version=version)
        reason = add_evidence(f['actor'], f['case'].pk, 'client_feedback', 'Client email: budget moved to next year.', 'test:decline')
        commercial.capture_response(f['actor'], f['case'].pk, revision.pk, receipt.pk, 'declined', reason.pk,
                                    'Budget moved to next year', rev(f['case']))
        closed = stations.closure(f['case'], revision)
        self.assertEqual((closed['kind'], closed['reason']), ('client_declined', 'Budget moved to next year'))
        self.assertTrue(SowDocument.objects.filter(version=version).exists())

    def test_answering_a_client_rfp_waits_for_the_bid_outcome_before_any_sow(self):
        f = self.make(rfp=True)
        self.assertEqual(stations.path(f['case']), ('rfp', 'Answering a client RFP'))
        self.run_line(f)
        self.scope(f)
        self.run_line(f)
        row = self.estimates(f)
        self.run_line(f)
        self.estimates(f, MILESTONES_REPLY['milestones'][:3], predecessor=row.pk)
        # Scope, estimates and costing run; the existing RFP rule keeps the proposal until the bid is won.
        self.assertTrue(self.run_line(f).startswith('Bid outcome: the bid is priced and sent through the RFP response line'))
        self.assertIsNotNone(factory_commercial.calculation(f['work']))
        self.assertIsNone(self.proposal(f))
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
        self.assertTrue(any('office address in Setup' in m for m in found), found)
        with self.assertRaises(ValidationError):
            sow.build(f['case'], revision)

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

"""5 Dec 2026: the client SOW in PSL's own Scope of Work layout, on real services and PostgreSQL.

From the costing work's approved proposal and the PM's SOW details (billing stages, milestones, out of scope, the
narrative) to the controlled client SOW with every PSL section, its pinned layout and its PDF. Missing values stop the SOW
with messages that say what to add; billing stages must add up to 100% and are fixed once approvals start; the client
never sees cost, contingency or margin. The price is PSL's worked costing example (test data only).
"""
import json
import os
import uuid
from importlib.util import find_spec
from unittest import mock, skipUnless

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase

from apps.core.services import add_evidence
from apps.documents.contracts import validate_template
from apps.pmo import sow_document as sow
from apps.pmo.models import SowDocument, SowInputs
from apps.policy import organisation_rules
from apps.workflows import factory, factory_commercial
from tests import test_factory_commercial
from tests.helpers import rev
from tests.test_proposal_discount import rate_card_values
from tests.test_rate_card import CARD

STAGES = [{'name': 'Upfront', 'percent': '30', 'trigger': 'Before commencement'},
          {'name': 'Before UAT', 'percent': '40', 'trigger': 'Before User Acceptance Testing (UAT)'},
          {'name': 'Go-live', 'percent': '30', 'trigger': 'Upon go-live'}]


def titled(*names):
    return [{'title': name, 'description': f'{name}: what the client receives.'} for name in names]


def inputs(**changes):
    value = {
        'brief': 'A complete brief covering objectives, deliverables, timeline and pricing for the training web app.',
        'overview': 'The academy is a digital-first education platform.\n\nIt guides users from learning to investment readiness.',
        'objectives': titled('Web application design', 'Web application development', 'Admin portal development'),
        'design_deliverables': titled('User experience and information architecture', 'Design system and prototyping'),
        'development_deliverables': titled('Frontend web development', 'Backend development'),
        'modules': titled('User management and learning', 'Market simulation'),
        'milestones': [{'name': 'UI design', 'start_week': 1, 'end_week': 3},
                       {'name': 'Backend development', 'start_week': 3, 'end_week': 9},
                       {'name': 'Testing and go-live', 'start_week': 10, 'end_week': 12}],
        'billing_stages': STAGES,
        'out_of_scope': ['Real-money trading', 'Native iOS and Android apps'],
        'source_ids': [], 'drafted_by_agent': False,
    }
    value.update(changes)
    return value


# A fuller example in the style of PSL's sample SOW (test data only), used for the rendered sample PDF.
SAMPLE = inputs(
    brief='A complete brief covering objectives, deliverables, timeline and pricing for a capital market training web app and admin portal.',
    overview=('The Training Academy is a digital-first education and engagement platform that helps young people become '
              'active participants in the capital market.\n\nThe client intends to design, build and deploy a web platform '
              'that combines structured financial education, a risk-free market simulator, gamified rewards and community '
              'engagement in a single experience, from awareness to investment readiness.\n\nA dedicated admin dashboard '
              'gives the client full control of content, users, moderation, analytics and governance.'),
    objectives=[{'title': 'Web application design', 'description': 'Design an intuitive and engaging web experience that guides users from learning to investment readiness.'},
                {'title': 'Web application development', 'description': 'Develop a secure and scalable web application with learning, simulation, rewards and community capabilities.'},
                {'title': 'Admin portal development', 'description': 'Build a comprehensive admin dashboard for content management, user oversight, analytics and governance.'}],
    design_deliverables=[{'title': 'User experience & information architecture', 'description': 'Clear user journeys, navigation and content organisation from onboarding to investment readiness.'},
                         {'title': 'User interface & responsive design', 'description': 'A consistent, accessible, mobile-first experience across the web app and admin dashboard.'},
                         {'title': 'Design system & prototyping', 'description': 'A standard component framework and high-fidelity prototypes for validation and consistent build.'}],
    development_deliverables=[{'title': 'Frontend web development', 'description': 'Approved designs translated into clean, high-performance code.'},
                              {'title': 'Backend development', 'description': 'Core services, business logic, APIs, authentication and data management.'},
                              {'title': 'Administration portal', 'description': 'User management, content management, moderation, analytics and reporting.'},
                              {'title': 'Integrations, testing & deployment', 'description': 'Third-party integrations, system testing, production deployment and go-live support.'}],
    modules=[{'title': 'User management and learning', 'description': 'Onboarding, authentication, KYC verification, courses, assessments and progress tracking.'},
             {'title': 'Market simulation', 'description': 'Virtual trading, portfolio management, transaction history and market data.'},
             {'title': 'Gamification and community', 'description': 'XP, rewards, badges, leaderboards, discussion boards and investment clubs.'},
             {'title': 'Administration and integrations', 'description': 'Content and user administration, analytics, reporting and third-party services.'},
             {'title': 'Competitions and broker transition', 'description': 'Challenges, rankings, broker discovery, referrals and investor conversion.'}],
    milestones=[{'name': 'UI design: web app and admin dashboard', 'start_week': 1, 'end_week': 3},
                {'name': 'UX: animations, transitions and micro-interactions', 'start_week': 2, 'end_week': 4},
                {'name': 'UI/UX review and sign-off', 'start_week': 4, 'end_week': 4},
                {'name': 'Design rendering', 'start_week': 4, 'end_week': 5},
                {'name': 'Backend web app development', 'start_week': 5, 'end_week': 9},
                {'name': 'Backend admin dashboard development', 'start_week': 6, 'end_week': 9},
                {'name': 'API integrations', 'start_week': 8, 'end_week': 10},
                {'name': 'Vulnerability assessment and penetration testing (VAPT)', 'start_week': 10, 'end_week': 11},
                {'name': 'Testing and go-live', 'start_week': 11, 'end_week': 12}],
    out_of_scope=['Real-money trading', 'Advanced charting and analytics tools', 'Derivatives, bonds and complex instruments',
                  'Full brokerage operations in-platform', 'Third-party social login (Google, Apple)',
                  'Native iOS and Android apps (web-first)', 'Multi-language support'])


class PslSowTests(TestCase):
    def make(self):
        self.assertEqual(connection.vendor, 'postgresql')
        with mock.patch.object(test_factory_commercial, 'DEFINITION', sow.DEFINITION):
            f = test_factory_commercial.setup(costing={'values': rate_card_values(), 'extra': (('ceo', 'CEO'),)})
        a, c = f['actor'], f['case']
        a.first_name, a.last_name, a.email = 'Ada', 'Obi', 'ada.obi@example.test'
        a.save()
        c.refresh_from_db()
        add_evidence(a, c.pk, 'p14_rate_card', json.dumps(CARD), 'test:rate-card')   # the card's plain role names
        factory.run_until_wait(f['work'].pk)
        f['work'].refresh_from_db()
        f['revision'] = factory_commercial.proposal(f['work'])
        self.assertIsNotNone(f['revision'], f['work'].finding)
        return f

    def record(self, f, value=None, predecessor=None):
        return sow.record(f['actor'], f['case'].pk, f['revision'].pk, value or inputs(), uuid.uuid4(), rev(f['case']), predecessor)

    def approve_all(self, f):
        w = f['work']
        for role in ('PM', 'PMO Lead', 'CEO'):
            w.refresh_from_db()
            factory_commercial.decide(f['actor'], w.pk, w.revision, 'commercial', role, 'approve', 0, 'Checked the SOW and price')

    def address(self, f):
        organisation_rules.register(f['actor'], f['case'], f['actor'])
        f['case'].refresh_from_db()
        return sow.set_office_address(f['actor'], f['case'].pk, 'Plot 10B Admiralty Way, Lekki Phase 1, Lagos')

    def test_the_approved_proposal_becomes_a_client_sow_in_psl_layout_with_every_section_and_no_internal_costing(self):
        f = self.make()
        self.assertEqual(sow.blockers(f['case'], f['revision'], None),
                         ['Enter the SOW details: overview, objectives, deliverables, modules, milestones, billing stages and what is out of scope.'])
        row = self.record(f)
        self.assertEqual(row.evidence.kind, sow.EVIDENCE_KIND)
        self.approve_all(f)
        w = f['work']
        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        self.assertIsNone(factory_commercial.document(w))
        self.assertIn('Add the organisation’s office address in Setup', w.finding)

        self.address(f)
        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        version = factory_commercial.document(w)
        self.assertIsNotNone(version, w.finding)
        pinned = SowDocument.objects.get(version=version)
        d = pinned.payload
        self.assertEqual(pinned.inputs, row)
        for key in ('cover', 'contents', 'overview', 'objectives', 'design_deliverables', 'development_deliverables', 'modules',
                    'timeline', 'pricing', 'governance', 'summary', 'acknowledgement', 'prepared_by'):
            self.assertTrue(d[key], key)
        self.assertEqual(d['cover']['title'], 'Scope of Work')
        self.assertEqual([r['title'] for r in d['contents']],
                         ['Overview', 'Project Objective', 'Scope Deliverables', 'Core Functional Modules', 'Timeline', 'Pricing', 'Summary'])
        self.assertEqual(d['timeline']['weeks'], 12)
        self.assertEqual(d['summary']['duration'], '12 weeks')
        self.assertEqual((d['pricing']['total'], d['pricing']['total_text']), ('20790000.00', '₦20,790,000'))
        self.assertIn('Net of taxes and expenses, in Naira', d['pricing']['note'])
        self.assertEqual([s['percent'] for s in d['pricing']['billing_stages']], ['30', '40', '30'])
        self.assertTrue(d['pricing']['included'])
        self.assertTrue(all(r['status'] == 'Included' for r in d['pricing']['included']))
        self.assertIn('one week for each delayed client deliverable', d['summary']['delay_clause'])
        self.assertIn('Real-money trading', d['summary']['out_of_scope'])
        self.assertEqual(d['prepared_by'], {'name': 'Ada Obi', 'organisation': 'The Product Studio', 'email': 'ada.obi@example.test',
                                            'office': 'Plot 10B Admiralty Way, Lekki Phase 1, Lagos'})
        self.assertEqual(d['acknowledgement']['fields'], ['Name', 'Designation', 'Date', 'Signature'])
        # The client sees the price only: no cost, baseline, floor or margin anywhere in the SOW.
        client = json.dumps(d) + json.dumps(version.payload)
        for internal in ('17325000', '19923750', '19057500', 'margin', 'project_cost', 'contingency', 'floor'):
            self.assertNotIn(internal, client)
        headings = [s['heading'] for s in version.payload['sections']]
        self.assertEqual(headings, sow.SECTIONS)
        self.assertIn('30% Upfront: Before commencement', version.fields['commercial_terms']['text'])
        self.assertEqual(pinned.sha256, sow.digest(d))
        with self.assertRaises(ValueError):
            pinned.save()

        # The controlled review and delivery complete as for any client SOW.
        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'document', version.pk, 'approve', 0, 'Checked the PSL layout')
        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        self.assertEqual(w.status, 'verified', w.finding)
        with self.assertRaisesMessage(ValidationError, 'already drafted'):
            self.record(f, inputs(brief='Another brief'), predecessor=row.pk)

    def test_billing_stages_must_add_up_to_100_and_are_fixed_once_approvals_start(self):
        f = self.make()
        with self.assertRaisesMessage(ValidationError, 'add up to 90%; they must add up to exactly 100%'):
            self.record(f, inputs(billing_stages=[STAGES[0], STAGES[2], {'name': 'Middle', 'percent': '30', 'trigger': 'Mid-way'}]))
        with self.assertRaisesMessage(ValidationError, 'Enter each billing percentage'):
            self.record(f, inputs(billing_stages=[{'name': 'All', 'percent': '100.005', 'trigger': 'Upfront'}]))
        with self.assertRaisesMessage(ValidationError, 'Add out-of-scope items.'):
            self.record(f, inputs(out_of_scope=[]))
        with self.assertRaisesMessage(ValidationError, 'Add billing stages.'):
            self.record(f, inputs(billing_stages=[]))
        with self.assertRaisesMessage(ValidationError, 'the end not before the start'):
            self.record(f, inputs(milestones=[{'name': 'Build', 'start_week': 5, 'end_week': 2}]))
        self.assertFalse(SowInputs.objects.exists())

        row = self.record(f)
        w = f['work']
        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'commercial', 'PM', 'approve', 0, 'Checked')
        f['case'].refresh_from_db()
        changed = [dict(STAGES[0], percent='50'), dict(STAGES[1], percent='20'), STAGES[2]]
        with self.assertRaisesMessage(ValidationError, 'billing stages are part of the commercial approval'):
            self.record(f, inputs(billing_stages=changed), predecessor=row.pk)
        # The narrative can still be corrected; the approved stages stay as they were.
        later = self.record(f, inputs(overview='A corrected overview.'), predecessor=row.pk)
        self.assertEqual(later.payload['billing_stages'], row.payload['billing_stages'])

    def test_missing_preparer_email_and_address_block_with_clear_messages(self):
        f = self.make()
        f['actor'].email = ''
        f['actor'].save()
        self.record(f)
        found = sow.blockers(f['case'], f['revision'], sow.current(f['revision']))
        self.assertTrue(any('email address to the account of the PM' in m for m in found), found)
        self.assertTrue(any('office address in Setup' in m for m in found), found)
        with self.assertRaises(ValidationError):
            sow.build(f['case'], f['revision'], sow.current(f['revision']))

    def test_the_layout_is_for_sows_only_and_the_template_loads_once(self):
        with self.assertRaisesMessage(ValidationError, 'statements of work only'):
            validate_template(dict(sow.DEFINITION, document_type='status_report'))
        validate_template(sow.DEFINITION)
        f = self.make()
        from apps.documents.models import Template
        self.assertIsNone(sow.load_template(f['actor'], f['case']))   # the setup already registered PSL's layout
        self.assertEqual(Template.objects.filter(case=f['case'], definition__layout=sow.LAYOUT).count(), 1)

    def test_carried_forward_records_and_the_agent_draft_cite_only_given_records(self):
        f = self.make()
        records = sow.carried_forward(f['actor'], f['case'], f['revision'])
        keys = {r['key'] for r in records}
        self.assertTrue({'requirements', 'sow', 'plan', 'engineering_estimate', 'security_estimate'} <= keys, keys)
        given = [r['evidence_id'] for r in records if r['evidence_id']]
        reply = {'brief': 'A brief.', 'overview': 'An overview.', 'objectives': titled('Design'), 'design_deliverables': titled('UX'),
                 'development_deliverables': [], 'modules': titled('Learning'),
                 'milestones': [{'name': 'Design', 'start_week': 1, 'end_week': 2}, {'name': 'Bad', 'start_week': 3, 'end_week': 1}],
                 'out_of_scope': ['Native apps'], 'source_ids': [given[0], 999999], 'price': '1,000,000'}
        from apps.agents import sow_writer
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), \
                mock.patch.object(sow_writer.openrouter, 'completion', return_value=(reply, 'gen-1', 'test/model')) as call:
            draft, used = sow_writer.propose(f['actor'], f['case'], f['revision'])
        self.assertEqual(draft['source_ids'], [given[0]])
        self.assertEqual(draft['milestones'], [{'name': 'Design', 'start_week': 1, 'end_week': 2}])
        self.assertNotIn('price', draft)
        self.assertTrue(draft['drafted_by_agent'])
        sent = json.loads(call.call_args.args[2])
        self.assertNotIn('20790000', json.dumps(sent))
        # The PM saves the checked draft with billing stages of their own.
        row = self.record(f, dict(draft, billing_stages=STAGES))
        self.assertTrue(row.payload['drafted_by_agent'])

    def test_http_panel_save_and_pdf(self):
        f = self.make()
        w = f['work']
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{w.pk}/sow'
        read = self.client.get(url).json()
        self.assertEqual((read['can_record'], read['inputs'], read['total']), (True, None, '₦20,790,000'))
        self.assertTrue(read['psl_layout'])
        body = {'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'proposal_id': read['proposal_id'], 'operation_key': str(uuid.uuid4()), 'predecessor_id': None, **inputs()}
        response = self.client.post(url, body, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        read = self.client.get(url).json()
        self.assertEqual(read['inputs']['billing_stages'], STAGES)
        self.assertIn('Add the organisation’s office address in Setup; the SOW prints it under “Prepared by”.', read['blockers'])
        self.assertIsNone(read['pdf_url'])
        self.address(f)
        read = self.client.get(url).json()
        self.assertEqual(read['blockers'], [])
        self.assertEqual(read['pdf_url'], f'/api/v1/work/{w.pk}/sow/pdf')
        if find_spec('reportlab'):
            pdf = self.client.get(read['pdf_url'])
            self.assertEqual(pdf.status_code, 200)
            self.assertTrue(pdf.content.startswith(b'%PDF-'))
        stale = self.client.post(url, body, content_type='application/json')
        self.assertNotEqual(stale.status_code, 201)

    @skipUnless(find_spec('reportlab'), 'reportlab is a deployment dependency (requirements.deploy.txt)')
    def test_the_pdf_has_a_landscape_page_for_each_psl_section(self):
        from io import BytesIO

        from pypdf import PdfReader

        from adapters import sow_pdf
        f = self.make()
        from apps.core.models import Case
        Case.objects.filter(pk=f['case'].pk).update(title='Lagoon Academy · Capital Market Training Platform')
        f['case'].refresh_from_db()
        self.record(f, SAMPLE)
        self.address(f)
        document = sow.build(f['case'], f['revision'], sow.current(f['revision']))
        pdf = PdfReader(BytesIO(sow_pdf.render(document)))
        self.assertEqual(len(pdf.pages), 13)
        box = pdf.pages[0].mediabox
        self.assertGreater(box.width, box.height)
        text = ''.join(page.extract_text() for page in pdf.pages)
        for words in ('Scope of', 'Table of Contents', 'Project Overview', 'Design Deliverables', 'Core Functional Modules',
                      'Timeline', 'Pricing', 'Communication & Governance', 'Engagement Summary', 'Signed & Sealed', 'Thank You.'):
            self.assertIn(words, text)
        if os.getenv('PSL_SOW_SAMPLE'):
            with open(os.environ['PSL_SOW_SAMPLE'], 'wb') as out:
                out.write(sow_pdf.render(document))

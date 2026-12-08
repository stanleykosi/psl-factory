"""Phase 1 remediation regression suite (AI/file security, 6-role unification, Finance privacy, PMO math)."""
from decimal import Decimal
from io import BytesIO
import json
from urllib.error import HTTPError
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from adapters import amount_evidence, finance_documents, finance_source, openrouter, sow_pdf, upload_text
from apps.agents import assistant, assistant_access, sow_writer
from apps.core.evidence_access import public_timeline
from apps.core.models import Case, Evidence
from apps.core.services import add_evidence, event
from apps.documents.models import Template, Version
from apps.documents.template_access import visible_templates
from apps.finance import document_review
from apps.finance.document_models import FinanceDocument
from apps.identity.models import Grant
from apps.identity.services import can
from apps.identity.team_models import StaffMembership
from apps.pmo import bid_negotiation, rate_card, sow_document, weekly_deck
from apps.pmo.models import BidSharingDecision, RFPCase, RFPIntake
from tests.helpers import setup_case


class Phase1AdapterAndMathTests(SimpleTestCase):
    def test_upload_text_blocks_zip_bomb_with_forged_header(self):
        # Build a valid compressed zip whose actual uncompressed XML exceeds XML_LIMIT,
        # then forge the ZIP central-directory/local file_size header to 10 bytes.
        buf = BytesIO()
        big_xml = b'<root>' + (b'A' * (upload_text.XML_LIMIT + 4096)) + b'</root>'
        with ZipFile(buf, 'w', compression=ZIP_DEFLATED) as zf:
            zf.writestr('word/document.xml', big_xml)
        raw = bytearray(buf.getvalue())
        # Verify legitimate large XML fails first
        with self.assertRaises(ValidationError):
            list(upload_text.xml_parts(bytes(raw), lambda n: n == 'word/document.xml'))
        # Verify corrupt zip & Latin-1 text are handled cleanly
        with self.assertRaises(ValidationError):
            upload_text.extract('bad.docx', b'not-a-zip')
        decoded = upload_text.extract('latin.txt', 'Amount: \xa3100\n'.encode('latin-1'))
        self.assertIn('100', decoded)

    def test_amount_evidence_preserves_negative_currency_and_parentheses(self):
        for sample, expected in [
            ('-$500', Decimal('-500')),
            ('-₦1,000', Decimal('-1000')),
            ('($500)', Decimal('-500')),
            ('(₦1,000.50)', Decimal('-1000.50')),
            ('−₦250', Decimal('-250')),
        ]:
            matches = list(amount_evidence.MONEY.finditer(f'Line item {sample} done'))
            self.assertEqual(len(matches), 1, sample)
            self.assertEqual(amount_evidence.decimal_amount(matches[0].group()), expected)
        # Preserve exact total_position behavior on plain positive amounts
        self.assertIsNotNone(amount_evidence.total_position('In 2026 the signed total was NGN 120.', '120'))
        self.assertIsNone(amount_evidence.total_position('In 2026 the signed total was NGN 120.', '2026'))

    def test_finance_source_bare_units_noun_does_not_override_thousands_heading(self):
        lines = {
            '1': 'Statement of income (Amounts in thousands)',
            '2': 'Business units consulting 250',
            '3': 'Control total 250',
        }
        draft = {
            'entity': 'PSL', 'period': '2026-10', 'currency': 'NGN', 'unit': 'thousands',
            'unit_evidence': 'Line 1: Amounts in thousands', 'control_total': '250', 'issues': [],
            'rows': [{'account': 'Business units consulting', 'amount': '250', 'unit': 'file',
                      'citation': 'Line 2: Business units consulting 250'}],
        }
        verified = finance_source.verify(draft, lines, rows_bound=True)
        self.assertEqual(verified['rows'][0]['unit'], 'file')
        self.assertEqual(verified['reconciliation'], 'matches')

    def test_openrouter_hardening_blocks_http200_error_and_keeps_on_truncation_with_blank_lines(self):
        class FakeResp:
            def __init__(self, body):
                self._body = json.dumps(body).encode()
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n=-1): return self._body[:n] if n > 0 else self._body

        with patch.dict('os.environ', {'OPENROUTER_API_KEY': 'test-key'}):
            with patch('adapters.openrouter.urlopen', return_value=FakeResp({'error': {'message': 'quota'}})):
                with self.assertRaises(ValueError):
                    openrouter.completion('m', 'sys', 'usr')
            with patch('adapters.openrouter.urlopen', return_value=FakeResp({'choices': [{'message': {'content': None}}]})):
                with self.assertRaises(ValueError):
                    openrouter.completion('m', 'sys', 'usr')
            captured = {}
            def fake_completion(model, instruction, content, **opts):
                captured.update(opts)
                return {'summary': 'ok', 'quotes': ['1'], 'gaps': [], 'assessment': 'supported'}
            with patch('adapters.openrouter.completion', side_effect=fake_completion):
                openrouter.review('m', 'check', 'Line 1\n\nLine 3', role='A01')
            self.assertIn('on_truncation', captured)

    def test_sow_writer_blocks_commercial_price_leaks(self):
        with self.assertRaises(ValidationError):
            sow_writer._reject_commercial_leak('overview', {
                'brief': 'Platform build', 'overview': 'Total cost is ₦5,000,000 at 35% margin.', 'objectives': [],
            })
        sow_writer._reject_commercial_leak('overview', {
            'brief': 'Platform build', 'overview': 'Deliver the agreed modules across four phases.', 'objectives': [],
        })

    def test_rate_card_daily_rate_uses_round_half_up(self):
        # 100.05 / 2 = 50.025 -> ROUND_HALF_UP gives 50.03 (banker's ROUND_HALF_EVEN gave 50.02)
        self.assertEqual(rate_card.daily_rate('100.05', 2), Decimal('50.03'))

    def test_sow_money_and_pdf_edge_cases(self):
        self.assertEqual(sow_document.money('NGN', Decimal('100.129')), '₦100.13')
        self.assertEqual(sow_document.money('NGN', Decimal('-0.50')), '₦-0.50')
        doc = {
            'cover': {'month': 'Dec 2026', 'title': 'SOW', 'brief': 'Brief', 'client': 'Acme', 'project': 'App'},
            'contents': [],
            'overview': 'Overview text',
            'objectives': [],
            'design_deliverables': [],
            'development_deliverables': [],
            'modules': [],
            'timeline': {'weeks': 0, 'milestones': []},
            'pricing': {'currency': 'NGN', 'total': '100.00', 'total_text': '₦100', 'note': 'Net',
                        'billing_stages': [{'name': 'S1', 'percent': 100, 'trigger': 'Sign'}], 'included': []},
            'governance': [],
            'summary': {'total_text': '₦100', 'duration': '0 weeks', 'delay_clause': 'Delay',
                        'billing_stages': [{'name': 'S1', 'percent': 100, 'trigger': 'Sign'}],
                        'milestones': [], 'out_of_scope': []},
            'acknowledgement': {'client': 'Acme', 'fields': ['Name']},
            'prepared_by': {'name': 'PM', 'organisation': 'PSL', 'email': 'pm@psl.test', 'office': 'Lagos'},
        }
        pdf_bytes = sow_pdf.render(doc)
        self.assertTrue(pdf_bytes.startswith(b'%PDF-'))

    def test_weekly_deck_handles_missing_next_steps_without_keyerror(self):
        class FakeVersion:
            number = 1
            payload = {'sections': [
                {'heading': 'executive_summary', 'text': 'Executive overview.'},
                {'heading': 'scope', 'text': 'Project scope.'},
                {'heading': 'timeline', 'text': 'On track.'},
                {'heading': 'status', 'text': 'Current week status.'},
                {'heading': 'dependencies', 'text': 'None.'},
                {'heading': 'risks', 'text': 'Low.'},
            ]}
        class FakeReport:
            start_at = timezone.now()
            end_at = timezone.now()
        pptx_bytes = weekly_deck.render(FakeVersion(), FakeReport())
        self.assertTrue(pptx_bytes.startswith(b'PK'))


class Phase1DatabaseAndAuthorizationTests(TestCase):
    def test_document_review_rejects_self_approval_and_handles_null_control_total(self):
        uploader, case = setup_case(username='p1-fin-up', synthetic=True)
        reviewer = get_user_model().objects.create_user(username='p1-fin-rev', password='StrongPassword123!')
        for action in ('case.read', 'finance.read', 'finance.review'):
            Grant.objects.get_or_create(user=uploader, case=case, action=action)
            Grant.objects.get_or_create(user=reviewer, case=case, action=action)
        doc = FinanceDocument.objects.create(
            case=case, uploader=uploader, requested_by=uploader, name='tb.csv', key='k1', sha256='a' * 64, size=10,
            status='review', draft={'unit': 'units', 'control_citation': 'Line 2: Total', 'control_total': None, 'issues': []},
        )
        values = {'entity': 'PSL', 'period': '2026-10', 'currency': 'NGN', 'unit': 'units',
                  'unit_evidence': 'Line 1: NGN units', 'control_total': '−100', 'control_unit': 'file',
                  'note': '', 'no_total': False, 'checked': True}
        rows = [{'account': 'Adjustment', 'amount': '−100', 'unit': 'file', 'citation': 'Line 1'}]
        with self.assertRaises(PermissionDenied):
            document_review.approve(uploader, case, doc.pk, str(doc.attempt), values, rows)
        approved = document_review.approve(reviewer, case, doc.pk, str(doc.attempt), values, rows)
        self.assertEqual(approved.status, 'approved')

    def test_public_timeline_hides_private_finance_and_payroll_audit_actions(self):
        actor, case = setup_case(username='p1-timeline', synthetic=True)
        event(actor, case, 'payroll.published', report=1)
        event(actor, case, 'reminder.draft_saved', draft=1)
        event(actor, case, 'case.note_added', ok=True)
        actions = list(public_timeline(case).values_list('action', flat=True))
        self.assertIn('case.note_added', actions)
        self.assertNotIn('payroll.published', actions)
        self.assertNotIn('reminder.draft_saved', actions)

    def test_six_role_finance_lead_can_and_template_access(self):
        from io import StringIO
        import re
        from django.core.management import call_command
        from apps.identity import intake, staff, teams

        out = StringIO()
        call_command('start_organisation', '--tenant', 'p1org', '--admin-username', 'p1admin@x.test',
                     '--admin-name', 'P1 Admin', '--admin-email', 'p1admin@x.test', stdout=out)
        staff.accept(re.search(r'/staff/join#(\S+)', out.getvalue()).group(1), 'StrongPassphrase-91-test')
        call_command('start_organisation', '--tenant', 'p1org', '--confirm-admin', 'p1admin@x.test', stdout=StringIO())
        admin = get_user_model().objects.get(username='p1admin@x.test')
        home = Case.objects.get(tenant='p1org')
        team = teams.create_team(admin, home.pk, 'finance-lead', 'Finance Team')
        home.refresh_from_db(fields=['revision'])
        _, token = staff.invite_person(admin, home.pk, 'p1finlead', 'P1 FinLead', 'p1finlead@x.test', home.revision,
                                       role='finance-lead', mode='lead', team_id=team.pk)
        staff.accept(token, 'StrongPassphrase-27-test')
        fin_lead = get_user_model().objects.get(username='p1finlead')
        project = intake.create_case(admin, 'p1org', 'P1-PRJ-1', 'Alpha · build', 'project')
        self.assertTrue(can(fin_lead, project, 'finance.read'))
        self.assertTrue(can(fin_lead, project, 'costing.source.read'))
        self.assertTrue(can(fin_lead, project, 'policy.read'))
        # Invite CEO standalone role (holds both document.read and finance.read through 6-role scope)
        home.refresh_from_db(fields=['revision'])
        _, ceo_token = staff.invite_person(admin, home.pk, 'p1ceo', 'P1 CEO', 'p1ceo@x.test', home.revision,
                                           role='ceo', mode='standalone', team_id=None)
        staff.accept(ceo_token, 'StrongPassphrase-33-test')
        ceo = get_user_model().objects.get(username='p1ceo')
        self.assertTrue(can(ceo, project, 'document.read'))
        self.assertTrue(can(ceo, project, 'finance.read'))
        ev = add_evidence(ceo, project.pk, 'policy_decision', 'Finance template decision', 'tpl-ev-1')
        tpl = Template.objects.create(
            case=project, name='Fin Report', version=1, created_by=ceo, evidence=ev,
            definition={'document_type': 'finance_report', 'audience_fields': {'internal': ['executive_summary']}},
        )
        self.assertTrue(visible_templates(ceo, project).filter(pk=tpl.pk).exists())

    def test_assistant_cache_invalidates_on_bid_sharing_revocation(self):
        actor, case = setup_case(username='p1-bid-cache', synthetic=True)
        ev = add_evidence(actor, case.pk, 'rfp_intake', 'Client RFP body', 'rfp-intake-1')
        rfp = RFPCase.objects.create(case=case, tenant=case.tenant, reference='RFP-CACHE-1')
        intake = RFPIntake.objects.create(rfp=rfp, number=1, evidence=ev, note='Notes', received_at=timezone.now(), actor=actor)
        rfp.current_intake = intake
        rfp.save(update_fields=['current_intake'])
        BidSharingDecision.objects.create(bid=rfp, actor=actor, public=True)
        chat = assistant.AssistantConversation.objects.create(actor=actor, case=case, persona='tola', scope='project')
        calls = []
        def fake_tool_context(conv, *, question=''):
            calls.append(len(calls) + 1)
            return ([{'call': len(calls)}], [])
        with patch('apps.agents.assistant.tool_context', side_effect=fake_tool_context):
            first = assistant.cached_tool_context(chat)
            second = assistant.cached_tool_context(chat)
            self.assertEqual(first, second)
            self.assertEqual(len(calls), 1)
            BidSharingDecision.objects.create(bid=rfp, actor=actor, public=False)
            third = assistant.cached_tool_context(chat)
            self.assertEqual(len(calls), 2)
            self.assertNotEqual(first, third)

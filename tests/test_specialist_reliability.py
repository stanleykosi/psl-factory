import json
import os
from io import BytesIO
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch
from urllib.error import HTTPError

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from adapters import finance_source, openrouter
from apps.agents import specialist_coordination, specialist_memory, upload_jobs, weekly_comparison
from apps.agents.specialists import routes


class SpecialistEvidenceTests(SimpleTestCase):
    def test_route_exclusion_and_receipt_belong_to_the_exact_model_call(self):
        requests = []
        def respond(request, timeout, *, deadline=None):
            requests.append(json.loads(request.data))
            return BytesIO(json.dumps({'id':str(len(requests)), 'provider':'sample-route',
                'usage':{'completion_tokens':17}, 'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}).encode())
        with patch.dict(os.environ, OPENROUTER_API_KEY='test'), patch.object(openrouter,'open_completion',respond):
            with openrouter.record_usage() as receipt:
                openrouter.completion('deepseek/deepseek-v4.1-flash-1017','Check a record','Sample')
                receipt['finding_source'] = 'earlier_call'
                openrouter.completion('different-model','Check a record','Sample')
        self.assertEqual(requests[0]['provider'], {'data_collection':'deny','ignore':['wafer']})
        self.assertEqual(requests[1]['provider'], {'data_collection':'deny'})
        for body in requests:
            self.assertEqual(body['max_tokens'], 16384)
            self.assertFalse({'max_completion_tokens', 'max_output_tokens'} & body.keys())
        self.assertEqual((receipt['generation'],receipt['provider'],receipt['completion_tokens']),('2','sample-route',17))
        self.assertNotIn('finding_source',receipt)

    def test_truncation_accepts_a_complete_checked_reply_or_an_independently_proven_conflict(self):
        records = ('Original submission. East Unit. March. Export BILL-21 has hash aaa and net GBP 900.\n'
                   'Resubmission East Unit March BILL-21 with hash bbb. The net is GBP 905.\n'
                   'Draft claim: This submission is an exact duplicate.')
        reply = {'summary':'Changed filing.', 'assessment':'conflicting','quotes':['1','2'],'gaps':[]}
        def send(content, source):
            data = {'id':'sample-receipt','model':'sample-model','choices':[{'finish_reason':'length','message':{'content':content}}]}
            with patch.dict(os.environ,OPENROUTER_API_KEY='test'), patch.object(openrouter,'urlopen',return_value=BytesIO(json.dumps(data).encode())):
                with openrouter.record_usage() as receipt:
                    result, generation, _ = openrouter.review('sample-model','Check the filing',source,role='A01',with_receipt=True)
            self.assertEqual(generation,'sample-receipt')
            return result, receipt['finding_source']
        self.assertEqual(send(json.dumps(reply)+' '*40,records),(reply,'complete_structured_reply_at_token_limit'))
        finding, source = send('{"summary":',records)
        self.assertEqual((finding['assessment'],source),('conflicting','factory_verified_conflict_after_truncation'))
        for broken in ('{"summary":',json.dumps(dict(reply, quotes=['99']))):
            with self.assertRaises(openrouter.IncompleteResponse):
                send(broken,records.replace('bbb','aaa').replace('905','900'))
        from adapters.claim_review import conflict_from_source
        amounts = {'2':'Current South Division trial balance, one period, GBP thousands.',
                   '5':'The only signed entries are fees 350 and refunds (70).',
                   '7':'The proposed import says the net total is 420.'}
        for role in ('A01','A03','A05'):
            findings = conflict_from_source(role,amounts)
            self.assertEqual(findings['assessment'],'conflicting')
            self.assertIn('280',findings['summary'])
            self.assertIsNone(conflict_from_source(role,amounts | {'10':'Additional entries await reconciliation.'}))

    def test_printed_deduction_in_a_row_name_needs_independent_scale_and_amount(self):
        line = {'9':'Service adjustment (1.25) - row in thousands'}
        row = dict(account='Service adjustment (1.25)',amount='-1.25',unit='thousands',citation='Line 9')
        finance_source.bind_row(row,line,False)
        self.assertEqual(row['account'],'Service adjustment')
        for other in ({'9':'Service adjustment (1.25) - reference only'}, {'9':'Service adjustment (1.25) - row in thousands'}):
            wrong = dict(row,account='Service adjustment (1.25)',amount='-2',citation='Line 9')
            with self.assertRaises(ValidationError):
                finance_source.bind_row(wrong,other,False)

    def test_bank_reconciliation_checks_reference_currency_amount_and_posting_count(self):
        lines = {'2':'The bank confirms 1 payment with reference TX-92 for GBP 4,250.50.',
                 '7':'Ledger posting sequence for TX-92: one posted entry of GBP 4250.50.',
                 '8':'Draft claim: The ledger matches the bank.'}
        self.assertEqual(finance_source.bank_reconciliation(lines)['assessment'],'supported')
        for posting in ('one posted entry of GBP 4250.05','two posted entries of GBP 4250.50 each, no reversal'):
            changed = lines | {'7':'Ledger posting sequence for TX-92: '+posting+'.'}
            self.assertEqual(finance_source.bank_reconciliation(changed)['assessment'],'conflicting')
        for changed in (lines | {'7':lines['7'].replace('TX-92','TX-93')},
                        lines | {'7':lines['7'].replace('GBP','EUR')}, lines | {'9':'Another posting was reversed.'}):
            self.assertIsNone(finance_source.bank_reconciliation(changed))

    def test_aggregate_payroll_scope_cannot_establish_individual_pay(self):
        from adapters.record_comparison import verified_record
        lines = {'6':'The draft states an employee-level salary can be shared using the report.',
                 '9':'The approved payroll report shows department totals only; personal wages are excluded.'}
        open_question = dict(assessment='insufficient',summary='No individual amount.',quotes=['6','9'],gaps=[])
        for answer in (specialist_memory.checked_reading(open_question,lines,'A07')[0],
                       upload_jobs.checked_upload(dict(open_question,quotes=['1','2']), '\n'.join(lines.values()),role='A07')):
            self.assertEqual(answer['assessment'],'conflicting')
        for other in (lines | {'9':'The payroll scope is awaiting confirmation.'},
                      lines | {'11':'A separately authorised staff pay record is attached.'},
                      lines | {'6':'The draft states that individual pay is missing.'}):
            self.assertIs(verified_record(open_question,other,'A07'),open_question)

    def test_approved_allocations_are_added_only_for_an_exhaustive_common_basis(self):
        lines = {'5':'The full EUR 1,300.50 has been allocated once.',
                 '7':'Approved allocation entries were EUR 1,200.50, EUR 120, and EUR (20) only in the same period.'}
        contrary = dict(assessment='conflicting', summary='The split needs checking.', gaps=[], quotes=['5','7'])
        supported = specialist_memory.checked_reading(contrary, lines, 'A05')[0]
        self.assertEqual(supported['assessment'], 'supported')
        self.assertIn('EUR 1300.50', supported['summary'])
        wrong = lines | {'5':lines['5'].replace('1,300.50','1,200.50')}
        upload = dict(contrary, assessment='supported', quotes=['1','2'])
        self.assertEqual(upload_jobs.checked_upload(upload, '\n'.join(wrong.values()), role='A05')['assessment'], 'conflicting')
        for changed in (lines | {'7':lines['7'].replace('EUR 120', 'GBP 120')},
                        lines | {'7':lines['7'].replace('only in the same period', 'including other periods')},
                        lines | {'5':lines['5']+' The client has paid.'},
                        lines | {'8':'A duplicate allocation was reversed.'}):
            self.assertIsNone(finance_source.allocation_total(changed))

    def test_future_work_cannot_confirm_completion_of_the_same_milestone(self):
        from adapters.record_comparison import verified_record
        answer = dict(summary='Confirmation missing.', quotes=['1', '2'], gaps=['Completion proof'], assessment='insufficient')
        lines = {'1': 'Delivery register lists milestone A-47 as complete.',
                 '2': 'Current evidence for A-47: a plan for future work, with no completion certificate.',
                 '3': 'Draft claim: Completion is confirmed.'}
        self.assertEqual(specialist_memory.checked_reading(answer, lines, 'A02')[0]['assessment'], 'conflicting')
        self.assertEqual(upload_jobs.checked_upload(answer, '\n'.join(lines.values()), role='A02')['assessment'], 'conflicting')
        for other in (lines | {'2':lines['2'].replace('A-47', 'A-46')}, lines | {'2':'Current evidence for A-47: unavailable.'},
                      lines | {'4':'A later completion certificate covers this milestone.'}):
            self.assertIs(verified_record(answer, other, 'A02'), answer)

    def test_finance_readers_constrain_scale_and_cite_the_missing_rate(self):
        from adapters import finance_documents

        source = {'5': 'Draft claim: EUR 200 converted to NGN 300,000.',
                  '8': 'The agreed exchange rate has not been supplied.'}
        props = specialist_memory.source_reply_options('F29', source)['response_schema']['schema']['properties']
        self.assertEqual(props['quotes']['items']['enum'], ['5', '8'])
        self.assertEqual(props['quotes']['minItems'], 1)
        controls = specialist_memory.source_reply_options('P52', {'9': 'The audience copy is pending.'}, {'R1': object()})
        self.assertEqual(controls['response_schema']['schema']['properties']['quotes']['minItems'], 1)
        with self.assertRaises(ValidationError):
            specialist_memory.checked_reading(dict(assessment='insufficient', summary='Approval pending.',
                                                   gaps=['Review the draft.'], quotes=[]), source, 'A08')
        with self.assertRaises(ValidationError):
            specialist_memory.checked_reading(dict(assessment='insufficient', summary='Rate missing.',
                                                   gaps=['Provide the rate.'], quotes=['7']), source, 'A05')

        heading = finance_documents.extraction_format()['schema']['properties']
        row = heading['rows']['items']['properties']
        self.assertEqual(set(heading['unit']['enum']), {'units', 'thousands', 'millions', 'unknown'})
        self.assertEqual(set(row['unit']['enum']), set(heading['unit']['enum']) | {'file'})
        scan = finance_documents.extraction_format(page_count=2)['schema']['properties']['rows']['items']
        self.assertEqual(scan['properties']['citation']['enum'], ['Page 1', 'Page 2'])
        draft = dict(entity='Unit', period='2026-11', currency='NGN', unit='mixed', unit_evidence='heading',
                     control_total='', issues=[], rows=[])
        with self.assertRaisesMessage(ValidationError, 'main table scale'):
            finance_documents.validate_draft(draft)

    def test_register_proof_uses_all_fields_and_leaves_other_claims_open(self):
        from adapters.record_comparison import verified_record
        held = dict(assessment='insufficient', summary='Missing proof.', quotes=['1','2'], gaps=['Get another decision.'])
        files = {'1':'Original submission. Sales Unit. February. Export PAY-92 has checksum abc9 and net GBP 4,250.',
                 '2':'Resubmission Sales Unit February PAY-92 with checksum abc9. The net is GBP 4250.',
                 '3':'Draft claim: This submission is an exact duplicate.'}
        handoff = {'1':'This handoff covers signed agreement revision 5.2 only.',
                   '2':'Recorded approval covers revision 5.2 and no other approval exists.',
                   '3':'The cover page states revision 5.2 is approved for handoff.'}
        for role, rows in [('A01', files), ('A07', handoff)]:
            with self.subTest(role=role):
                answer, (cites, _, _) = specialist_memory.checked_reading(held, dict(reversed(rows.items())), role)
                self.assertEqual((answer['assessment'], answer['gaps'], set(cites)), ('supported', [], set(rows)))
                upload = upload_jobs.checked_upload(held, '\n'.join(rows.values()), role=role)
                self.assertEqual(upload['assessment'], 'supported')
                self.assertIs(verified_record(held, rows | {'4':'A later decision limits this handoff.'}, role), held)
        changes = [('GBP 4250', 'GBP 4240'), ('abc9', 'Abc9'), ('GBP', 'USD')]
        for old, new in changes:
            altered = files | {'2': files['2'].replace(old, new)}
            self.assertEqual(verified_record(held, altered, 'A01')['assessment'], 'conflicting')
        for changed in [('February', 'March'), ('PAY-92', 'PAY-93'), ('Sales', 'Service')]:
            self.assertIs(verified_record(held, files | {'2': files['2'].replace(*changed)}, 'A01'), held)
        self.assertIs(verified_record(held, handoff | {'2':'Recorded approval covers revision 5.2 for pricing only.'}, 'A07'), held)
        self.assertEqual(verified_record(held, handoff | {'2':handoff['2'].replace('5.2','5.1')}, 'A07')['assessment'], 'conflicting')
        fixtures = json.loads(Path('fixtures/specialist-reliability.json').read_text())['cases']
        other = next(c['lines'] for c in fixtures if c['id'] == 'intake/repeat-other-workspace')
        self.assertEqual(verified_record(held, other, 'A01')['assessment'], 'conflicting')
        self.assertIs(verified_record(held, other | {'3':other['3']+' This return has a joint filing exemption.'}, 'A01'), held)

    def test_correct_net_and_unrelated_signature_request_on_both_readers(self):
        lines = {'1': 'Single current verified export, NGN thousands, same month and population. Two entries.',
                 '2': 'Receipts 215 and adjustments (35). Parentheses mean negative.',
                 '3': 'The reconciliation claims the signed net is 180.'}
        held = dict(summary='The numbers agree.', assessment='insufficient',
                    quotes=['2','3'], gaps=['Provide a handwritten signature.'])
        checked, (cites, _, report) = specialist_memory.checked_reading(held, lines, 'A05')
        self.assertEqual((checked['assessment'], checked['gaps'], cites), ('supported', [], list(lines)))
        self.assertIn('215 + (-35) = 180', report)
        upload = upload_jobs.checked_upload(held, '\n'.join(lines.values()), role='A05')
        self.assertEqual((upload['assessment'], upload['quotes']), ('supported', list(lines.values())))
        bad_citation = dict(held, quotes=['20'])
        with self.assertRaises(ValidationError):
            specialist_memory.checked_reading(bad_citation, lines, 'A05')
        with self.assertRaises(ValidationError):
            upload_jobs.checked_upload(bad_citation, '\n'.join(lines.values()), role='A05')
        errors = dict(lines, **{'3':'The reconciliation claims the signed net is 250.'})
        rejected, _ = specialist_memory.checked_reading(dict(held, assessment='supported', gaps=[]), errors, 'A05')
        self.assertEqual(rejected['assessment'], 'conflicting')
        for wrong in (specialist_memory.checked_reading(bad_citation, errors, 'A05')[0],
                      upload_jobs.checked_upload(bad_citation, '\n'.join(errors.values()), role='A05')):
            self.assertEqual(wrong['assessment'], 'conflicting')
            self.assertIn('Factory calculation.', wrong['summary'])
        variants = [
            {'4': 'The bank says that five rows are missing.'},
            {'3': 'The reconciliation claims the signed net is 180 and that the manager approved it.'},
            {'2': 'Receipts 215 and adjustments (35) in millions.'},
            {'2': 'Receipts 215 and adjustments (35). Further adjustments are still disputed.'},
        ]
        for variant in variants:
            with self.subTest(variant=variant):
                self.assertIs(finance_source.guard_control(held, lines | variant), held)
        incomplete = lines | {'2':'Receipts 215 and adjustments [unavailable].'}
        for guess in ('supported', 'conflicting'):
            finding = finance_source.guard_control(dict(held, assessment=guess), incomplete)
            self.assertEqual((finding['assessment'], finding['quotes']), ('insufficient', list(incomplete)))
        more = incomplete | {'4':'A second independent control sheet explicitly contradicts the draft.'}
        self.assertIs(finance_source.guard_control(held, more), held)

    def test_independent_evidence_is_identified_on_both_reader_paths(self):
        from adapters.claim_review import instruction
        fixture = json.loads(Path('fixtures/specialist-reliability.json').read_text())
        cases = {row['id']: row for row in fixture['cases']}
        examples = [('A01/workflow/clean', 'lines for file fingerprints include 1, 2'),
                    ('A07/workflow/clean', 'lines for decision records include 2'),
                    ('controls/approval-withdrawn', 'lines for decision records include 1, 2')]
        for key, hint in examples:
            with self.subTest(key=key):
                lines = cases[key]['lines']
                comparison = instruction(lines)
                self.assertIn(hint, comparison)
                self.assertIn(comparison, specialist_memory.reading_request('Check the record.', lines)[0])
                with patch.object(openrouter, 'completion') as call:
                    openrouter.review('test', 'Review', '\n'.join(lines.values()))
                self.assertIn(comparison, call.call_args.args[1])
                for options in (call.call_args.kwargs, specialist_memory.source_reply_options(cases[key]['process'], lines)):
                    quotes = options['response_schema']['schema']['properties']['quotes']
                    self.assertEqual((quotes['items']['enum'], quotes['minItems']), (list(lines), 1))

    def test_101_lines_reconcile_to_one_printed_total_across_batches(self):
        import re
        from adapters import finance_documents
        lines=['Synthetic NGN. Amounts in units.']+[f'Account {n} | 1' for n in range(1,102)]+['Control total 101']
        def read(model, prompt, content, **opts):
            rows=[]
            for line in content.splitlines():
                match=re.fullmatch(r'(\d+): (Account \d+) \| 1',line)
                if match:
                    rows.append(dict(account=match[2],amount='1',unit='file',citation='Line '+match[1]))
            return dict(entity='Demo',period='2026-11',currency='NGN',unit='units',unit_evidence='heading',
                        rows=rows,issues=[],control_total='101' if 'Control total 101' in content else '')
        with patch.object(openrouter,'completion',side_effect=read) as provider:
            draft=finance_documents.read('test','synthetic.txt','\n'.join(lines).encode())
        self.assertEqual(provider.call_count,3)
        self.assertEqual((len(draft['rows']),draft['calculated_total'],draft['control_total']),(101,'101','101'))

    def test_signed_amount_is_a_complete_monetary_value(self):
        for value, line, valid in [('20','Signed total 120',False), ('20','Signed total (20)',False),
                ('2026','In 2026 the signed total was NGN 120.',False), ('(20)','Signed total (20)',True),
                ('120','In 2026 the signed total was NGN 120.',True), ('0','Signed total 0',True)]:
            with self.subTest(value=value,line=line):
                data = dict(summary='Reviewed',quotes=['1'],gaps=[],assessment='supported',
                            facts=[dict(field='total',line='1',value=value)])
                if valid:
                    _, anchors, _ = specialist_memory.validate_output(data, {'1':line})
                    self.assertEqual(line[anchors[0]['start']:anchors[0]['end']],value)
                else:
                    with self.assertRaises(ValidationError):
                        specialist_memory.validate_output(data, {'1':line})

    def test_printed_amount_survives_mixed_units_and_wrong_control(self):
        lines={'1':'Service 250','2':'Reserve (2) millions','3':'Net total (1600) in thousands'}
        draft=dict(unit='thousands',control_total='',issues=[],rows=[
            dict(account='Service',amount='250',unit='file',citation='Line 1'),
            dict(account='Reserve',amount='-2',unit='millions',citation='Line 2')])
        result=finance_source.verify(draft,lines)
        self.assertEqual((result['control_total'],result['calculated_total']),('(1600)','-1750000'))
        self.assertIn('differs',result['issues'][-1])

    def test_original_arithmetic_note_cannot_contradict_checked_figures(self):
        lines = {'1':'Service 250', '2':'Reserve (2) millions', '3':'Net total (1750) in thousands'}
        notes = ['Printed net and rows do not reconcile.', 'Three pages are missing.', 'Check the account classification.']
        draft = dict(unit='thousands',control_total='',issues=notes,rows=[
            dict(account='Service',amount='250',unit='file',citation='Line 1'),
            dict(account='Reserve',amount='-2',unit='millions',citation='Line 2')])
        result = finance_source.verify(draft,lines)
        self.assertEqual(result['calculated_total'],'-1750000')
        self.assertEqual(result['issues'],['Check the account classification.'])
        self.assertEqual(result['reader_observations'],notes)

    def test_visual_pdf_reading_needs_an_existing_page_and_finance_confirmation(self):
        from copy import deepcopy
        from io import BytesIO
        from adapters import finance_documents
        from pypdf import PdfWriter
        pdf = PdfWriter()
        pdf.add_blank_page(width=300,height=300)
        data = BytesIO()
        pdf.write(data)
        reply = dict(entity='Unit',period='May',currency='NGN',unit='units',unit_evidence='Page 1',
                     control_total='',issues=['The totals appear unusual.'],
                     rows=[dict(account='Service',amount='10',unit='file',citation='Page 1: Service 10')])
        with patch.object(openrouter,'completion',side_effect=lambda *args, **kwargs: deepcopy(reply)):
            reading = finance_documents.read('test','scan.pdf',data.getvalue())
            self.assertEqual(reading['reconciliation'],'unconfirmed')
            self.assertEqual(reading['issues'],['Check the control total against its source.'])
            reply['rows'][0]['citation']='Page 2: Service 10'
            with self.assertRaisesMessage(ValidationError,'existing page'):
                finance_documents.read('test','scan.pdf',data.getvalue())

    def test_figure_requires_the_original_cell_and_sign(self):
        lines={'1':'Ledger | A2: Services | B2: (120) | C2: 20'}
        for value,cite,valid in [('-120','B2',True), ('120','B2',False), ('20','B2',False), ('20','Z99',False)]:
            row=dict(account='Services',amount=value,citation=cite,unit='file')
            if valid:
                finance_source.bind_row(row,lines,True)
                self.assertIn('B2: (120)',row['citation'])
            else:
                with self.assertRaises(ValidationError):
                    finance_source.bind_row(row,lines,True)

    def test_comparative_column_and_missing_detail(self):
        lines = {'1':'Account | November | October','2':'Revenue | 150 | 90',
                 '3':'Refund | (30) | (10)','4':'Signed net total | 120 | 80'}
        draft = dict(period='2026-11',unit='units',control_total='120',issues=[],
                     rows=[dict(account='Revenue',amount='90',unit='file',citation='Line 2')])
        with self.assertRaisesMessage(ValidationError, 'selected reporting period'):
            finance_source.verify(draft,lines)
        draft['rows'][0].update(amount='150',citation='Line 2')
        result = finance_source.verify(draft,lines)
        self.assertTrue(any('Line 3' in issue and 'missing' in issue for issue in result['issues']))
        sheets = {'1':'Plan | A1: Type | B1: November | C1: October',
                  '2':'Other | A2: Revenue | B2: 888','3':'Plan | A3: Revenue | B3: 150 | C3: 90'}
        self.assertEqual(finance_source.comparative_columns(sheets,'November 2026',True), {'3':'150'})

    def test_comparative_total_comes_from_the_column_for_the_requested_year_and_month(self):
        lines = {'1':'Account | March 2025 | March 2026','2':'Fees | 45 | 70','3':'Signed net total | 45 | 70'}
        for model_total in ('', '45', '70000'):
            draft = dict(period='2026-03',unit='thousands',control_total=model_total,issues=[],
                         rows=[dict(account='Fees',amount='70',unit='file',citation='Line 2')])
            checked = finance_source.verify(draft,lines)
            self.assertEqual(checked['control_total'],'70')
            self.assertIn('Line 3:',checked['control_citation'])
            self.assertEqual(checked['calculated_total'],'70000')
            self.assertEqual(checked['reconciliation'],'unconfirmed')
        self.assertEqual(finance_source.comparative_columns(lines,'March 2027',False)['3'],'')

    def test_upload_refusal_and_exact_quote_normalisation(self):
        from adapters.claim_review import quote_keys
        original = {'1':'Draft claim: Sales fell.', '2':'Source record: Sales rose.'}
        self.assertEqual(quote_keys(['1: Sales fell.','Sales rose.'], original), ['1','2'])
        self.assertEqual(quote_keys(['2: Sales fell.','Sales'], original), ['2: Sales fell.','Sales'])
        reply=dict(summary='Signed source',quotes=['1: Printed net (20)'],gaps=[],assessment='supported')
        payload = json.dumps({'choices':[{'message':{'content':json.dumps(reply)}}]}).encode()
        for code in (404,429,503):
            refusal = HTTPError('test',code,'Unavailable',{'Retry-After':'0'},None)
            with patch.dict(os.environ, OPENROUTER_API_KEY='synthetic'), patch.object(
                    openrouter,'urlopen',side_effect=[refusal,BytesIO(payload)]) as calls:
                result=openrouter.review('test','Finance','Printed net (20)')
            self.assertEqual(calls.call_count,2)
            self.assertIs(calls.call_args_list[0].args[0],calls.call_args_list[1].args[0])
            body = json.loads(calls.call_args.args[0].data)
            self.assertEqual(body['temperature'], 0)
            self.assertEqual(body['response_format']['type'], 'json_schema')
        for error in (TimeoutError(), HTTPError('test',429,'Wait',{'Retry-After':'40'},None)):
            with patch.object(openrouter,'urlopen',side_effect=error) as calls, self.assertRaises(type(error)):
                openrouter.open_completion(object(),10)
            calls.assert_called_once()
        self.assertEqual(upload_jobs.checked_upload(result,'Printed net (20)')['quotes'],['Printed net (20)'])
        with self.assertRaises(ValidationError):
            upload_jobs.checked_upload(dict(reply,quotes=['1: Printed net 20']),'Printed net (20)')

    def test_unrelated_plan_line_and_six_material_findings(self):
        shape = specialist_memory.source_reply_options('P41',{'3':'Contract','8':'Progress'})
        fields = shape['response_schema']['schema']['properties']
        self.assertEqual(fields['quotes']['items']['enum'],['3','8'])
        self.assertEqual(fields['facts']['maxItems'],0)
        self.assertEqual(specialist_memory.source_reply_options('P41',{'4':'Approved'}, {'R1':object()})
                         ['response_schema']['schema']['properties']['facts']['items']['enum'],['R1'])
        self.assertFalse(weekly_comparison.relevant_plan_line('dependencies','Office opens Monday.',
                                                              {'draft':'Testing depends on signed acceptance.'}))
        lines={str(n):'Source line' for n in range(6)}
        findings=[dict(report='r',line=n,issue='Check this recorded claim.') for n in lines]
        self.assertEqual(specialist_coordination.validated('review',{'findings':findings},
                         {'reports':{'r':{'cited_evidence':lines}}})['findings'],findings)

    def test_fictional_suite_uses_real_assignments_and_covers_every_reader(self):
        cases=json.loads(Path('fixtures/specialist-reliability.json').read_text())['cases']
        self.assertEqual(len(cases),len({item['id'] for item in cases}))
        for item in cases:
            if 'role' in item:
                self.assertIn(item['role'],{r['id'] for r in routes()[item['process']]['specialist_roles']})
        self.assertEqual({r['role'] for r in cases if r.get('upload')},set(upload_jobs.ROLES))


class RetrievalTests(TestCase):
    def test_older_match_and_excluded_project(self):
        from django.db.models import F
        from apps.agents.department_context import Register
        from apps.core.models import Evidence
        from apps.core.services import add_evidence
        from tests.helpers import setup_case
        actor, case = setup_case(username='memory-project-reader')
        other, hidden = setup_case(username='memory-other-project')
        target = add_evidence(actor,case.pk,'plan','A','Client bank reconciliation')
        foreign = add_evidence(other,hidden.pk,'plan','B','Private bank reconciliation')
        for n in range(10):
            add_evidence(actor,case.pk,'plan','Filed',f'Filing {n}')
        group = Register('example','Files',Evidence.objects.filter(case=case).annotate(reference=F('source')),
                         '{reference}','{reference}')
        for question in ('Client bank reconciliation',f'#{target.pk}',
                         'Which file checked the customer cash against the bank statement?'):
            found = list(group.matching_entries(question).values_list('pk',flat=True)[:4])
            self.assertEqual(found[0],target.pk)
            self.assertNotIn(foreign.pk,found)

    def test_current_chat_memory_and_revocation(self):
        from apps.agents.assistant import conversation_history
        from apps.agents.assistant_models import AssistantConversation, AssistantTurn
        from tests.helpers import setup_case
        actor, case = setup_case(username='memory-staff')
        chat = AssistantConversation.objects.create(actor=actor, case=case, persona='tola')
        cited = {'label':'Safety check','fact':'Current version'}
        for n in range(7):
            AssistantTurn.objects.create(conversation=chat,status='answered',question=f'q{n}',answer=f'a{n}',
                                         context_hash='same' if n!=5 else 'old',sources=[cited])
        turn = AssistantTurn.objects.create(conversation=chat, question='Follow up')
        handles = {'S1':cited}
        history = conversation_history(turn,handles,'same',report_only=False)
        self.assertEqual([item['question'] for item in history],['q0','q1','q2','q3','q4','q6'])
        self.assertEqual(conversation_history(turn,handles,'changed',report_only=False),[{'current_source_references':['S1']}])
        self.assertEqual(conversation_history(turn,{},'changed',report_only=False),[])
        self.assertEqual(conversation_history(turn,handles,'same',report_only=True),[])


@skipUnless(os.getenv('PSL_STATION_SUITE')=='reliability','Explicit live design worker and isolated private test storage.')
class HostedFinanceFiles(TestCase):
    def test_original_uploads_to_the_two_finance_readers(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from adapters import case_uploads
        from apps.agents import upload_views
        from apps.finance import document_review
        from apps.identity.models import Grant
        from tests.helpers import setup_case
        actor, case = setup_case(username='synthetic-file-preparer')
        for action in ('case.read','agent.extract','evidence.add','finance.read','finance.review'):
            Grant.objects.get_or_create(user=actor,case=case,action=action)
        with patch.dict(os.environ,OPENROUTER_MODEL=os.environ['PSL_ACCEPTANCE_SOURCE_MODEL'],
                        OPENROUTER_API_KEY=os.environ['PSL_ACCEPTANCE_SOURCE_KEY']):
            for expected in ('clean','fault'):
                cases=json.loads(Path('fixtures/specialist-reliability.json').read_text())['cases']
                example=next(row for row in cases if row['id']==f'A05/workflow/{expected}')
                raw='\n'.join(example['lines'].values()).encode()
                original=upload_views.upload_file(actor,case,SimpleUploadedFile('comparison.txt',raw))
                self.addCleanup(case_uploads.discard_unbound,original.key)
                job=upload_views.queue_draft(actor,original,'A05')
                self.assertTrue(upload_jobs.run_once())
                job.refresh_from_db()
                self.assertEqual((job.status,job.result.get('assessment')),('draft',example['expected']))
                self.assertEqual(original.sha256,job.result['source_sha256'])
            example=next(row for row in cases if row['id']=='Finance/mixed')
            doc=document_review.submit(actor,case,SimpleUploadedFile('mixed.txt',example['document'].encode()))
            self.addCleanup(case_uploads.discard_unbound,doc.key)
            self.assertTrue(document_review.run_once())
            doc.refresh_from_db()
            self.assertEqual(doc.status,'review',doc.message)
            self.assertEqual(doc.draft['calculated_total'],'-1750000')
            self.assertFalse(doc.figures.exists())

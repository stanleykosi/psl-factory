"""Closed-month comparison. Synthetic amounts, real report services and posted entries."""
from copy import deepcopy
from decimal import Decimal
from uuid import uuid4

from django.test import SimpleTestCase
from adapters import quickbooks_close, quickbooks_movements as movements, quickbooks_reports as qb
from apps.agents import chat_reports
from apps.agents.assistant_models import AssistantConversation
from apps.finance import ledger_schedules, report_ledger
from apps.finance.report_models import ReportLedgerReading
from . import test_finance_report_ledger as reports


def section(key, opening, lines):
    def row(day, delta, running):
        return {'ColData':[{'value':day},{'value':delta},{'value':running}]}
    return {
        'Header':{'ColData':[{'value':'Unpublished account', 'id':key}]},
        'Rows':{'Row':[row('Beginning Balance', '', opening), *(row(*values) for values in lines)]},
    }


def statement(*sections):
    return {
        'Header':dict(ReportName='GeneralLedger',ReportBasis='Accrual',Currency='NGN',
                      StartPeriod='2026-01-01',EndPeriod='2026-01-31'),
        'Columns':{'Column':[{'MetaData':[dict(Name='ColKey',Value=key)]} for key in movements.COLUMNS]},
        'Rows':{'Row':list(sections)},
    }


def detail():
    data=reports.sample('receivables')
    data['accounts'][0]['opening']='0.00'
    return data


def sample_journals():
    chart = {
        '306': {'type':'Other Current Asset'}, '109': {'type':'Income'},
        '204': {'type':'Other Current Liability'}, '101': {'type':'Bank'}, '408': {'type':'Expense'},
    }

    def entry(day, *lines):
        return dict(TxnDate=day, PrivateNote='Never copy a journal description', Line=[
            dict(Amount=str(abs(n)), DetailType='JournalEntryLineDetail',
                 JournalEntryLineDetail=dict(AccountRef={'value':key}, PostingType='Debit' if n>0 else 'Credit'))
            for key, n in lines
        ])

    entries = {
        'private-sale': entry('2026-01-03', ('306',1080), ('109',-1050), ('204',-30)),
        'private-bank': entry('2026-01-08', ('306',-430), ('101',400), ('408',30)),
    }
    return chart, entries


class MovementChecks(SimpleTestCase):
    def test_clues_require_complete_balanced_journals_and_matching_signed_debt_postings(self):
        chart, entries = sample_journals()
        groups = []
        counts, _ = quickbooks_close.journal_profile(entries,chart,groups=groups)
        self.assertEqual(counts['lines'],6)
        source = {'306':[movements.mark('example',day,parts[0][-1]) for day,parts in groups]}
        clues = movements.journal_clues('example',groups,source)
        self.assertEqual(len(clues),2)
        self.assertIn(movements.mark('example','2026-01-03',Decimal('1050')),
                      [tag for clue in clues for tag in clue['income']])
        self.assertIn(movements.mark('example','2026-01-08',Decimal('-400')),
                      [tag for clue in clues for tag in clue['bank']])
        self.assertNotIn('2026-',str(clues))
        self.assertNotIn('private-',str(clues))
        self.assertNotIn('description',str(clues))
        self.assertEqual(movements.journal_clues('different',groups,source),[])
        self.assertEqual(movements.journal_clues('example',groups,{'306':source['306'][:1]}),[])
        self.assertEqual(movements.journal_clues('example',groups+groups,source),[])
        self.assertEqual(movements.journal_clues('example',list(reversed(groups)),source),clues)
        entries['private-bank']['Line'][1]['Amount']='401'
        groups = []
        with self.assertRaises(qb.Unavailable):
            quickbooks_close.journal_profile(entries,chart,groups=groups)
        self.assertEqual(groups,[])

    def test_only_an_unexplained_control_on_the_selected_account_gives_a_pointer(self):
        from apps.finance.receivable_comparison import _pointers
        from collections import Counter

        data = {'movement_clues': [
            dict(controls=[['other','x']], income=['outside'], bank=[]),
            dict(controls=[['chosen','y']], income=['already matched'], bank=[]),
            dict(controls=[['chosen','z']], income=[], bank=['look here']),
        ]}
        self.assertEqual(_pointers(data, {'chosen'}, Counter(y=1)), (set(), {'look here'}))

    def test_signed_amount_and_day_are_scoped_and_do_not_expose_names(self):
        data=detail()
        raw=statement(section('306','0',[
            ('2026-01-04','680','680'), ('2026-01-05','-30','650'),
        ]))
        result=movements.extract(raw,data,'sample')['306']
        self.assertIn(movements.mark('sample','2026-01-05',Decimal('-30.00')),result)
        for scope, day, change in [('other',5,'-30'),('sample',4,'-30'),('sample',5,'30')]:
            self.assertNotIn(movements.mark(scope,'2026-01-0'+str(day),Decimal(change)),result)
        self.assertEqual(len(result),2)
        self.assertNotIn('Unpublished',str(result))
        self.assertNotIn('2026-',str(result))
        with self.assertRaises(qb.Unavailable):
            movements.mark('sample','2026-01-05',Decimal('3.001'))

    def test_partial_detail_is_never_inferred_as_an_empty_month(self):
        data=detail()
        target=section('306','0',[('2026-01-03','650','650')])
        for raw in [statement(),statement(target,target), statement(section('309','0',[])),
                    statement(section('306','100',[('2026-01-03','550','650')])),
                    statement(section('306','0',[('2026-01-03','650','650.01')])),
                    statement(section('306','0',[('2026-02-03','650','650')])),
                    statement(section('306','0',[('2026-01-03','65','65')])),
                    statement(section('306','0',[('2026-01-03','650.001','650.001')]))]:
            self.assertEqual(movements.extract(raw,data,'sample'),{})
        bad=deepcopy(target)
        bad['Rows']['Row'].pop(0)
        data['accounts'].append(reports.account('308','Other Current Asset','80','80'))
        self.assertEqual(movements.extract(statement(bad,section('308','80',[])),data,'sample'),{'308':[]})

    def test_invalid_header_or_out_of_scope_cannot_return_candidates(self):
        data=detail()
        for field, value in [('EndPeriod','2026-01-30'),('Currency','USD'),('ReportBasis','Cash')]:
            raw=statement()
            raw['Header'][field]=value
            with self.assertRaises(qb.Unavailable):
                movements.extract(raw,data,'sample')
        raw=statement()
        raw['Columns']['Column'].reverse()
        with self.assertRaises(qb.Unavailable):
            movements.extract(raw,data,'sample')
        for lane in ('forecast','company'):
            self.assertEqual(movements.read(None,None,None,dict(data,lane=lane)),{})
        self.assertEqual(movements.read(None,None,None,dict(data,complete=False)),{})


class DebtComparison(reports.LedgerReportCase):
    """Exercise the same scoped HTTP actions a lead and member use."""

    def movements(self, entries, *, initial='0', unknown=False, with_journals=False):
        data=detail()
        data['accounts'][0]['opening']=initial
        # Exclude a different account even when it carries the same amount and date.
        data['accounts'].append(reports.account('999','Other Current Asset','1050.00','0'))
        raw=statement(section('306',initial,entries),section('999','0',[('2026-01-03','1050','1050')]))
        data['movement_marks']=movements.extract(raw,data,self.tag)
        if with_journals:
            chart, journals = sample_journals()
            groups = []
            quickbooks_close.journal_profile(journals,chart,groups=groups)
            data['movement_clues']=movements.journal_clues(self.tag,groups,data['movement_marks'])
        if unknown:
            del data['movement_marks']['306']
        reading=ReportLedgerReading.objects.create(case=self.case, actor=self.lead,period=data['period'],
            lane='receivables',grant=self.tag,payload=data,
            fingerprint=report_ledger.fingerprint(self.case,data['period'],'receivables',self.tag,data))
        return reading

    def select(self, *, both=False):
        path, body=self.choices('receivables','control')
        if not both:
            ref=ledger_schedules.identity({'id':'306'})
            body['selection']=[row for row in body['selection'] if row['ref']==ref]
        response=self.post(path,**body)
        self.assertEqual(response.status_code,201,response.content[:300])

    def test_real_report_actions_keep_cash_unchanged_and_private_after_signing(self):
        self.bills()
        read=self.movements([('2026-01-03','1050','1050'), ('2026-01-08','-400','650'),
            ('2026-01-10','30','680'),('2026-01-13','-20','660'),('2026-01-14','-10','650')])
        self.select()
        self.client.force_login(self.member)
        result=self.generate('receivables')
        control=next(f for f in result['figures'] if f['key']=='ledger')
        self.assertEqual(control['amount'],'650.00')
        self.assertIn('Possible one-to-one matches total 5.',control['trace'][0])
        self.assertNotIn('Private account',str(result))
        self.assertNotIn(read.payload['movement_marks']['306'][0],str(result))
        url=self.base+'/edition/'+str(result['id'])
        response=self.post(url+'/explain',question='Which entries have a match?')
        self.assertEqual(response.status_code,200)
        self.assertIn('cannot prove which bill was paid',response.json()['answer'])
        book=self.review(result)
        self.assertEqual(book.value('Book comparison','B4'),5)
        self.assertEqual(book.label('GL','H4'),'Possible match')
        self.assertEqual(book.value('Open invoices','H2'),650)

    def test_date_difference_and_repeated_amounts_are_visible_even_when_totals_agree(self):
        self.supply('bills','2025-12-30,O,Example,Old,2026-01-05,opening,50,0\n'
                    '2026-01-03,A,Example,I1,2026-01-21,invoice,400,0\n'
                    '2026-01-03,B,Example,I2,2026-01-23,invoice,400,0')
        self.supply('settlements','2026-01-07,P,Example,I1,receipt,200\n2026-01-31,complete')
        self.movements([('2026-01-03','400','450'),('2026-01-04','400','850'),
                        ('2026-01-08','-200','650')],initial='50')
        self.select()
        self.client.force_login(self.member)
        result=self.generate('receivables')
        control=next(f for f in result['figures'] if f['key']=='ledger')
        self.assertIn('GL rows GL!5, GL!6 for repeated amounts',control['trace'][0])
        self.assertIn('GL row GL!7 for different dates or combined entries',control['trace'][0])
        url=self.base+'/edition/'+str(result['id'])+'/explain'
        answer=self.post(url,question='Which bill references are missing?').json()['answer']
        self.assertIn('Verify the bill references separately.',answer)
        self.assertNotIn('All listed checks pass',answer)
        summary=self.post(url,question='Report summary').json()['answer']
        self.assertIn('GL rows GL!5, GL!6 for repeated amounts',summary)
        self.assertEqual(summary.count('cannot prove which bill was paid'),1)
        self.assertIn('2 unmatched in the schedule and 2 in the books',control['trace'][0])
        book=self.review(result)
        self.assertEqual(book.label('GL','H4'),'Opening or earlier')
        self.assertEqual(book.label('GL','H5'),'Repeated amount')
        self.assertEqual(book.label('GL','H7'),'Check date or batch')
        self.assertEqual(book.value('Book comparison','B7'),2)
        self.assertEqual(book.value('Book comparison','B8'),2)

    def test_income_and_bank_leads_neither_pay_a_bill_nor_count_as_matches(self):
        self.bills()
        reading=self.movements([('2026-01-03','1080','1080'), ('2026-01-08','-430','650'),
            ('2026-01-10','30','680'),('2026-01-13','-20','660'),('2026-01-14','-10','650')],
            with_journals=True)
        self.select()
        self.client.force_login(self.member)
        row=self.generate('receivables')
        url=self.base+'/edition/'+str(row['id'])+'/explain'
        text=self.post(url,question='What is missing?').json()['answer']
        self.assertIn('GL row GL!4 for income lines',text)
        self.assertIn('GL row GL!5 for bank entries',text)
        self.assertIn('2 unmatched in the schedule and 2 in the books',text)
        self.assertNotIn(reading.payload['movement_clues'][0]['controls'][0][1],str(row)+text)
        self.assertNotIn('private-sale',text)
        chat = AssistantConversation.objects.create(case=self.case, actor=self.member, persona='chidi')
        shown = chat_reports.handle(chat,'Show January 2026 receivables',{},str(uuid4()))
        self.assertTrue(chat_reports.current(chat,shown.state))
        self.assertIn('GL row GL!4 for income lines',shown.answer)
        self.assertIn('Verify the bill references separately.',shown.answer)
        self.assertNotIn('All 2 checks passed',shown.answer)
        detail = chat_reports.handle(chat,'Explain the outstanding debt',shown.state,str(uuid4()))
        self.assertEqual(detail.answer.count('GL row GL!5 for bank entries'),1)
        note = chat_reports.handle(chat,'Submit for review',shown.state,str(uuid4()))
        decision = chat_reports.handle(chat,'Customer receipts checked against the ledger',note.state,str(uuid4()))
        self.assertEqual(decision.state['stage'],'confirm')
        self.assertIn('GL row GL!4 for income lines',decision.answer)
        self.assertNotIn('All 2 checks passed',decision.answer)
        book=self.review(row)
        self.assertEqual(book.value('Open invoices','H2'),650)
        self.assertEqual(book.label('GL','H4'),'Check sales entry')
        self.assertEqual(book.label('GL','H5'),'Check bank entry')
        self.assertEqual(book.value('Book comparison','B4'),3)
        self.assertEqual(book.value('Book comparison','B6'),2)
        self.assertEqual(book.value('Book comparison','B9'),1)
        self.assertEqual(book.value('Book comparison','B10'),1)

    def test_one_unknown_control_withholds_entire_comparison_and_details_stay_private(self):
        self.bills()
        self.movements([('2026-01-03','650','650')],unknown=True)
        self.select(both=True)
        result=self.generate('receivables')
        trace=next(f['trace'] for f in result['figures'] if f['key']=='ledger')
        self.assertIn('did not verify the full movement list',trace[0])
        self.assertNotIn('single candidate',str(trace))
        self.assertFalse(result['checks'][0]['passed'])

    def test_missing_inputs_and_changed_ledger_cannot_yield_a_current_comparison(self):
        self.movements([('2026-01-03','650','650')])
        self.select()
        result=self.generate('receivables')
        trace=next(f['trace'] for f in result['figures'] if f['key']=='ledger')
        self.assertIn('records are incomplete',trace[0])
        self.movements([('2026-01-04','650','650')])
        url=self.base+'/edition/'+str(result['id'])
        self.assertTrue(self.client.get(url).json()['stale'])
        self.assertEqual(self.post(url,action='submitted',pin=result['pin'],note='Stale read').status_code,409)

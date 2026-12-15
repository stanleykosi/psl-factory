"""Closed-month comparison. Synthetic amounts, real report services and posted entries."""
from copy import deepcopy
from decimal import Decimal

from django.test import SimpleTestCase
from adapters import quickbooks_movements as movements, quickbooks_reports as qb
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


class MovementChecks(SimpleTestCase):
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

    def movements(self, entries, *, initial='0', unknown=False):
        data=detail()
        data['accounts'][0]['opening']=initial
        # Exclude a different account even when it carries the same amount and date.
        data['accounts'].append(reports.account('999','Other Current Asset','1050.00','0'))
        raw=statement(section('306',initial,entries),section('999','0',[('2026-01-03','1050','1050')]))
        data['movement_marks']=movements.extract(raw,data,self.tag)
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
        self.supply('settlements','2026-01-07,P,Example,I1,receipt,200')
        self.movements([('2026-01-03','400','450'),('2026-01-04','400','850'),
                        ('2026-01-08','-200','650')],initial='50')
        self.select()
        self.client.force_login(self.member)
        result=self.generate('receivables')
        control=next(f for f in result['figures'] if f['key']=='ledger')
        self.assertIn('GL rows 5, 6 for repeated amounts',control['trace'][0])
        self.assertIn('GL row 7 for different dates or combined entries',control['trace'][0])
        url=self.base+'/edition/'+str(result['id'])+'/explain'
        answer=self.post(url,question='Which bill references are missing?').json()['answer']
        self.assertIn('Verify the bill references separately.',answer)
        self.assertNotIn('All listed checks pass',answer)
        summary=self.post(url,question='Report summary').json()['answer']
        self.assertIn('GL rows 5, 6 for repeated amounts',summary)
        self.assertEqual(summary.count('cannot prove which bill was paid'),1)
        self.assertIn('2 unmatched in the schedule and 2 in the books',control['trace'][0])
        book=self.review(result)
        self.assertEqual(book.label('GL','H4'),'Opening or earlier')
        self.assertEqual(book.label('GL','H5'),'Repeated amount')
        self.assertEqual(book.label('GL','H7'),'Check date or batch')
        self.assertEqual(book.value('Book comparison','B7'),2)
        self.assertEqual(book.value('Book comparison','B8'),2)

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

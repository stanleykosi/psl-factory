"""Synthetic posted lines through private download, Finance's decision, publication and staleness."""
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, SimpleTestCase, override_settings

from adapters import quickbooks_reports as qb
from adapters.quickbooks_sales import Sales
from apps.core.models import Audit
from apps.finance import generation, ledger_layout, ledger_sales, report_inputs, report_ledger, reports
from apps.finance.report_books import Book, MAIN, xml
from apps.finance.report_layout import Layout
from apps.finance.report_models import ReportInput, ReportLedgerReading
from . import test_finance_report_ledger as base


def rows():
    sales = Sales(descriptions=True)
    for n, amount in enumerate(('1100.00','-100.00'),1):
        sales.collect(dict(Id=str(n),TxnDate=f'2026-01-{n+1:02}',DocNumber='A'+str(n),SyncToken='3'),
                      dict(Id='1',Description='Synthetic 09000000000 person@example.com'), '401', Decimal(amount))
    return sales


class JournalProjection(SimpleTestCase):
    def test_redacted_text_is_transient_and_each_month_must_reconcile(self):
        sales = rows()
        chart = {'401':{'type':'Income'}}
        end = date(2026,2,28)
        result = sales.reconcile(chart,{'401':['-1000.00',None]},end)
        self.assertEqual([r['amount'] for r in result],['1100.00','-100.00'])
        self.assertNotIn('Synthetic',str(result))
        self.assertNotIn('example.com',str(sales.notes))
        self.assertNotIn('09000000000',str(sales.notes))
        for values in [['-999.99','-0.01'], ['-1100.00','100.00'],[None,'-1000.00'],['-1000.00']]:
            with self.assertRaises(qb.Unavailable):
                sales.reconcile(chart,{'401':values},end)

    def test_duplicate_lines_and_unsafe_numbers_hold_only_the_optional_sheet(self):
        item = dict(Id='100',TxnDate='2026-01-02',DocNumber='J1',SyncToken='0')
        line = dict(Id='4',Description='Sensitive')
        sales = Sales()
        sales.collect(item,line,'401',Decimal('4'))
        self.assertIsNone(sales.notes)
        for record in [item,dict(item,DocNumber='=SUM(A1)'),dict(item,DocNumber='')]:
            with self.assertRaises(qb.Unavailable):
                sales.collect(record,line,'401',Decimal('4'))


@override_settings(CSRF_TRUSTED_ORIGINS=[base.grants.ORIGIN])
class PostedSales(TestCase):
    fixtures_class = base.LedgerReports.fixtures_class
    setUpTestData = classmethod(fixtures_class.setUpTestData.__func__)
    post = fixtures_class.post
    url = fixtures_class.url
    finances = fixtures_class.finances
    operating = fixtures_class.operating
    generate = fixtures_class.generate
    supply = fixtures_class.supply

    def setUp(self):
        base.LedgerReports.setUp(self)
        salt = '3'*40
        index = dict(salt=salt,sha256='4'*64,rows={
            ledger_layout.tag(salt,'401' if n==90 else f'code-{n}'):[n,''] for n in range(3,169)})
        self.reference = ledger_layout.register(self.case,report_ledger.company_key(base.oauth.options()),index)
        self.read = self.snapshot()
        self.sheet = self.url('accounts').replace('/generate/','/sales-sheet/')
        self.action = self.url('accounts').replace('/generate/','/sales-review/')
        self.pin = self.preview()['pin']

    def snapshot(self, complete=True, changed=False):
        data = base.sample('company')
        data['complete'] = complete
        data['sales'] = rows().reconcile({'401':{'type':'Income'}},{'401':['-1000.00']},date(2026,1,31))
        if changed:
            data['sales'][0]['ref']='7'*32
        return ReportLedgerReading.objects.create(case=self.case,actor=self.lead,period='2026-01',
            lane='company',grant=self.tag,payload=data,
            fingerprint=report_ledger.fingerprint(self.case,'2026-01','company',self.tag,data))

    def preview(self,kind='accounts'):
        result = self.client.get(self.url(kind))
        self.assertEqual(result.status_code,200,result.content[:150])
        return result.json()['books']['sales_review']

    def reviewed(self):
        response = self.post(self.sheet,pin=self.pin,descriptions=False)
        self.assertEqual(response.status_code,200,response.content[:140])
        self.assertIn('attachment',response['Content-Disposition'])
        self.assertIn('no-store',response['Cache-Control'])
        book = Book(response.content)
        self.assertEqual(list(book.paths),['Sales review'])
        self.assertNotIn('Synthetic',str(book.read('Sales review')))
        template = xml(book.archive.read(book.paths['Sales review']))
        self.assertEqual([x.get('sqref') for x in template.iter(MAIN+'dataValidation')],['G2:G3','H2:H3'])
        self.assertEqual(template.find(MAIN+'autoFilter').get('ref'),'A1:N3')
        lines = report_inputs.read_rows('sales',SimpleUploadedFile('sales.xlsx',response.content),
                                        response.content,headings=ledger_sales.COLUMNS)
        self.assertEqual(lines[1][3:5],['baas','1100.00'])
        self.assertEqual(lines[2][3:5],['baas','-100.00'])
        lines[1][5:8]=['Synthetic One','verification','BaaS']
        lines[2][5:8]=lines[1][5:8]
        lines[1][-2]='Finance-1'
        lines[1][-1]='Private note left in review file'
        return lines

    def confirm(self, lines, **changes):
        file = Layout()
        for n,fields in enumerate(lines,1):
            file.row('Sales review',n,fields,n==1)
        data = dict(pin=self.pin,prior='0',coverage='all-postings-reviewed',note='Checked against usage and delivery',
                    file=SimpleUploadedFile('completed.xlsx',file.render()))
        return self.client.post(self.action,data|changes)

    def test_one_confirmed_sales_file_feeds_both_reports_and_reuses_checked_choices(self):
        self.finances()
        old = ReportInput.objects.get(case=self.case,source='sales')
        self.pin = self.preview()['pin']
        lines = self.reviewed()
        # Split the original charge, retaining the separate debit on the same account.
        lines[1][9]='900.00'
        second = lines[1].copy()
        second[5:8]=['Synthetic Two','inward','Bank']
        second[9]='200.00'
        lines.append(second)
        result=self.confirm(lines,prior=str(old.pk))
        self.assertEqual(result.status_code,201,result.content[:180])
        batch = ReportInput.objects.get(pk=result.json()['id'])
        self.assertEqual([r['posted_amount'] for r in batch.records],['900.00','-100.00','200.00'])
        self.assertFalse(any(r['quantity'] or r['rate'] for r in batch.records))
        self.assertNotIn('Private note',str(batch.records))
        self.assertEqual(batch.records[0]['classification_ref'],'Finance-1')
        self.assertEqual(batch.records[1]['journal'],'A2')
        self.assertEqual(batch.records[1]['journal_line'],'1')
        self.assertEqual(self.preview('units')['carried'],2)
        self.assertTrue(self.preview()['accepted'])
        self.assertEqual(self.confirm(lines,prior=str(old.pk)).status_code,409)
        for kind, key in [('accounts','revenue'),('units','X4')]:
            proposal=self.generate(kind)
            self.assertEqual(next(f['amount'] for f in proposal['figures'] if f['key']==key),'1000.00')
            self.assertFalse([c for c in proposal['checks'] if not c['passed']])
        row=reports.active(self.case,'2026-01')['accounts']
        self.assertEqual(row.result['daily_sales']['2026-01-02']['Bank'],'200.00')
        self.assertEqual(row.result['daily_sales']['2026-01-03']['BaaS'],'-100.00')
        self.assertEqual(row.result['ledger_sources']['sales']['reading'],self.read.pk)
        self.assertEqual(Audit.objects.filter(case=self.case,action='finance.sales_sheet_downloaded').count(),1)
        self.snapshot(changed=True)
        status=self.preview()
        self.assertFalse(status['accepted'])
        self.assertEqual(status['carried'],1)
        self.assertTrue(generation.outdated(row))

    def test_missing_forged_out_of_period_unbalanced_and_repeated_rows_fail_closed(self):
        lines = self.reviewed()
        for col,value in [(0,'X'),(1,'2'),(2,'2026-01-04'),(3,'maintenance'),(4,'23.00'),(5,''),
                          (6,'missing'),(7,'other'),(8,'2026-02-01'),(9,'1099.99'),(9,'-1100'),(11,'unknown')]:
            edited = [r.copy() for r in lines]
            edited[1][col]=value
            self.assertEqual(self.confirm(edited).status_code,422,(col,value))
        for changed in [lines[:2],lines+[lines[1]]]:
            self.assertEqual(self.confirm(changed).status_code,422)
        self.assertEqual(self.confirm(lines,note=' ').status_code,422)
        self.assertEqual(self.confirm(lines,coverage='unchecked').status_code,422)
        self.assertFalse(ReportInput.objects.filter(case=self.case).exists())

    def test_only_the_complete_reviewed_posting_inventory_supports_zeros(self):
        from apps.finance.ledger_schedules import complete_inventory
        response = self.confirm(self.reviewed())
        self.assertEqual(response.status_code, 201)
        link = ReportInput.objects.get(pk=response.json()['id']).ledger_source
        self.assertTrue(complete_inventory(link, 'sales'))
        last = link.selection.pop()
        self.assertFalse(complete_inventory(link, 'sales'))
        link.selection.append(dict(last, code='it'))
        self.assertFalse(complete_inventory(link, 'sales'))
        link.selection[-1] = last
        link.reading.payload['complete'] = False
        self.assertFalse(complete_inventory(link, 'sales'))

    def test_lead_only_old_read_open_period_and_lost_grant(self):
        lines = self.reviewed()
        self.client.force_login(self.member)
        self.assertNotIn('books',self.client.get(self.url('accounts')).json())
        self.assertEqual(self.post(self.sheet,pin=self.pin,descriptions=False).status_code,403)
        self.assertEqual(self.confirm(lines).status_code,403)
        self.client.force_login(self.lead)
        self.snapshot(complete=False)
        self.assertEqual(self.confirm(lines).status_code,409)
        self.pin = self.preview()['pin']
        self.assertEqual(self.confirm(self.reviewed()).status_code,422)
        self.consent.status='disconnected'
        self.consent.save(update_fields=['status'])
        self.assertNotEqual(self.post(self.sheet,pin=self.pin,descriptions=False).status_code,200)
        self.assertFalse(ReportInput.objects.filter(case=self.case).exists())

    def approved_report(self):
        self.finances()
        origin=self.generate('accounts')
        path=self.base+'/edition/'+str(origin['id'])
        response=self.post(path,pin=origin['pin'],action='submitted',note='Full register checked')
        self.assertEqual(response.status_code,200,response.content[:160])
        result=self.post(path,pin=response.json()['pin'],action='approved',note='Closing version')
        self.assertEqual(result.status_code,200,result.content[:160])
        return origin,path

    def test_recheck_uses_signed_edition_while_new_sales_need_a_separate_draft(self):
        from apps.finance import preparation
        from apps.finance.report_models import ReportAction, ReportEdition
        origin,path=self.approved_report()
        prior=str(origin['id'])
        url=self.url('accounts')
        request=url.replace('/generate/','/coordinate/')
        signed=self.client.get(path+'/file').content
        self.assertEqual(self.client.get(url).json()['corrects'],prior)
        self.assertEqual(self.post(request).json()['edition'],origin['id'])
        self.assertEqual(self.post(request,corrects=prior).status_code,422)
        self.assertEqual(self.post(request,corrects=str(origin['id']+1)).status_code,409)
        self.client.force_login(self.member)
        self.assertNotIn('corrects',self.client.get(url).json())
        self.assertEqual(self.post(request,corrects=prior).status_code,403)
        self.client.force_login(self.lead)
        first=self.post(request,refresh_books=True,corrects=prior)
        self.assertEqual(first.json()['state'],'queued')
        self.assertEqual(self.post(request,refresh_books=True,corrects=prior).json(),first.json())
        claimed,expired=preparation.claim()
        self.assertFalse(expired)
        self.assertEqual(self.post(request,corrects=prior).status_code,409)
        # A new controlled test reading arrives during the refresh. Completing
        # the read cannot itself generate a report or repeat a paid review.
        self.snapshot(changed=True)
        preparation.finish_recheck(claimed)
        self.assertEqual(self.client.get(request).json()['state'],'approved')
        self.assertEqual(ReportEdition.objects.count(),1)
        self.assertEqual(self.client.get(path+'/file').content,signed)
        self.pin=self.preview()['pin']
        entries=self.reviewed()
        previous=str(ReportInput.objects.get(source='sales').pk)
        self.assertEqual(self.confirm(entries,prior=previous).status_code,422)
        self.assertEqual(self.confirm(entries,prior=previous,corrects=str(origin['id']+1)).status_code,409)
        response=self.confirm(entries,prior=previous,corrects=prior)
        self.assertEqual(response.status_code,201,response.content[:180])
        self.assertEqual(self.client.get(request).json()['state'],'approved')
        self.assertEqual(self.post(request,corrects=prior).json()['state'],'queued')
        self.assertTrue(preparation.process())
        draft=self.client.get(request).json()
        self.assertEqual(draft['state'],'draft',draft)
        self.assertNotEqual(draft['edition'],origin['id'])
        new_path=self.base+'/edition/'+str(draft['edition'])
        row=self.client.get(new_path).json()
        self.assertEqual(row['version'],2)
        self.assertNotIn('approved',row['allowed'])
        self.assertIn('submitted',row['allowed'])
        self.assertEqual(self.post(request,corrects=prior).status_code,409)
        self.assertEqual(self.client.get(path+'/file').content,signed)
        self.assertEqual(self.client.get(path).json()['state'],'approved')
        self.assertEqual(ReportAction.objects.filter(action='approved').count(),1)
        self.assertEqual(Audit.objects.filter(action='finance.preparation_correction_drafted').count(),1)

    def test_account_replacements_use_the_same_approval_guard(self):
        origin,path=self.approved_report()
        endpoint,body=base.LedgerReports.choices(self,'accounts','costs')
        self.assertEqual(self.post(endpoint,**body).status_code,422)
        wrong=str(origin['id']+1)
        self.assertEqual(self.post(endpoint,corrects=wrong,**body).status_code,409)
        saved=self.post(endpoint,corrects=str(origin['id']),**body)
        self.assertEqual(saved.status_code,201,saved.content[:220])
        self.assertEqual(saved.json()['version'],2)
        self.assertEqual(self.client.get(path).json()['state'],'approved')

    def test_only_current_authority_can_finish_a_signed_recheck(self):
        from apps.finance import preparation
        from django.core.exceptions import PermissionDenied
        origin,path=self.approved_report()
        request=self.url('accounts').replace('/generate/','/coordinate/')
        self.assertEqual(self.post(request,corrects=str(origin['id']),refresh_books=True).status_code,200)
        claimed,_=preparation.claim()
        self.lead.is_active=False
        self.lead.save(update_fields=['is_active'])
        with self.assertRaises(PermissionDenied):
            preparation.finish_recheck(claimed)
        self.assertFalse(Audit.objects.filter(action='finance.preparation_correction_checked').exists())

    def test_changed_activity_does_not_override_the_share_checked_by_finance(self):
        lines = self.reviewed()
        lines[1][10]='NOT-IN-REGISTER'
        self.assertEqual(self.confirm(lines).status_code,201)
        run=generation.Run(self.case,'2026-01','accounts',self.lead).calculate()
        self.assertTrue(run.missing['sales'])
        self.assertIsNone(run.posted_comparison['baas'])

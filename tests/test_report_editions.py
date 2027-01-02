"""Only bucket I/O is replaced. Exercise admission, API, DB, calculator and Assistant together."""
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.agents import assistant
from apps.agents.assistant_models import AssistantConversation
from apps.core.models import Case
from apps.finance.report_books import Book, MAIN, REL
from apps.finance.report_calculations import calculate
from apps.finance.report_models import ReportEdition
from apps.identity import intake, staff, teams
from apps.identity.models import Grant
from tests.helpers import rev


def workbook(kind, changes=None):
    if kind=='accounts':
        pl = {'A5':"N'000",'A9':'Core Business Revenue','A27':'Profit before tax','H5':'30 April 2026'}
        for c in 'HE':
            pl.update({c+str(n):v for n,v in {7:105,9:100,10:-30,12:70,13:0,14:5,15:75,17:0,18:75,20:-20,
                       21:-5,22:-10,23:-35,25:0,27:40,28:0,29:40}.items()})
        sheets={'Income statement':pl,'Notes 1-4':{'G9':100},'Trial Balance':{'J90':-100000},
                'INCOME LINE':{'B3':'KYC','AQ2':"APR'26",'AQ3':100000,'AQ15':100000},
                'BalanceSheet':{'C16':123,'C35':123,'C29':40},'Statement of Cashflows':{'C45':10,'C51':10}}
    elif kind=='units':
        unit={'B2':'BAAS','G2':'IT Services','L2':'SAAS','Q2':'Bank','X3':'TOTAL APR 2026','A4':'REVENUE','X13':5000,'X14':40000}
        for c in 'EJOTX':
            if c!='X':
                unit[c+'3']='APR 2026'
            unit.update({c+str(i): v*(4 if c=='X' else 1) for i,v in enumerate([25000,7500,17500,5000,12500,1000,1000,1750,8750],4)})
        sheets={'Income stat':unit,'staff':{'F1':'Team','E1':'department','F2':'Restricted team','A2':'Restricted person'}}
    elif kind=='receivables':
        gl={'A1':'Transaction date','D3':0}
        for r in range(4,221):
            gl.update({'A'+str(r):'30/06/2026','C'+str(r):1,'D'+str(r):r-3})
        sheets={'SUMMARY':{'A168':'Total receivables schedule','A167':"API invoice JUN'26",
                 **{'B'+str(r):0 for r in range(132,167)},'B167':217,'B168':217},'GL':gl}
    else:
        grid={'A15':'TOTAL INFLOW','A33':'TOTAL OUTFLOW','A35':'BALANCE','L24':50}
        for i,(c,m) in enumerate(zip('BCDEF',['SEP 2026','OCT 2026','NOV 2026','DEC 2026','JAN 2027'])):
            grid.update({c+'1':m,c+'3':100,c+'17':50,c+'15':100,c+'33':50,c+'34':50*(i+1),c+'35':50*(i+2)})
        sheets={'Sheet1':grid}
    for (tab,addr),value in (changes or {}).items():
        sheets[tab][addr]=value
    return build_xlsx(sheets)


def build_xlsx(sheets):
    data=BytesIO()
    with ZipFile(data,'w') as z:
        book=ET.Element(MAIN+'workbook')
        tabs=ET.SubElement(book,MAIN+'sheets')
        links=ET.Element('Relationships')
        for i,(title,entries) in enumerate(sheets.items(),1):
            path='worksheets/sheet'+str(i)+'.xml'
            ET.SubElement(tabs,MAIN+'sheet',{'name':title,REL+'id':str(i)})
            ET.SubElement(links,'Relationship',Id=str(i),Target=path)
            page=ET.Element(MAIN+'worksheet')
            grid=ET.SubElement(page,MAIN+'sheetData')
            rows={}
            for addr,value in entries.items():
                number=addr.lstrip('ABCDEFGHIJKLMNOPQRSTUVWXYZ')
                if number not in rows:
                    rows[number]=ET.SubElement(grid,MAIN+'row',r=number)
                row=rows[number]
                cell=ET.SubElement(row,MAIN+'c',r=addr)
                if isinstance(value,str):
                    cell.set('t','inlineStr')
                    ET.SubElement(ET.SubElement(cell,MAIN+'is'),MAIN+'t').text=value
                elif value is not None:
                    if addr=='H9':
                        ET.SubElement(cell,MAIN+'f').text="'Notes 1-4'!G9"
                    ET.SubElement(cell,MAIN+'v').text=str(value)
            z.writestr('xl/'+path,ET.tostring(page))
        z.writestr('xl/workbook.xml',ET.tostring(book))
        z.writestr('xl/_rels/workbook.xml.rels',ET.tostring(links))
    return data.getvalue()


class FormatTests(SimpleTestCase):
    def test_all_four_layouts_and_actual_units(self):
        for kind,period,key,expected in [('accounts','2026-04','profit','40000.00'),('units','2026-04','X14','40000.00'),
                ('receivables','2026-06','ledger','217.00'),('forecast','2026-09','F35','300.00')]:
            with self.subTest(kind=kind):
                rows=calculate(workbook(kind),kind,period)['figures']
                self.assertEqual(next(r['amount'] for r in rows if r['key']==key),expected)

    def test_wrong_period_or_later_receipt_fails_closed(self):
        for kind,period,changes in [('accounts','2026-05',{}),('units','2026-01',{}),('forecast','2026-04',{}),
                                    ('units','2027-04',{}),('forecast','2027-09',{}),
                                    ('units','2026-04',{('Income stat','J3'):'APR'}),
                                    ('forecast','2026-09',{('Sheet1','F1'):'JAN 2026'}),
                                    ('forecast','2026-09',{('Sheet1','B1'):'SEP'}),
                                    ('receivables','2026-06',{('GL','A220'):'01/07/2026'})]:
            with self.assertRaises(ValidationError):
                calculate(workbook(kind,changes),kind,period)

    def test_cumulative_earnings_are_after_tax(self):
        for earnings, difference in [(35,'0.00'),(40,'5000.00')]:
            rows = calculate(workbook('accounts',{('Income statement','E28'):-5,
                ('Income statement','E29'):35,('BalanceSheet','C29'):earnings}),'accounts','2026-04')
            check = next(c for c in rows['checks'] if c['label']=='Cumulative profit comparison')
            self.assertEqual(check['difference'],difference)
            self.assertEqual(check['passed'],earnings==35)

    def test_missing_outputs_are_generated_only_from_complete_evidence(self):
        from apps.finance.report_export import build
        for kind,period,sheet,addr,target in [('accounts','2026-04','Income statement','H27',40),
                ('units','2026-04','Income stat','X14',40000),('forecast','2026-09','Sheet1','D35',200),
                ('receivables','2026-06','SUMMARY','B168',217)]:
            with self.subTest(kind=kind):
                buf=workbook(kind,{(sheet,addr):None})
                run=calculate(buf,kind,period)
                self.assertTrue(any(f['basis']=='generated' for f in run['figures']))
                for f in run['figures']:
                    f['support']=''
                out=build(buf,dict(run,period=period,version=1,state='draft',sha256='fixture'))
                self.assertEqual(Book(out).value(sheet,addr),target)
                self.assertIsNone(Book(buf).value(sheet,addr))
        run=calculate(workbook('accounts',{('Income statement','H27'):None,
                      ('Income statement','H25'):None}),'accounts','2026-04')
        self.assertNotIn('H27',run['generated'].get('Income statement',{}))

    def test_roster_is_never_a_payroll_source_and_undated_usage_is_separate(self):
        rows=calculate(workbook('units'),'units','2026-04')
        self.assertIn('No pay amounts',str(rows['figures']))
        self.assertNotIn('Restricted person',str(rows))
        self.assertNotIn('Restricted team',str(rows))
        due={'SUMMARY':{'A168':'total receivables','A167':"Jun'26",'B167':217,'B168':217},
             'GL':{'A1':'transaction date','D3':0},
             'Invoice Report':{'D1':'Calls','E1':'COST PER API','H1':'Gross','D2':2,'E2':3,'F2':6,'G2':1,
                               'H2':7,'F130':6,'G130':1,'H130':7,'D141':9},
             'BAAS ':{'IH1':'DUE TILL DATE','IH253':10}}
        for r in range(4,221):
            due['GL'].update({'A'+str(r):'01/06/2026','C'+str(r):1,'D'+str(r):r-3})
        for r in range(132,167):
            due['SUMMARY']['B'+str(r)]=0
        view=calculate(build_xlsx(due),'receivables','2026-06')
        data={f['key']:f for f in view['figures']}
        self.assertEqual(data['invoice_gross']['amount'],'7.00')
        self.assertIn('1 later call',data['invoice_net']['gap'])
        self.assertEqual(data['outstanding']['amount'],'217.00')
        self.assertEqual(view['checks'][-2]['difference'],'0.00')
        self.assertTrue(any(c['difference']=='-10.00' for c in view['checks']))

    def test_export_excludes_roster_unreviewed_cells_and_shared_strings(self):
        from apps.finance.report_export import build, verified_copy
        from hashlib import sha256
        raw = workbook('units',{('Income stat','Z99'):'Restricted note',('Income stat','Z98'):987654321})
        stream = BytesIO(raw)
        with ZipFile(stream,'a') as package:
            package.writestr('xl/sharedStrings.xml',
                '<sst xmlns="'+MAIN[1:-1]+'"><si><t>Restricted shared string</t></si></sst>')
        raw = stream.getvalue()
        result = calculate(raw,'units','2026-04')
        for f in result['figures']:
            f['support']=''
        data = build(raw,dict(result,period='2026-04',version=1,state='draft',sha256='fixture'))
        book = Book(data)
        self.assertEqual(list(book.paths),['Income stat','Finance review'])
        self.assertEqual(book.value('Income stat','X14'),40000)
        with ZipFile(BytesIO(data)) as package:
            self.assertNotIn('xl/sharedStrings.xml',package.namelist())
            for path in package.namelist():
                self.assertNotIn(b'Restricted',package.read(path))
                self.assertNotIn(b'987654321',package.read(path))
        with patch('apps.finance.report_export.case_uploads.read',return_value=raw):
            with self.assertRaises(ValidationError):
                verified_copy(dict(size=len(raw),sha256=sha256(raw).hexdigest()))

    def test_broken_zip(self):
        with self.assertRaises(ValidationError):
            calculate(b'not a workbook','accounts','2026-04')

    def test_blank_is_not_zero_and_check_cannot_pass(self):
        rows=calculate(workbook('forecast',{('Sheet1','C17'):'s',('Sheet1','B35'):0}),'forecast','2026-09')
        self.assertTrue(any(f['key']=='C17' and f['amount'] is None for f in rows['figures']))
        self.assertTrue(any(not c['passed'] for c in rows['checks']))


class ReportFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.case=Case.objects.create(title='Reports',kind='project',tenant='test-report',synthetic=True)
        cls.admin=get_user_model().objects.create_user('finance-report-admin')
        root=get_user_model().objects.create_superuser('finance-report-test-root')
        actions=['case.read','evidence.add','action.manage','action.own','action.work']
        cfg={'format':'psl.tenant-access/v3','create_cases':True,'manage_access':True,'kinds':['project'],
            'allowed_actions':actions,'initial_actions':actions,'classification':'synthetic',
            'staff_lifecycle':{'invite_minutes':30,'allow_invite':True,'allow_deactivation':True,
                               'allow_profile_edit':True,'allow_roster':True}}
        intake.provision(root,cls.admin,cls.case.tenant,cfg,timezone.now()+timedelta(days=1),True,'Test admission')
        Grant.objects.bulk_create([Grant(user=cls.admin,case=cls.case,action=a) for a in actions])
        team=teams.create_team(cls.admin,cls.case.pk,'finance-lead','Finance')
        def invite(owner,name,role,mode,team_id=None):
            _,token=staff.invite_person(owner,cls.case.pk,name,name,name+'@example.test',rev(cls.case),
                                          role=role,mode=mode,team_id=team_id)
            return staff.accept(token,'SyntheticTestFinanceAccount-23!')
        cls.lead=invite(cls.admin,'test-finance-head','finance-lead','lead',team.pk)
        cls.member=invite(cls.lead,'test-finance-member','finance-lead','member',team.pk)
        cls.ceo=invite(cls.admin,'test-finance-ceo','ceo','standalone')
        cls.cto=invite(cls.admin,'test-finance-cto','cto','standalone')
        cls.base=f'/api/v1/finance/reports/{cls.case.pk}'

    def setUp(self):
        self.client.force_login(self.member)
        bucket={}
        for target,operation in [('put',lambda k,v:bucket.update({k:v})),('read',lambda r:bucket[r.key])]:
            stub=patch('adapters.case_uploads.'+target,side_effect=operation)
            stub.start()
            self.addCleanup(stub.stop)

    def post(self,url,**body):
        return self.client.post(url,body,content_type='application/json')

    def prepare(self,kind='accounts',period='2026-04',prior=0,changes=None,raw=None):
        response=self.client.post(self.base+'/month/'+period,{'kind':kind,'prior':str(prior),
            'file':SimpleUploadedFile('report.xlsx',workbook(kind,changes) if raw is None else raw)})
        self.assertEqual(response.status_code,201,response.content[:350])
        return response.json()

    def test_start_work_gates_do_not_relabel_or_hide_live_lines(self):
        for actor,expected in [(self.member,4),(self.lead,4),(self.ceo,0),(self.cto,0)]:
            self.client.force_login(actor)
            catalogue=self.client.get('/api/v1/lines').json()
            self.assertEqual(len(catalogue['report_lines']),expected)
            if expected:
                # The invoice line still requires its own project actions.
                keys = [row['key'] for row in catalogue['items']]
                if actor==self.lead:
                    self.assertIn('pmo-finance/v1',keys)
                else:
                    self.assertNotIn('pmo-finance/v1',keys)
                self.assertEqual({row['kind'] for row in catalogue['report_lines']},
                                 {'accounts','units','receivables','forecast'})

    def test_duplicate_upload_trace_and_chat(self):
        # Rebuilding the XLSX can change its ZIP timestamps and therefore its digest.
        raw=workbook('accounts')
        report=self.prepare(raw=raw)
        self.assertEqual(self.prepare(raw=raw)['id'],report['id'])
        self.assertEqual(ReportEdition.objects.count(),1)
        url=self.base+'/edition/'+str(report['id'])
        self.assertIn('Notes 1-4',self.post(url+'/explain',question='Where from?',key='revenue').json()['answer'])
        conversation=AssistantConversation.objects.create(case=self.case,actor=self.member,persona='chidi')
        turn=assistant.reserve(self.member,conversation.pk,uuid4(),'Can you verify April verification revenue?')
        self.assertIn('100,000.00',turn.answer)
        self.assertIn('Billable verification',turn.answer)
        self.assertEqual(turn.sources,assistant.turn_context(turn)[0])
        self.prepare('units')
        self.assertNotEqual(turn.sources,assistant.turn_context(turn)[0])

    def test_independent_review_and_source_access(self):
        view=self.prepare('forecast','2026-09')
        url=self.base+'/edition/'+str(view['id'])
        self.assertEqual(view['pending'],0)
        response=self.post(url,pin=view['pin'],action='submitted',note='Cash checked')
        self.assertEqual(response.status_code,200,response.content[:240])
        self.assertEqual(self.post(url,pin=view['pin'],action='approved',note='Self').status_code,403)
        self.client.force_login(self.lead)
        self.assertEqual(self.post(url,pin=view['pin'],action='approved',note='Reviewed').json()['state'],'approved')
        self.assertEqual(self.post(url,pin=view['pin'],action='returned',note='Late').status_code,403)
        self.client.force_login(self.member)
        replacement = workbook('forecast', {('Sheet1','L24'): 51})
        reply = self.client.post(self.base+'/month/2026-09', dict(kind='forecast', prior=str(view['id']),
                                 file=SimpleUploadedFile('replacement.xlsx', replacement)))
        self.assertEqual(reply.status_code, 403, reply.content[:300])
        self.assertEqual(ReportEdition.objects.get().pk, view['id'])
        for actor in [self.ceo,self.cto,self.admin]:
            self.client.force_login(actor)
            self.assertEqual(self.client.get(url+'/file').status_code,404)
            self.assertEqual(self.client.get(url).status_code,404)

    def test_all_private_exports_reopen_without_formulas(self):
        for kind,period in [('accounts','2026-04'),('units','2026-04'),('receivables','2026-06'),('forecast','2026-09')]:
            view=self.prepare(kind,period)
            data=self.client.get(self.base+'/edition/'+str(view['id'])+'/file')
            self.assertEqual(data.status_code,200,data.content[:90])
            parsed=Book(data.content)
            expected = list(dict.fromkeys(f['source'].rsplit('!',1)[0] for f in view['figures']))
            self.assertEqual(list(parsed.paths),expected+['Finance review'])
            if kind=='accounts':
                self.assertEqual(parsed.read('Income statement')['H9'],(100,''))

    def test_uploaded_reconciliation_names_do_not_grant_access_to_supporting_cells(self):
        source = Book(workbook('receivables'))
        sheets = {name:{addr:value for addr,(value,_) in source.read(name).items()} for name in source.paths}
        sheets['GL']['H4'] = 'Restricted ledger note'
        for name in ('Book comparison', 'Open invoices', 'Source bills', 'Source settlements'):
            sheets[name] = {'A1':'Restricted evidence'}
        view = self.prepare('receivables','2026-06',raw=build_xlsx(sheets))
        export = self.client.get(self.base+'/edition/'+str(view['id'])+'/file')
        self.assertEqual(export.status_code, 200)
        book = Book(export.content)
        self.assertEqual(set(book.paths), {'GL', 'SUMMARY', 'Finance review'})
        self.assertEqual(book.value('GL', 'D220'), 217)
        self.assertIsNone(book.value('GL', 'H4'))
        for path in book.archive.namelist():
            self.assertNotIn(b'Restricted', book.archive.read(path))

    def test_new_evidence_invalidates_old_decision_and_returns(self):
        row=self.prepare()
        url=self.base+'/edition/'+str(row['id'])
        self.assertEqual(self.post(url,pin=row['pin'],action='submitted',note='Investigate').status_code,200)
        self.prepare('units',changes={('Income stat','X4'):110000})
        self.client.force_login(self.lead)
        view=self.client.get(url).json()
        # the accounts' own records did not change: the comparison with the units report is live, and approval is still held
        self.assertFalse(view['stale'])
        self.assertFalse(next(c for c in view['checks'] if c['label']=='Unit revenue less company sales')['passed'])
        self.assertNotIn('approved',view['allowed'])
        self.assertEqual(self.post(url,pin=row['pin'],action='approved',note='Old').status_code,409)
        self.assertEqual(self.post(url,pin=view['pin'],action='approved',note='Differs').status_code,422)
        self.assertEqual(self.post(url,pin=view['pin'],action='returned',note='Fix').status_code,200)
        self.client.force_login(self.member)
        self.assertEqual(self.prepare(prior=row['id'])['version'],2)

    def test_role_gates_and_accepted_fees_are_never_added_to_recorded_sales(self):
        tracker=f'/api/v1/finance/revenue/{self.case.pk}/2026-04-09'
        activity=self.base+'/activity'
        values=dict(day='2026-04-09',unit='BaaS',service='Verification',customer='Sample',reference='ref-1',
                    evidence='Example rate sheet',quantity='100',rate='1.25')
        item=self.post(activity,**values).json()
        self.assertEqual(item['amount'],'125.00')
        self.assertEqual(self.post(activity,**values).json()['id'],item['id'])
        url=activity+'/'+str(item['id'])
        self.assertEqual(self.post(url,accept=True,reason='Self').status_code,404)
        self.assertEqual(self.client.get(tracker).status_code,404)
        self.client.force_login(self.lead)
        self.assertEqual(self.post(url,accept=True,reason='Rate confirmed').status_code,200)
        self.assertEqual(self.client.get(tracker).status_code,404)
        row=self.prepare()
        self.assertEqual(row['activity'],'125.00')
        self.assertEqual(next(f['amount'] for f in row['figures'] if f['key']=='revenue'),'100000.00')
        for user in [self.ceo,self.admin]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(tracker).json()['accepted'],'125.00')
        self.client.force_login(self.cto)
        self.assertEqual(self.client.get(tracker).status_code,404)
        self.client.logout()
        self.assertEqual(self.client.get(tracker).status_code,401)

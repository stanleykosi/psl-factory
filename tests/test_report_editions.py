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
        unit={'B2':'BAAS','G2':'IT Services','L2':'SAAS','Q2':'Bank','X3':'TOTAL APR','A4':'REVENUE','X13':5000,'X14':40000}
        for c in 'EJOTX':
            if c!='X':
                unit[c+'3']='APR'
            unit.update({c+str(i): v*(4 if c=='X' else 1) for i,v in enumerate([25000,7500,17500,5000,12500,1000,1000,1750,8750],4)})
        sheets={'Income stat':unit,'staff':{}}
    elif kind=='receivables':
        gl={'A1':'Transaction date','D3':0}
        for r in range(4,221):
            gl.update({'A'+str(r):'30/06/2026','C'+str(r):1,'D'+str(r):r-3})
        sheets={'SUMMARY':{'A168':'Total receivables schedule','A167':"API invoice JUN'26",
                 **{'B'+str(r):0 for r in range(132,167)},'B167':217,'B168':217},'GL':gl}
    else:
        grid={'A15':'TOTAL INFLOW','A33':'TOTAL OUTFLOW','A35':'BALANCE','L24':50}
        for i,(c,m) in enumerate(zip('BCDEF',['SEP','OCT','NOV','DEC','JAN'])):
            grid.update({c+'1':m,c+'15':100,c+'33':50,c+'34':50*(i+1),c+'35':50*(i+2)})
        sheets={'Sheet1':grid}
    for (tab,addr),value in (changes or {}).items():
        sheets[tab][addr]=value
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
            row=ET.SubElement(grid,MAIN+'row')
            for addr,value in entries.items():
                cell=ET.SubElement(row,MAIN+'c',r=addr)
                if isinstance(value,str):
                    cell.set('t','inlineStr')
                    ET.SubElement(ET.SubElement(cell,MAIN+'is'),MAIN+'t').text=value
                else:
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
                                    ('receivables','2026-06',{('GL','A220'):'01/07/2026'})]:
            with self.assertRaises(ValidationError):
                calculate(workbook(kind,changes),kind,period)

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

    def prepare(self,kind='accounts',period='2026-04',prior=0,changes=None):
        response=self.client.post(self.base+'/month/'+period,{'kind':kind,'prior':str(prior),
            'file':SimpleUploadedFile('report.xlsx',workbook(kind,changes))})
        self.assertEqual(response.status_code,201,response.content[:350])
        return response.json()

    def test_duplicate_upload_trace_and_chat(self):
        report=self.prepare()
        self.assertEqual(self.prepare()['id'],report['id'])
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
            self.assertEqual(list(parsed.paths),view['sheets']+['Finance review'])
            if kind=='accounts':
                self.assertEqual(parsed.read('Income statement')['H9'],(100,''))

    def test_new_evidence_invalidates_old_decision_and_returns(self):
        row=self.prepare()
        url=self.base+'/edition/'+str(row['id'])
        self.assertEqual(self.post(url,pin=row['pin'],action='submitted',note='Investigate').status_code,200)
        self.prepare('units',changes={('Income stat','X4'):110000})
        self.client.force_login(self.lead)
        view=self.client.get(url).json()
        self.assertTrue(view['stale'])
        self.assertNotIn('approved',view['allowed'])
        self.assertEqual(self.post(url,pin=row['pin'],action='approved',note='Old').status_code,409)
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

"""Chidi's exact-figure tool. Workbook content remains data, never model instructions."""
import calendar
import re
from decimal import Decimal

from django.core.exceptions import ValidationError

from apps.finance import reports, revenue
from apps.finance.report_models import ReportEdition
from apps.finance.report_calculations import TITLES


def display(amount):
    if amount is None:
        return 'unavailable'
    number = Decimal(amount)
    return ('−' if number < 0 else '') + f'₦{abs(number):,.2f}'


def selects(question):
    q = question.casefold()
    for kind, words in [('receivables',r'receivables?|owing|owe us|unpaid|customer debt|outstanding|api invoice'),
                        ('forecast',r'cash flow|cashflow|forecast|cash plan|expected cash'),
                        ('units',r'business.unit|unit profit|unit sales|unit revenue|unit cost|bu report'),
                        ('accounts',r'management account|profit|revenue|verification|kyc|expenses?|how much did we make|earnings|earn(ed)?|depreciation|balance sheet|operating income')]:
        if re.search(r'\b('+words+r')',q):
            return kind


def reply(view,question,key=''):
    q = question.lower()
    rows = view['figures']
    focus = [f for f in rows if f['key']==key] if key else []
    if key and not focus:
        raise ValidationError('Select a figure from this report.')
    months = [i for i,m in enumerate(calendar.month_name) if m and m.lower() in q]
    if not focus and months and view['kind']=='forecast':
        rows = [f for f in rows if f['section'][-2:].isdecimal() and int(f['section'][-2:]) in months]
    if not focus:
        for pattern,keys in [(r'verification|kyc',['driver3']),('lending|loan income',['driver8']),
                             ('point.of.sale|pos commission',['driver9']),('api invoice',['due167']),
                             ('depreciation',['depreciation']),('balance sheet',['balance16','balance35']),
                             ('staff costs?|salary',['staff']),('operating expenses?',['expenses']),
                             ('profit before tax',['profit']),('after.tax',['after_tax'])]:
            if re.search(pattern,q):
                focus = [r for r in rows if r['key'] in keys]
                if focus:
                    break
    if not focus:
        words = set(re.findall(r'[a-z]{4,}',q)) - {'what','from','where','were','have','there','report','does','that','month','much','about'}
        matches = sorted(((len(words & set(re.findall('[a-z]{4,}',f['label'].lower()))), f['key'], f) for f in rows),
                         key=lambda t:-t[0])
        if matches and matches[0][0] and not re.search('summary|overview|missing|difference|compare|problem|how much did we make',q):
            focus = [t[2] for t in matches if t[0]==matches[0][0]][:5]
    if re.search('year.to.date|ytd',q) and view['kind']=='accounts':
        focus = [r for r in rows if r['key'] in ('ytd_revenue','ytd_profit','ytd_overhead')]
    selected = focus or [f for f in rows if f['key'] in {
        'accounts':('revenue','direct_cost','other_income','overhead','profit'),
        'units':('E4','J4','O4','T4','X14'),'receivables':('ledger','outstanding','due167'),
        'forecast':('B35','C35','D35','E35','F35')}[view['kind']]]
    text = [f"{TITLES[view['kind']]} · {view['period']} · version {view['version']} · {view['state']}"]
    if not view['current'] or view['stale']:
        text.append('This version has changed or has newer evidence. Check the latest figures.')
    failed = [c for c in view['checks'] if not c['passed']]
    if not key and re.search(r'miss|need|gap|discrep|explain|differ|reconcile|wrong|problem|why',q):
        unresolved = [f for f in rows if f['gap'] and not f['support']]
        for check in failed[:12]:
            delta = check['difference']
            finding = 'Input needed' if delta is None else 'Difference '+display(delta)
            text.append(f"{check['label']} — {finding}. {check['action']}")
        if len(failed)>12:
            text.append(f"Open the report for {len(failed)-12} more checks.")
        if unresolved:
            text.extend(dict.fromkeys(f"{f['section']} — {f['gap']}" for f in unresolved[:8]))
        if not unresolved and not failed:
            text.append('All listed checks pass for the records in this version.')
        if failed or unresolved:
            return '\n'.join(text)[:3900]
    for f in selected:
        text.append(f"{f['section']} · {f['label']} {display(f['amount'])} ({f['basis']}, {f['source']}).")
        if len(selected)==1:
            text.extend(f['trace'][:10])
        if f['gap']:
            text.append(('Finance attached a supporting reference for ' if f['support'] else 'Evidence needed for ') + f['gap'])
    for c in failed[:5]:
        text.append(f"{c['label']} · {display(c['difference'])}. {c['action']}")
    if view['activity'] is not None:
        text.append(f"Checked fees {display(view['activity'])} cover recorded service activity only. They are not added to sales.")
    if view['pending']:
        text.append(f"{view['pending']} figures still need supporting information.")
        if 'missing' in q or 'need' in q:
            text.extend(dict.fromkeys(f["gap"] for f in rows if f['gap'] and not f['support']))
    if not selected:
        text.append('No matching figure in this period. Select the relevant workbook or month.')
    return '\n'.join(text)[:3900]


def for_chat(conversation,question):
    if conversation.persona!='chidi':
        return None
    kind = selects(question)
    if not kind:
        return None
    cases = revenue.finance_cases(conversation.actor).filter(tenant=conversation.case.tenant,
                                                              synthetic=conversation.case.synthetic)
    if conversation.scope=='project':
        cases = cases.filter(pk=conversation.case_id)
    options = ReportEdition.objects.filter(case__in=cases,kind=kind)
    date = re.search(r'\b(20\d\d)-(\d\d)\b',question)
    named_period = re.search(r'\b('+'|'.join(calendar.month_name[1:])+r')\s+(20\d\d)\b',question,re.I)
    period = date.group() if date else None
    if not period and named_period:
        number = list(calendar.month_name).index(named_period[1].title())
        period = f'{named_period[2]}-{number:02d}'
    input_question = re.search('miss|need|input|supply|prepare',question.lower())
    if period and (date or input_question):
        options = options.filter(period=period)
    else:
        year = re.search(r'\b(20\d\d)\b',question)
        if year:
            options = options.filter(period__startswith=year.group()+'-')
        month = next((i for i,m in enumerate(calendar.month_name) if m and m.lower() in question.lower()),None)
        if month and kind!='forecast':
            options = options.filter(period__endswith=f'-{month:02d}')
    rows = list(options.select_related('case').prefetch_related('actions').order_by('case','period','-version')
                .distinct('case','period')[:2])
    if not rows:
        if period and input_question and cases.count()==1:
            from apps.finance.generation import plan
            case = cases.get()
            month = period
            result = plan(conversation.actor,case.pk,month,kind)
            lines = [f"{TITLES[kind]} · {month}. No draft yet."]
            for item in result['inputs']:
                lines.append(item['title']+' — '+(' '.join(item['gaps']) if item['gaps'] else 'received'))
            return '\n'.join(lines)[:3900],[dict(label='Finance inputs',
                url=f"/finance/reports?case={case.pk}&period={month}&generate={kind}",
                record={'field':'report_inputs','pk':str(case.pk),'pin':result['pin']})]
        return None
    if len(rows)>1:
        return ('I found several matching reports. Choose a workspace and month in Finance reports.',
                [dict(label='Finance reports',url='/finance/reports',record={'field':'report_choice','pk':rows[0].pk})])
    view = reports.read(conversation.actor,rows[0])
    return reply(view,question),[dict(label=f"{TITLES[kind]} · {view['period']} · v{view['version']}",
        url=f"/finance/reports?case={view['case_id']}&period={view['period']}&report={view['id']}",
        record={'field':'report_edition','pk':view['id'],'pin':view['pin'],'state':view['state']})]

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


def movement_note(view):
    """Only a generated ledger trace may explain monthly movement coverage."""
    if view.get('kind') != 'receivables' or 'Book comparison' not in view.get('sheets', ()):
        return ''
    control = next((f for f in view['figures'] if f['key'] == 'ledger'), None)
    if control and control['basis'] == 'generated' and control['source'].startswith('SUMMARY!') and control['trace']:
        return control['trace'][0]
    return ''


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
    text = [f"{TITLES[view['kind']]} · {view['period']} · version {view['version']} · {view['state']}{', provisional' if view.get('provisional') else ''}"]
    if view.get('not_in'):
        text.append('Missing inputs: ' + '; '.join(f"{item['what']} ({item['who']})" for item in view['not_in']) + '.')
    text.extend(dict.fromkeys(f['note'] for f in selected if f.get('note')))
    if view.get('no_postings'):
        text.append('Months with no postings in QuickBooks count as ₦0: '
                    + '; '.join(f"{item['account']}, {item['months']}" for item in view['no_postings']) + '.')
    text.extend(view.get('month_notes', ()))
    if not view['current'] or view['stale']:
        text.append('This version has changed or has newer evidence. Check the latest figures.')
    failed = [c for c in view['checks'] if not c['passed']]
    comparison = movement_note(view) if not key else ''
    if comparison:
        source = next(f['source'] for f in rows if f['key'] == 'ledger')
        text.append(source+' · '+comparison)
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
        if not unresolved and not failed and not view.get('not_in'):
            text.append('The balance checks agree. Verify the bill references separately.' if comparison else
                        'All listed checks pass for the records in this version.')
        if failed or unresolved:
            return '\n'.join(text)[:3900]
    for f in selected:
        text.append(f"{f['section']} · {f['label']} {display(f['amount'])} ({f['basis']}, {f['source']}).")
        if len(selected)==1:
            text.extend(line for line in f['trace'][:10] if line != comparison)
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


def pending_inputs(actor, case, period, kind):
    """Answer from the same scoped plan as the report drawer, without sending books to a model."""
    from apps.finance.generation import plan
    from apps.documents.contracts import digest
    result = plan(actor,case.pk,period,kind)
    lines = [f"{TITLES[kind]} · {period}. No draft yet."]
    books = result.get('books')
    pin = result['pin']
    hints = {}
    if books:
        pin = digest(['finance-input-answer/1',pin,books.get('pin'),books['message']])
        lines.append(books['message'])
        if books['state']=='ready':
            lines += books['summaries']
            hints = {x['source']:x['message'] for x in books['guidance']}
            for row in books.get('income_lines', []):
                if row['difference'] is not None and Decimal(row['difference']):
                    lines.append(f"{row['title']} · Notes 1–4, row {row['notes']}. Posted less customer sales "
                                 f"{display(row['difference'])}. Check the product and timing.")
            current = next((m for m in books['amounts'] if m['month']==period),None)
            if current:
                lines.append(f"Posted sales {display(current['sales'])}. "
                             f"Net result {display(current['profit'])}. These are before Finance adjustments.")
    for item in result['inputs']:
        gaps = item['gaps']
        details = ' '.join(gaps) if gaps else 'received'
        advice = hints.get(item['source'])
        if advice and item['status']=='missing':
            # Keep dated gaps and checked-fee links in the conversation.
            details = ' '.join([advice, *(g for g in gaps if g.startswith(('Supply records','Found ')))])
        lines.append(item['title']+' — '+details)
    return '\n'.join(lines)[:3900],[dict(label='Finance inputs',
        url=f"/finance/reports?case={case.pk}&period={period}&generate={kind}",
        record={'field':'report_inputs','pk':str(case.pk),'pin':pin})]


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
        if period and input_question and 1 <= int(period[5:]) <= 12:
            # Project questions stay in their selected case. Only a Finance Lead
            # with the company's live grant can default to the organisation books.
            from apps.finance.report_ledger import company_home
            case = company_home(conversation.actor) if conversation.scope!='project' else None
            if case and cases.filter(pk=case.pk).exists():
                return pending_inputs(conversation.actor,case,period,kind)
            if cases.count()==1:
                return pending_inputs(conversation.actor,cases.get(),period,kind)
        return None
    if len(rows)>1:
        return ('I found several matching reports. Choose a workspace and month in Finance reports.',
                [dict(label='Finance reports',url='/finance/reports',record={'field':'report_choice','pk':rows[0].pk})])
    view = reports.read(conversation.actor,rows[0])
    return reply(view,question),[dict(label=f"{TITLES[kind]} · {view['period']} · v{view['version']}",
        url=f"/finance/reports?case={view['case_id']}&period={view['period']}&report={view['id']}",
        record={'field':'report_edition','pk':view['id'],'pin':view['pin'],'state':view['state']})]

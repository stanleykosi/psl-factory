"""Bind natural-language requests to the same sources and starts as Start work."""
import re
from datetime import datetime, time, timedelta

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import Q

from apps.core.factory_api import (
    business_units, emergency, engagements, escalations, intake, intake_sources, issues,
    leadership_reports,
)
from apps.core.presentation import workspace_name
from apps.identity.factory_access import PRE_SALE_LINES
from apps.identity.services import require
from apps.pmo import rfp_fresh_intake
from apps.pmo.rfp_models import RFPCase
from apps.workflows import factory, factory_reporting

from .chat_line_tools import (
    ZONE, Unavailable, cases, file_for, invoke, normal, ordinal, parse_day,
)
from .chat_types import Reply, link, metric

INVOICE = 'pmo-finance/v1'
ISSUE = 'pmo-issues/v1'
WEEKLY = 'pmo-weekly-report/v1'
LEADERSHIP = 'pmo-leadership-report/v1'
BID = rfp_fresh_intake.LINE
RELEASE = 'delivery-release/v1'

# A report or a new project has several entry points. Discovery still filters
# these through the same roles and project grants as the ordinary start menu.
PMO_MENUS = {
    'report': ('PMO report', (WEEKLY, LEADERSHIP),
               'Who is the report for? Choose a report and I’ll check its source records.'),
    'project': ('New project', PRE_SALE_LINES,
                'Where are you starting from? I’ll check the source before we open any work.'),
    'overview': ('PMO lines', (),
                 'Here’s what you can start here. Choose a name or number to check the next step.'),
}
PMO_ANSWERS = {
    'engagement/v1': ('engagement', 'direct engagement', 'a new client'),
    'planning/v1': ('planning', 'project plan'),
    WEEKLY: ('weekly report', 'client update', 'the client', 'for the client'),
    LEADERSHIP: ('leadership update', 'management', 'for leadership', 'for management'),
}


def pmo_menu(q):
    if re.fullmatch(r'(?:show|list|explain|describe|browse) (?:me )?(?:all|every)(?: the)? (?:pmo )?'
                    r'(?:lines?|workflows?)(?: and what (?:you|i|we) can do (?:with|on) (?:it|them|each))?', q):
        return 'overview'
    if re.fullmatch(r'(?:(?:i|we) (?:need|want|would like)(?: to)? |can (?:you|we) |please |help me )*'
                    r'(?:(?:generate|produce|create|write|draft|make|prepare|start|run|put together) (?:me )?)?'
                    r'(?:a |the |my |our )?(?:pmo |project |status )?report', q):
        return 'report'
    if re.fullmatch(r'(?:(?:i|we) (?:need|want|would like) to |can (?:you|we) |please |help me )*'
                    r'(?:start|open|launch|create|kick off|set up) (?:a |the |our )?(?:new )?project', q):
        return 'project'
    return ''


# Names are kept short enough to use as the user's next message.
MENU = {
    BID: ('Log a received bid', r'(?:received |incoming |new |log (?:an? )?)?(?:bid|rfp)\b'),
    'commercial/v1': ('Start costing', r'costing|commercial (?:submission|proposal)|cost (?:this|the|a) project'),
    'engagement/v1': ('Log an engagement', r'engagement|onboard (?:a )?client'),
    'planning/v1': ('Start planning', r'planning|project plan|plan (?:a|this|the) project'),
    'pmo-minutes/v1': ('Draft meeting minutes', r'minutes|meeting notes|minutes of meeting'),
    'pmo-escalation/v1': ('Raise an escalation', r'escalat(?:ion|e|ing)'),
    ISSUE: ('Log an issue', r'issues?|bugs?|defect|follow up'),
    'pmo-change/v1': ('Request a change', r'change request|(?:a |scope )?change|(?:add|update|modify) (?:a |an |the )?module'),
    'pmo-emergency/v1': ('Log an emergency fix', r'emergency|urgent (?:production )?fix|production incident|hotfix'),
    WEEKLY: ('Start a weekly client report', r'weekly (?:client |status |project )?(?:report|update)|client (?:status |weekly )?(?:report|update)|friday report'),
    LEADERSHIP: ('Prepare a leadership report', r'leadership (?:report|update)|tuesday (?:leadership )?(?:update|report)|monthly executive(?: report)?'),
    'delivery-hypercare/v1': ('Start hypercare', r'hypercare|post launch|stability watch'),
    'delivery-go-live/v1': ('Start go-live acceptance', r'go live|launch acceptance'),
    'delivery-handover/v1': ('Hand over to support', r'hand ?over|support handoff|handoff to support'),
    'delivery-archive/v1': ('Archive project records', r'archiv(?:e|ing)'),
    'delivery-closure/v1': ('Start project closure', r'closure|clos(?:e|ing) (?:the |this |a )?project'),
    RELEASE: ('Check release readiness', r'release(?: readiness| checks?)?|delivery readiness'),
    INVOICE: ('Prepare an invoice', r'invoices?|billing|bill(?: a| the| this| customer)?'),
    'finance-ledger/v1': ('Record a ledger source', r'ledger (?:entry|transaction|source|investigation|observation|check|reference)'),
    'finance-ppe/v1': ('Start a fixed asset schedule', r'fixed assets?|asset schedule|ppe'),
    'finance-schedules/v1': ('Prepare an income schedule', r'income (?:detail|schedule)|schedule inventory|inventory schedule'),
    'finance-accounts/v1': ('Start accounting preparation', r'accounting preparation|accounts intake|accounting run'),
    'finance-forecast/v1': ('Start a forecast scenario', r'forecast scenario|cash scenario'),
    'finance-bu/v1': ('Review business unit inputs', r'(?:bu|business unit) (?:inputs|exception|aggregate|events?)'),
}
EFFECTS = {
    INVOICE: 'I’ll open invoice preparation against this billing source. Approval and sending stay separate.',
    ISSUE: 'I’ll record the issue and request its owner follow-up.',
    WEEKLY: 'I’ll gather this project’s records for the weekly update. The client report still needs review.',
    LEADERSHIP: 'I’ll start the leadership report using the selected audience and project coverage.',
    'pmo-change/v1': 'I’ll register the change for assessment. The signed scope stays in force.',
    'pmo-escalation/v1': 'I’ll raise the request for a decision. This step sends no client message.',
    'pmo-emergency/v1': 'I’ll record the incident, request and classification for review. This does not authorise deployment.',
    'pmo-minutes/v1': 'I’ll start minutes from these notes for you to check before they are final.',
    'delivery-closure/v1': 'I’ll open closure checks with the current template, retrospective and PM report, reopening stopped preparation if necessary. This does not close the project or waive debt.',
    'delivery-archive/v1': 'I’ll start or update this project’s archive inventory with its current sources, reopening stopped preparation if necessary. File copies still need separate receipts.',
    'delivery-go-live/v1': 'I’ll start the go-live document from the latest checklist, incident procedure and rollback plan. Acceptance still requires real signatures.',
    RELEASE: 'I’ll open the readiness checks. The release still needs its own evidence and decisions.',
}
GAPS = {
    'packet_id': 'I couldn’t find a current planning packet. Check the engagement registration and Planning handoff.',
    'head_id': 'There’s no current commercial intake. Check the bid and its assigned project manager before costing.',
    'dossier_id': 'This project has no open delivery record. Check the handoff from Planning and the release candidate.',
    'coverage_id': 'There’s no current billing coverage. Finance needs to confirm the agreement, services and dates.',
    'handoff_id': 'I can’t see a completed milestone for billing. PMO needs to record the completion and its Finance handoff.',
    'usage_id': 'There’s no unbilled, accepted usage here. Check the customer batch, pricing and billing coverage.',
    'preparation_id': 'No eligible billing preparation is available. Try the agreed signing amount, a completed milestone or accepted usage.',
    'source_id': 'I don’t see an eligible accounting source. Finance needs to validate an extract for this workspace first.',
    'register_id': 'No current fixed-asset register is available. Add the register before requesting a schedule.',
    'value.scenario_id': 'There’s no current scenario with authorised source records. Check the opening cash and dated expectations.',
}


def catalogue(persona):
    from apps.identity.factory_access import FINANCE_LINES
    if persona not in ('tola', 'chidi'):
        return {}
    return {line: item[0] for line, item in MENU.items()
            if (line in FINANCE_LINES) == (persona == 'chidi') or line == INVOICE}


def project_candidates(conversation, line):
    return intake.start_projects(conversation.actor, line).filter(
        pk__in=cases(conversation).values('pk')).order_by('title', 'pk')


def bid_scope(conversation):
    return rfp_fresh_intake.available(conversation.actor).filter(
        tenant=conversation.case.tenant,
        value__classification='synthetic' if conversation.case.synthetic else 'operational')


def project(flow, line, *, rows=None):
    if rows is None:
        rows = project_candidates(flow.conversation, line)
    prior = flow.state.get('case_id')
    if 'project' in flow.raw and prior:
        prior = None
        flow.state.pop('case_id', None)
        flow.values.clear()
        flow.pins.clear()
        flow.state.pop('attachments', None)
        flow.state.pop('item_id', None)
        flow.state.pop('items', None)
        flow.state.pop('meeting_id', None)
        flow.state.pop('meeting_version', None)
    if prior:
        case = rows.filter(pk=prior).first()
        if not case:
            raise PermissionDenied
    else:
        term = flow.raw.get('project', '')
        if flow.waiting == 'project' and not flow.edited and ordinal(flow.text) is None and normal(flow.text) not in (
                'show more', 'more', 'next', 'next page', 'previous page', 'previous', 'check again'):
            term = flow.text
        if term and len(term) <= 120:
            matched = rows.filter(Q(title__icontains=term) | Q(rfpcase__reference__icontains=term))
            if matched.exists():
                rows = matched
        projects = list(rows[:120])
        bids = dict(RFPCase.objects.filter(case__in=projects).values_list('case_id', 'reference'))
        choices = [(str(c.pk), ' · '.join(filter(None, [workspace_name(c), bids.get(c.pk)])), c.title, bids.get(c.pk))
                   for c in projects]
        if not choices:
            raise PermissionDenied
        flow.state['option_cases'] = [r[0] for r in choices]
        if flow.waiting != 'project' and not term and len(choices) > 1:
            # A named project or bid reference inside a sentence, never the first fuzzy result.
            text = ' ' + normal(getattr(flow, 'billing_request', flow.text)) + ' '
            named = [r for r in choices if any(x and len(normal(x)) >= 3 and ' '+normal(x)+' ' in text for x in r[2:])]
            if len(named) == 1:
                flow.raw['project'] = named[0][1]
        selected = flow.choose('project', 'Project', choices,
                               prompt='Which project should I use? You can give me its name, bid reference or number below.')
        case = next(c for c in projects if str(c.pk) == selected)
        flow.facts.pop()
        flow.state.pop('option_cases', None)
    if line:
        factory.access(flow.actor, case, 'factory.start', line)
    flow.case = case
    flow.state['case_id'] = str(case.pk)
    flow.facts.append(('Project', workspace_name(case)))
    flow.links = [link('Open project', f'/projects/{case.pk}')]
    flow.title += ' · ' + workspace_name(case)


def source_rows(f, field, parent=None):
    return f.read(intake_sources.options, str(f.case.pk),
                  query=dict(line=f.state['line'], field=field, parent_id=parent))['items']


def source(f, field, label, *, parent=None, optional=False):
    rows = source_rows(f, field, parent)
    return f.choose(field.split('.')[-1], label, [(row['id'], row['label']) for row in rows],
                    optional=optional, empty=GAPS.get(field, ''))


def date_input(text):
    return parse_day(text).isoformat()


def invoice(f):
    f.links = [link('Review project billing', f'/projects/{f.case.pk}/money')]
    modes = [('signing', 'Due on signing', 'signing', 'signed agreement', 'signed sow'),
             ('completion', 'Completed milestone', 'completion', 'milestone', 'stage')]
    if f.conversation.persona == 'chidi':
        modes.extend([('preparation', 'Existing preparation', 'preparation', 'existing'),
                      ('usage', 'Accepted service usage', 'usage', 'usage report', 'service usage')])
    mode = f.choose('mode', 'Billing source', modes, prompt='What gives us the right to bill this customer?')
    data = {'mode': mode}
    if mode in ('signing', 'completion'):
        data['coverage_id'] = source(f, 'coverage_id', 'Billing agreement')
        if mode == 'completion':
            data['handoff_id'] = source(f, 'handoff_id', 'Milestone handoff')
        return data
    if mode == 'usage':
        data['usage_id'] = source(f, 'usage_id', 'Accepted usage')
    else:
        data['preparation_id'] = source(f, 'preparation_id', 'Billing preparation')
        data['invoice_id'] = source(f, 'invoice_id', 'Existing invoice',
                                    parent=data['preparation_id'], optional=True)
    data['due_date'] = f.field('due_date', 'Payment due', 'Which due date was agreed? Give a date such as 15 January 2027.'
                               + (' Say “skip” if no date was agreed.' if mode == 'preparation' else ''),
                               parse=date_input, skip=mode == 'preparation')
    return data


def finance(f, line):
    if line == INVOICE:
        return invoice(f)
    if line == 'finance-ledger/v1':
        return dict(evidence_id=source(f, 'evidence_id', 'Ledger source'),
                    predecessor_id=source(f, 'predecessor_id', 'Earlier reference', optional=True))
    if line == 'finance-ppe/v1':
        return dict(register_id=source(f, 'register_id', 'Fixed asset register'),
                    prior_id=source(f, 'prior_id', 'Earlier schedule', optional=True),
                    ledger_id=source(f, 'ledger_id', 'Ledger mapping', optional=True))
    if line == 'finance-schedules/v1':
        kind = f.choose('kind', 'Schedule', [('income', 'Income detail'), ('inventory', 'Inventory')])
        return dict(kind=kind, parent_id=source(f, 'parent_id', 'Mapping note') if kind == 'income' else None,
                    evidence_id=source(f, 'evidence_id', 'Source evidence'), payload=None)
    if line == 'finance-accounts/v1':
        src = source(f, 'source_id', 'Accounting source')
        entries = source_rows(f, 'adjustment_ids', src)
        return dict(source_id=src, adjustment_ids=selection(f, 'adjustment_ids', 'Adjustments',
                                                          [(r['id'], r['label']) for r in entries]))
    if line == 'finance-forecast/v1':
        scenario = source(f, 'value.scenario_id', 'Forecast scenario')
        current = f.read(intake_sources.forecast_selection, str(f.case.pk), scenario)
        details = {k: current[k] for k in ('protocol', 'scenario_id', 'months', 'as_of', 'source_ids')}
        f.facts.append(('As of', f"{current['as_of']} · {len(current['months'])} months · {len(current['source_ids'])} sources"))
        return dict(value=dict(**details, audience=f.choose('audience', 'Audience',
                               [('internal', 'Internal'), ('management', 'Management'), ('group', 'Group')]),
                               template_id=source(f, 'value.template_id', 'Forecast template', optional=True)))
    if line == 'finance-bu/v1':
        data = f.read(business_units.intake_options, str(f.case.pk))
        mode = f.choose('mode', 'Input', [('staff', 'Reviewed staff match'), ('event', 'Accepted event')])
        v = dict(mode=mode, payroll_id=None, source_id=None, rule_ids=[], comparison=None)
        if mode == 'staff':
            v['payroll_id'] = f.choose('payroll_id', 'Staff match', [(p['id'], p['reference']) for p in data['payroll']])
            rules = [(r['id'], r['reference'] + f" v{r['version']}") for r in data['rules'] if r['payroll_id'] == v['payroll_id']]
            v['rule_ids'] = selection(f, 'rule_ids', 'Exception rules', rules)
        else:
            v['source_id'] = f.choose('source_id', 'Event source',
                                      [(r['id'], r['reference'] + f" v{r['version']}") for r in data['events']])
        return dict(inputs=v)
    raise PermissionDenied


def _check_period(f, line, data, period):
    """A named month constrains the chosen source and stays visible on the confirmation."""
    if line == 'finance-ppe/v1':
        from apps.finance import ppe
        ppe.readable(f.actor, f.case)
        actual = ppe.exact(f.case, data['register_id'], 'ppe_register').payload['period_end'][:7]
    elif line == 'finance-bu/v1':
        from apps.workflows import factory_bu
        actual = factory_bu.inputs_checked(f.actor, f.case, data['inputs'])[2]['period']
    elif line == 'finance-schedules/v1' and data['kind'] == 'income':
        from apps.finance import schedules
        from apps.finance.models import FinanceRun
        schedules.readable(f.actor, f.case)
        actual = FinanceRun.objects.filter(case=f.case, kind='mapping', pk=data['parent_id']).values_list(
            'result__period', flat=True).first()
    else:
        raise PermissionDenied
    if actual != period:
        raise Unavailable(f'I can’t verify this source for {period}. Choose a record for that month.')
    f.facts.append(('Period', period))


def selection(f, key, label, rows):
    return f.several(key, label, rows, limit=100)


def issue(f):
    data = f.read(issues.register, str(f.case.pk))
    if not data['owners'] or not data['proofs']:
        missing = 'an eligible issue owner' if not data['owners'] else 'supporting evidence'
        f.ask('issue_inputs', f'This project needs {missing} before I can record the issue. '
              'Once it’s available, say “check again”.', suggestions=['Check again', 'Change project', 'Cancel'])
    title = f.field('title', 'Title', 'What is going wrong? A short issue title is enough.', max_len=240)
    kind = f.field('kind', 'Kind', 'What kind of issue is it?', max_len=100, suggestions=['Bug', 'Feedback', 'Enhancement'])
    owner = f.choose('owner_id', 'Responsible owner', [(p['id'], p['name']) for p in data['owners']], auto=False)
    step = f.field('next_action', 'Next action', 'What should the owner do next?', max_len=1000)
    evidence = f.choose('evidence_id', 'Evidence',
                        [(p['id'], f"{p['kind'].replace('_', ' ')} · v{p['version']}") for p in data['proofs']], auto=False)
    note = f.field('note', 'Note', 'What should I record about how the issue was found?', max_len=4000)
    severity = f.choose('severity', 'Severity', [(k, k) for k in issues.SEVERITY['anyOf'][0]['enum']], optional=True)
    extras = {}
    for name, label, limit in [('module', 'Module', 120), ('description', 'Description', 4000),
                               ('jira_ticket', 'Jira ticket', 240), ('date_opened', 'Date opened', 30)]:
        if name in f.raw or name in f.values or f.waiting == name:
            extras[name] = f.field(name, label, f'What is the {label.lower()}?', max_len=limit,
                                   parse=date_input if name == 'date_opened' else None)
    if 'engineers' in f.raw or 'engineers' in f.values or f.waiting == 'engineers':
        rows = {person['id']: person['name'] for person in data['owners']}
        engineers = f.several('engineers', 'Assigned engineers', list(rows.items()))
        extras['assigned_engineer'] = ' / '.join(rows[person] for person in engineers)
        if len(extras['assigned_engineer']) > 240:
            f.clear('engineers')
            f.ask('engineers', 'The engineers’ names can total up to 240 characters. Choose fewer names.')
    return dict(title=title, kind=kind, owner_id=owner, next_action=step, evidence_id=evidence,
                note=note, severity=severity, external_links=[], **extras)


def request_change(f):
    mode = f.choose('mode', 'Request', [('add', 'Add a module', 'add'), ('change', 'Change a module', 'change', 'update')])
    if mode == 'add':
        kind = f.choose('module_type', 'Module type', [('design', 'Design'), ('development', 'Development'), ('core', 'Core')])
        data = dict(mode=mode, module_type=kind, name=f.field('name', 'Name', 'What should this module be called?', max_len=120))
    else:
        data = dict(mode=mode, module_id=source(f, 'module_id', 'Current module'))
        if 'name' in f.raw or 'name' in f.values:
            data['name'] = f.field('name', 'Name', 'What should this module be called?', max_len=120)
    data.update(description=f.field('description', 'Description', 'What should the module do after this change?', max_len=400),
                reason=f.field('reason', 'Reason', 'Why is this change needed?'),
                requested_by=f.choose('requested_by', 'Requested by', [('Client', 'Client'), ('Internal', 'Internal')]))
    if 'evidence_id' in f.raw or 'evidence_id' in f.values:
        data['evidence_id'] = source(f, 'evidence_id', 'Supporting record')
    return data


def reporting_window(value):
    dates = re.split(r'\s+(?:through|to|until|–)\s+', value, maxsplit=1, flags=re.I)
    if len(dates) != 2:
        raise ValueError
    start, end = map(parse_day, dates)
    if end < start:
        raise ValueError
    return [datetime.combine(day, time.min, ZONE).isoformat() for day in (start, end + timedelta(days=1))]


def weekly(f):
    if 'period' in f.raw or 'period' in f.values:
        start, end = f.field('period', 'Week', 'Give the start and last day, such as 2026-11-02 to 2026-11-08.',
                             parse=reporting_window)
        f.facts.pop()
    else:
        start, end = factory_reporting.week_for(f.case)
    f.facts.append(('Reporting week', factory_reporting.week_label(start, end)))
    return dict(inputs=dict(start_at=start, end_at=end))


def leadership(f):
    kind = f.choose('kind', 'Report', [('internal_tuesday', 'Tuesday update', 'Tuesday'),
                                       ('monthly_executive', 'Monthly executive report', 'monthly')])
    audience = 'internal' if kind == 'internal_tuesday' else f.choose(
        'audience', 'Audience', [('internal', 'Internal'), ('management', 'Management')])
    data = f.read(leadership_reports.options, str(f.case.pk), query={'kind': kind})
    if not data['automatic_project_scope']:
        raise Unavailable('The current leadership report needs a department lead with the permitted project scope.')
    template = f.choose('template_id', 'Template', [(row['id'], f"{row['name']} v{row['version']}") for row in data['templates']],
                        empty='I could not find a matching leadership template here. Check the organisation template or change project.')
    inputs = dict(template_id=template, kind=kind, audience=audience)
    if 'period' in f.raw or 'period' in f.values:
        start, end = f.field('period', 'Period', 'Give the first and last day, such as 2026-11-01 to 2026-11-30.',
                             parse=reporting_window)
        inputs.update(start_at=start, end_at=end)
        f.facts.pop()
        f.facts.append(('Period', f"{start[:10]} up to {end[:10]} at 00:00 WAT"))
    else:
        f.facts.append(('Period', 'Current project information'))
    f.facts.append(('Coverage', 'All PSL projects in the leadership report scope'))
    return dict(inputs=inputs)


def pmo(f, line):
    if line == 'planning/v1':
        return dict(packet_id=source(f, 'packet_id', 'Planning packet'))
    if line == 'commercial/v1':
        return dict(head_id=source(f, 'head_id', 'Commercial intake'))
    if line == 'engagement/v1':
        data = f.read(engagements.options, str(f.case.pk))
        if data['capture']:
            row = data['capture']
            f.facts.append(('Current engagement', row['reference']))
            return dict(capture_id=row['id'])
        wins = [(b['id'], f"{b['reference']} · won {b['decided_on']}") for b in data['won_bids'] if b['evidence_id']]
        sources = [item for item in data['sources'] if item['kind'] in ('engagement_source', 'product_input')]
        routes = [('A', 'Won bid')] if wins else []
        if any(item['kind'] == 'engagement_source' for item in sources):
            routes.append(('B', 'Direct engagement'))
        if any(item['kind'] == 'product_input' for item in sources):
            routes.append(('C', 'Product paper'))
        route = f.choose('mode', 'Engagement source', routes, empty='I don’t see a won bid, direct engagement source '
                         'or product paper yet. Check the project’s original request or its outcome in Costing.')
        if route == 'A':
            key = f.choose('won_bid', 'Won bid', wins)
            evidence = next(b['evidence_id'] for b in data['won_bids'] if b['id'] == key)
            return dict(route=route, evidence_id=evidence, rfp_disposition=key)
        kind = 'engagement_source' if route == 'B' else 'product_input'
        key = f.choose('evidence_id', 'Original source',
                       [(p['id'], f"{p['kind'].replace('_', ' ')} · v{p['version']}") for p in sources if p['kind'] == kind])
        return dict(route=route, evidence_id=key)
    if line == WEEKLY:
        return weekly(f)
    if line == LEADERSHIP:
        return leadership(f)
    if line == 'pmo-change/v1':
        return request_change(f)
    if line in intake_sources.DELIVERY_LINES:
        data = dict(dossier_id=source(f, 'dossier_id', 'Delivery record'))
        if line == 'delivery-handover/v1':
            from apps.workflows import factory_handover
            data['inputs'] = {name: source(f, 'inputs.'+name, name.replace('_', ' '), optional=True)
                              for name in factory_handover.FIELDS}
        return data
    raise PermissionDenied


def capture_bid(f):
    authority = bid_scope(f.conversation).first()
    if not authority:
        raise PermissionDenied
    from .chat_line_bid_reader import capture
    return capture(f, authority)


def meeting(f, common):
    audience = f.choose('audience', 'Audience', [('internal', 'Internal', 'team'), ('client', 'Client', 'customer')])
    body = dict(**common, audience=audience, background='true')
    if f.state.get('attachments'):
        upload = f.uploaded('notes_file', 'Meeting notes', ('.pdf', '.docx', '.txt', '.xlsx'),
                            'Attach the original notes as a text, Word, Excel or readable PDF file.')
        f.confirm('Confirm minutes', body, EFFECTS['pmo-minutes/v1'], durable=True)
        file = file_for(upload)
    else:
        notes = f.field('notes', 'Meeting notes', 'Attach the notes, or paste what happened here. Include the date, participants, decisions and owners you know.',
                        max_len=4000, upload=True)
        f.confirm('Confirm minutes', body, EFFECTS['pmo-minutes/v1'], durable=True)
        file = SimpleUploadedFile('meeting-notes.txt', notes.encode(), content_type='text/plain')
    return invoke(f.actor, intake.upload_minutes, str(f.case.pk), body=body, files={'notes_file': file})


def special(f, line):
    case_id = str(f.case.pk)
    body = {'case_revision': f.case.revision}
    if line == ISSUE:
        operation = issues.capture
        body.update(issue(f))
    else:
        body.update(request_id=f.state['request_key'], background=True)
        if line == 'pmo-escalation/v1':
            operation = escalations.start_one_step
            options = f.read(escalations.start_options, case_id)
            if not options['can_raise']:
                raise PermissionDenied
            targets = [(r['id'], f"{r['reference']} · {r['title']}", r['reference']) for r in options['issues'] if r['can_escalate']]
            body['issue_id'] = f.choose('issue_id', 'Issue', targets, empty='There’s no eligible issue to escalate. '
                                        'Check existing escalations or log the issue first.')
            body['to'] = f.choose('to', 'Destination', [('internal', 'Internal'), ('client', 'Client')])
            body['reason'] = f.field('reason', 'Reason', 'What needs a decision, and what is at risk if it waits?')
        else:
            operation = emergency.start_one_step
            boolean = [(True, 'Yes'), (False, 'No'), (None, 'Unknown')]
            body.update(module=f.field('module', 'Affected service', 'Which service or module is affected?', max_len=160),
                        plan=f.field('plan', 'Requested fix', 'What went wrong and what fix are you requesting?', max_len=4000),
                        critical_production=f.choose('critical_production', 'Critical production incident', boolean,
                                                     prompt='Is this a critical production incident?'),
                        p1=f.choose('p1', 'P1', boolean, prompt='Has this been classified as P1?'))
    f.confirm('Confirm start', body, EFFECTS[line], ordinary=line != 'pmo-emergency/v1')
    result = invoke(f.actor, operation, case_id, body=body)
    if line == ISSUE:
        follow = result['follow_up']
        if not follow['work_id']:
            return Reply(f"I recorded {result['reference']}. {follow['label']}. Check the project’s issue register before retrying.",
                         title=f.title, status='Issue recorded', links=f.links, state={
                             'flow': 'issue_receipt', 'line': line, 'case_id': case_id, 'issue_id': result['issue_id']})
        return dict(work_id=follow['work_id'], background='existing', reference=result['reference'])
    return result


def start(f):
    line = f.state['line']
    if line not in catalogue(f.conversation.persona):
        raise PermissionDenied
    f.title = MENU[line][0]
    if line == 'finance-schedules/v1' and f.values.get('kind', f.raw.get('kind')) == 'inventory':
        f.title = 'Prepare an inventory schedule'
    f.state.setdefault('request_key', f.key)
    if line == BID:
        return capture_bid(f)
    project(f, line)
    common = dict(case_revision=f.case.revision, idempotency_key=f.state['request_key'])
    if line == 'pmo-minutes/v1':
        result = meeting(f, common)
    elif line in (ISSUE, 'pmo-escalation/v1', 'pmo-emergency/v1') and not f.state.get('existing_source'):
        result = special(f, line)
        if isinstance(result, Reply):
            return result
    else:
        if line == ISSUE:
            data = dict(issue_id=source(f, 'issue_id', 'Existing issue'))
        elif line == 'pmo-emergency/v1':
            data = dict(profile_id=source(f, 'profile_id', 'Incident classification'),
                        inputs=dict(template_id=None, authorization_id=None, outcome_id=None, audience=None))
        elif line == INVOICE or line.startswith('finance-'):
            data = finance(f, line)
            if period := f.state.get('requested_period'):
                _check_period(f, line, data, period)
        else:
            data = pmo(f, line)
        body = dict(**common, case_id=str(f.case.pk), line=line, intake=data, background=True)
        effect = EFFECTS.get(line, 'I’ll submit these records to the production line and request its next authorised step.')
        if line == ISSUE:
            effect = 'I’ll request a follow-up for the existing issue.'
        f.confirm('Confirm start', body, effect, ordinary=line not in (
            'delivery-archive/v1', 'delivery-closure/v1', 'pmo-emergency/v1'))
        result = invoke(f.actor, intake.start, body=body)
    pk = result['work_id']
    state = {'flow': 'track', 'line': line, 'work_id': pk, 'case_id': str(f.case.pk)}
    status = result.get('background')
    next_step = {'queued': 'The coordinator has the request. I’ll show the next station as it updates.',
                 'existing': 'I found its current follow-up. I’ll show its next station here.',
                 'held': 'Background work is on hold. Ask me what is blocking it.'}.get(status,
                         'Ask me to check the next station.')
    name = workspace_name(f.case)
    text = f"{result['reference']} is in the {name} issue register." if result.get('reference') else f'The work is recorded for {name}.'
    return Reply(f'{text} {next_step}', title=f.title, status='On hold' if status == 'held' else 'Work recorded',
                 state=state, work_id=pk, refresh=True, suggestions=['Check progress'],
                 links=[link('Open work', f'/work/{pk}')], metrics=[metric('Work', f'#{pk}', 'Follow this item')])

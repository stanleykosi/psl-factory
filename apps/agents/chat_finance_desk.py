"""Scoped month-end facts and exact Finance team review assignments in Chidi."""
import re

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from apps.core.factory_api import finance_operations, finance_reviews, workspaces
from apps.core.presentation import workspace_name
from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.finance import month_end
from apps.finance.schedule_models import ScheduleWork
from apps.identity import finance_review_assignment as team, role_factory_decisions as factory
from apps.identity.factory_access import project_cases
from apps.identity.team_models import StaffAssignment
from apps.workflows.factory_views import visible

from .chat_line_inputs import project
from .chat_line_tools import Unavailable, cache_read, cases, command_text, invoke, normal
from .chat_report_intents import dates, month_label, text
from .chat_types import Reply, link, metric

READERS = (finance_reviews.options, workspaces.close)
PROMPTS = {'reviews': 'Show open Finance reviews', 'assign': 'Assign a Finance review',
           'close': 'Check month-end close', 'capture': 'Capture today’s receivables'}
TITLES = {'reviews': 'Open Finance reviews', 'assign': 'Assign a review',
          'close': 'Month-end close', 'capture': 'Receivables capture'}


def command(q):
    if re.search(r'\b(?:quick ?books?|qbo|forecast|report|payroll|policy|policies)\b', q):
        return ''
    if re.search(r'\b(?:assign|delegate|nominate|pick|choose)\b', q) and re.search(
            r'\b(?:finance|accounting|invoice|schedule|fixed asset|ppe) (?:team )?review(?:er)?s?\b', q):
        return 'assign'
    if re.search(r'\b(?:open |pending |assignable )?finance (?:team )?reviews\b|\bfinance review assignments\b', q):
        return 'reviews'
    if re.search(r'\b(?:capture|record|save|take|create)\b.*\breceivables?\b', q) and re.search(
            r'\b(?:capture|snapshot)\b', q):
        return 'capture'
    if re.search(r'\b(?:month end|monthly close|close checklist|close position|receivables? (?:capture|snapshot))\b', q):
        return 'close'
    return ''


def plan(f, previous, op):
    first = command_text(f.text)
    f.state['desk'] = op
    if (previous.get('action') == 'finance_desk' and previous.get('flow') == 'billing_receipt'
            and previous.get('case_id') and 'project' not in f.raw and normal(first) == normal(PROMPTS[op])):
        f.state['case_id'] = previous['case_id']
        if op == 'close' and previous.get('month'):
            f.state['month'] = previous['month']
    if op == 'assign':
        recipient = re.search(r'\bto\s+([^;,.\n]+)$', first, re.I)
        if recipient:
            f.raw.setdefault('to', recipient[1].strip())
        kind = re.search(r'\b(invoice|accounting|ppe|fixed asset|income|inventory|schedule) (?:schedule )?review', normal(first))
        if kind:
            f.state['review_kind'] = {'fixed asset': 'ppe', 'income': 'schedule', 'inventory': 'schedule'}.get(kind[1], kind[1])
    if op in ('close', 'capture'):
        f.state['date_request'] = first


def _projects(conversation, op):
    actor = conversation.actor
    scope = cases(conversation).filter(pk__in=project_cases(actor).values('pk')).order_by('title', 'pk')
    if op in ('reviews', 'assign'):
        if not team.lead_for(actor, conversation.case):
            raise PermissionDenied
        return scope
    return scope.filter(pk__in=granted(actor, ['finance.read']).values('pk'))


def _work(actor, case, month):
    # The company close endpoint can include other organisations. Read only the
    # selected project, with all of the native per-work source checks.
    data = month_end.month_overview(actor, [{'case': case, 'cash': []}], month)
    return [(row['title'], row['label'], row['state'], row['url'], row['at'].isoformat()) for row in data['work']]


def current(conversation, state):
    op = state.get('desk')
    if conversation.persona != 'chidi' or op not in PROMPTS or state.get('attachments'):
        return False
    pk = state.get('case_id')
    ids = [pk] if pk else state.get('option_cases', [])
    if not ids:
        return False
    rows = cache_read(conversation, ('finance-desk', op, tuple(ids)),
                      lambda: list(_projects(conversation, op).filter(pk__in=ids)))
    if len(rows) != len(ids):
        return False
    if not pk:
        return state.get('asking') == 'project'
    case = rows[0]
    if state.get('work_pin'):
        key = ('month-close', pk, state['month'])
        if cache_read(conversation, key, lambda: digest(_work(conversation.actor, case, state['month']))) != state['work_pin']:
            return False
    return case


def _state(f, **extra):
    return dict(flow='billing_receipt', action='finance_desk', desk=f.state['desk'], case_id=str(f.case.pk),
                reads=f.state.get('reads', []), **extra)


def _review_key(row):
    return f"{row['kind']}:{row['work_id']}:{row['target_id']}"


def _review_label(row):
    reviewers = ', '.join(row['assigned_to']) or 'Unassigned'
    return f"{row['title']} · #{row['target_id']} · {reviewers}"


def _preparers(f, row):
    """Exclude by immutable user ID. Different people can have the same display name."""
    target, kind = row['target_id'], row['kind']
    if kind in ('schedule', 'ppe'):
        version = ScheduleWork.objects.only('actor_id', 'sha256').get(case=f.case, pk=target)
        return [version.actor_id], dict(schedule_id=version.pk), version.sha256
    work = visible(f.actor, case_id=f.case.pk, work_id=row['work_id']).get()
    packet = None
    preparers = [work.actor_id, work.execution_actor_id]
    if kind == 'invoice':
        if work.invoice_id != target:
            raise PermissionDenied
        preparers.append(work.invoice.actor_id)
    else:
        task = factory.exact_accounting_task(f.case, work, target)
        if task.pk != target:
            raise PermissionDenied
        preparers.append(factory.accounting_preparer(f.actor, work, task))
        packet = task.context['packet']
        target = packet['target']
    pin = factory.subject_pin(work, kind, target, accounting=packet)
    return preparers, dict(work=work, factory_kind=kind, factory_subject=target, factory_pin=pin), pin


def _reviews(f, op):
    data = f.read(finance_reviews.options, str(f.case.pk))
    reviews = [r for r in data['reviews'] if r['kind'] == f.state.get('review_kind', r['kind'])]
    if not reviews or op == 'reviews':
        answer = 'There are no matching open Finance reviews here.'
        if reviews:
            answer = '\n'.join('• ' + _review_label(row) for row in reviews[:12])
            if len(reviews) > 12:
                answer += '\nI’ve shown the first 12. Choose “Assign a Finance review” to browse all available choices.'
        return Reply(answer, title=f.title, status='Open reviews' if reviews else 'None open',
                     links=f.links, state=_state(f), suggestions=[PROMPTS['assign']] if reviews and data['members'] else [],
                     metrics=[metric('Open in this list', len(reviews)), metric('Team', data['team'])])
    key = f.choose('reference', 'Review', [(_review_key(r), _review_label(r), r['title'], str(r['target_id'])) for r in reviews],
                   auto=False, prompt='Which review should I assign? The current reviewer is shown alongside it.')
    row = next(r for r in reviews if _review_key(r) == key)
    preparers, scope, pin = _preparers(f, row)
    members = team.members(f.actor, f.case).exclude(user_id__in=[pk for pk in preparers if pk])
    approved = {item.pk: item.user_id for item in members.filter(pk__in=[r['membership_id'] for r in data['members']])}
    already = StaffAssignment.objects.filter(case=f.case, **scope)
    assigned = set(already.values_list('membership_id', flat=True))
    choices = [(m['membership_id'], f"{m['name']} · #{m['membership_id']}", m['name']) for m in data['members']
               if m['membership_id'] in approved and m['membership_id'] not in assigned]
    if not choices:
        return Reply('No additional independent member of your team is available for this review.',
                     title=f.title, status='Reviewer needed', links=f.links, state=_state(f), suggestions=[PROMPTS['reviews']])
    if row['prepared_by']:
        f.facts.append(('Prepared by', row['prepared_by']))
    member_id = f.choose('to', 'Reviewer', choices, auto=False,
                         prompt=f"Who on {data['team']} should review {row['title']}? I’ve excluded its preparers.")
    _, member = team.team_member(f.actor, f.case, member_id)
    team.refuse_preparer(member, preparers)
    body = dict(membership_id=member_id, expected=data['revision'],
                **{name: row[name] for name in ('kind', 'target_id', 'work_id')})
    f.confirm('Confirm review assignment', [body, member.user_id, pin],
              'I’ll assign this decision only. The reviewer still needs to decide under the existing approval rules.')
    result = invoke(f.actor, finance_reviews.assign, str(f.case.pk), body=body)
    if not already.filter(pk=result['assignment_id'], membership=member, membership__active=True,
                          membership__user__is_active=True).exists():
        raise Unavailable('I couldn’t verify the assignment. Check open Finance reviews before retrying.')
    f.state.pop('reads', None)
    f.read(finance_reviews.options, str(f.case.pk))
    name = member.user.get_full_name() or member.user.get_username()
    return Reply(f"{name} is assigned to {row['title']} in {workspace_name(f.case)}. The decision is still theirs.",
                 state=_state(f), title=f.title, status='Review assigned', links=f.links, suggestions=[PROMPTS['reviews']])


def _month(f, op):
    today = timezone.localdate()
    current = today.strftime('%Y-%m')
    if f.waiting == 'period' or 'period' in f.raw:
        request = f.input('period')
        f.state.pop('month', None)
    elif f.state.get('month'):
        return f.state['month']
    else:
        request = f.state.get('date_request', '')
    try:
        found = dates(text(request), today, 'accounts')
        if len(found) == 1:
            month, day = found[0]
        elif not found and f.waiting != 'period' and not re.search(r'\d|last year|quarter|yesterday|tomorrow|week', request, re.I):
            month, day = current, ''
        else:
            raise ValueError
        if month > current or day and day != month_end.receivable_cutoff(month, today).isoformat():
            raise ValueError
        if op == 'capture' and month != current:
            raise ValueError
    except (ValueError, OverflowError):
        if op == 'capture':
            f.ask('period', 'I can capture actual receivables only for today. Use today’s date?',
                  suggestions=['Today', 'Cancel'])
        f.ask('period', 'Which calendar month should I check? I can use this month so far or one earlier month.',
              suggestions=['This month', 'Last month'])
    f.state['month'] = month
    return month


def _close(f, op):
    month = _month(f, op)
    key = str(f.case.pk)
    data = f.read(workspaces.close, key, query={'month': month})
    f.links.append(link('Open company month-end', f'/finance/month-end?period={month}'))
    receipt = None
    if op == 'capture':
        if not data['can_capture']:
            raise Unavailable('Today’s capture needs access to the receivables sources and Finance capture permission.')
        if month != timezone.localdate().strftime('%Y-%m'):
            raise Unavailable('The month changed. Check the current close before capturing today’s receivables.')
        body = dict(month=month, revision=data['workspace']['revision'])
        f.facts.extend([('Capture date', data['receivables']['cutoff']),
                        ('Last capture in this month', data['receivables']['captured_date'] or 'None')])
        f.confirm('Confirm receivables capture', body,
                  'I’ll record today’s receivables for this project and preserve earlier snapshots. This does not close the books.')
        receipt = invoke(f.actor, finance_operations.capture_close, key, body=body)
        f.state.pop('reads', None)
        data = f.read(workspaces.close, key, query={'month': month})
        if (data['receivables']['snapshot_id'] != receipt['id']
                or data['receivables']['captured_date'] != receipt['as_of']):
            return Reply('I couldn’t verify the capture against the latest snapshot. Check the current close before retrying.',
                         title=f.title, status='Check the source', state=_state(f, month=month), suggestions=[PROMPTS['close']])
    position = data['receivables']
    work = _work(f.actor, f.case, month)
    reviewed = [row for row in data['periods'] if row['status'] == 'Reviewed figures']
    lines = [f"**{workspace_name(f.case)} · {month_label(month)}**"]
    if receipt:
        lines.append(f"I verified receivables capture #{receipt['id']} for {receipt['as_of']}.")
    if not data['periods']:
        lines.append('No reviewed monthly figures are visible here.')
    for row in data['periods']:
        lines.append(f"• {row['entity']} · {row['currency']} · {row['status']}")
    date_label = ' · ' + position['captured_date'] if position['captured_date'] else ''
    lines.append(f"Receivables · {position['status']}{date_label}")
    if data['cash_unavailable']:
        lines.append('Verified receipts · Coverage unavailable')
    elif not data['cash']:
        lines.append('I found no verified receipts for this month. The actual cash total is unknown.')
    else:
        lines.append('Verified receipts by currency and basis')
        lines.extend(f"• {r['currency']} {r['amount']} · {r['basis'].replace('_', ' ')}" for r in data['cash'][:12])
        if len(data['cash']) > 12:
            lines.append('Showing the first 12 receipt groups.')
    open_work = [r for r in work if r[2] in ('waiting', 'in_progress')]
    if open_work:
        lines.append('Work to follow up')
        lines.extend(f'• {title} · {label}' for title, label, *_ in open_work[:5])
    lines.append(f'I checked {len(work)} visible work items updated in this month, up to {month_end.WORK_LIMIT}. '
                 'This is a progress check. It does not certify the close.')
    incomplete = (not reviewed or len(reviewed) != len(data['periods']) or data['cash_unavailable']
                  or not position['captured_date'] or position['captured_date'] != position['cutoff'] or bool(open_work))
    status = 'Capture verified' if receipt else ('Follow-up needed' if incomplete else 'Progress checked')
    offers = []
    if data['can_capture'] and position['captured_date'] != position['cutoff']:
        offers.append(PROMPTS['capture'])
    if team.lead_for(f.actor, f.case):
        offers.append(PROMPTS['reviews'])
    offers.extend(['Show my work', 'Check report inputs for ' + month_label(month)])
    return Reply('\n'.join(lines), title=f.title, status=status, links=f.links, suggestions=offers,
                 state=_state(f, month=month, work_pin=digest(work)),
                 metrics=[metric('Reviewed sources', len(reviewed)), metric('Work to follow up', len(open_work)),
                          metric('Receivables cutoff', position['cutoff'] or 'Unknown')])


def apply(f):
    op = f.state.get('desk')
    if f.conversation.persona != 'chidi' or op not in PROMPTS or f.state.get('attachments'):
        raise PermissionDenied
    f.title = TITLES[op]
    project(f, '', rows=_projects(f.conversation, op))
    return _reviews(f, op) if op in ('assign', 'reviews') else _close(f, op)

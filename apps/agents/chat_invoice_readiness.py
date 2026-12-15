"""Chidi reads signed billing stages. The existing invoice intake owns any confirmed start."""
import re
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.presentation import workspace_name
from apps.core.read_budget import ReadBudget, ReadLimit, limit_queries
from apps.core.read_observation import read_observation
from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.finance import invoice_state, signed_billing
from apps.finance.fixed_charge import preparation_access
from apps.finance.invoices import draft_stop_history
from apps.finance.models import BillingCoverage, Invoice, InvoiceJob
from apps.identity.factory_access import project_cases
from apps.workflows import factory_views
from apps.workflows.models import FactoryWork

from .chat_line_inputs import INVOICE, project_candidates, start
from .chat_line_tools import Flow, Stop, Unavailable, display, ordinal, say_day
from .chat_types import Reply, link, metric, money


MODE = 'invoice_readiness'
QUESTION = 'What can we invoice now?'
PAGE = 6
PROJECTS = 6
MORE = ('next', 'next page', 'next stages', 'show more', 'more')
BACK = ('back', 'previous page', 'previous stages')
PREPARE = re.compile(r'(?:please )?(?:prepare|start|draft) (?:it|this one|that one|this invoice|the invoice|'
                     r'(?:the )?(?:item |stage )?([1-6]|first|second|third|fourth|fifth|sixth|'
                     r'one|two|three|four|five|six)(?: one| invoice)?)(?: please)?')
LABELS = {'ready': 'Ready to prepare', 'draft': 'Draft', 'started': 'Preparation started',
          'waiting': 'Coming up', 'missing': 'Needs checking'}


def request(q, previous):
    if previous.get('mode') == MODE and (q in MORE + BACK or PREPARE.fullmatch(q)):
        return True
    return bool(re.fullmatch(
        r'(?:(?:chidi|please|can you|could you|would you|show|list|show me|give me|check|tell me) ){0,6}'
        r'(?:what (?:can|could|should) (?:(?:we|i) (?:bill|invoice)|be (?:billed|invoiced))|'
        r'(?:what (?:s|is)|is anything|anything) ready (?:to (?:invoice|bill|prepare)|for (?:billing|invoicing))|'
        r'(?:(?:what|which|any|the|my|our|completed|billing) ){0,4}milestones (?:are )?'
        r'(?:ready (?:to (?:bill|invoice)|for (?:billing|invoicing))|can (?:we|i) (?:invoice|bill))|'
        r'(?:anything|what have we|what s|what is|milestones) (?:been )?completed (?:that )?'
        r'(?:we (?:haven t|have not|haven’t|still haven t)|but (?:not|haven t)) (?:yet )?(?:billed|invoiced)|'
        r'unbilled (?:completed )?milestones|(?:invoices?|drafts?) ready to prepare)'
        r'(?: now| today| right now| yet| please)?', q))


def _stages(actor, case, can_start, milestones, budget):
    coverage, terms = signed_billing.record(case)
    if not coverage or coverage.evidence.case_id != case.pk or len(terms['stages']) > 40:
        raise ReadLimit
    stages = signed_billing.stages(coverage, terms)
    sources = {terms['signature']['id'], *(r['planned'].packet_id for r in stages if r['planned'])}
    if case.evidence.filter(pk__in=sources).count() != len(sources):
        raise ValidationError('The signed agreement or milestone plan needs verification.')
    # Never treat an older draft as missing because a list of recent invoices was truncated.
    invoices = budget.take(Invoice.objects.filter(
        case=case, preparation__case=case, preparation__coverage=coverage, preparation__kind=signed_billing.KIND
    ).select_related('invoiceissue', 'preparation').defer(
        'payload', 'invoiceissue__payload', 'preparation__result', 'preparation__snapshot'), limit=100)
    preparations = {i.preparation_id: i.preparation for i in invoices}
    budget.load_many(list(preparations.values()), 'snapshot')
    for invoice in invoices:
        invoice.preparation = preparations[invoice.preparation_id]
    by_stage = signed_billing.invoices_by_stage(coverage, invoices)
    keys = {r['position']: signed_billing.obligation(case.pk, coverage, r['position']) for r in stages}
    # The factory reserves the obligation before the draft exists. Do not offer a duplicate,
    # even if the reader cannot inspect that earlier work.
    work = dict(FactoryWork.objects.filter(case=case, definition=INVOICE, business_key__in=keys.values())
                .values_list('business_key', 'pk'))
    visible = set(factory_views.visible(actor, case_id=case.pk, candidates=list(work.values()))
                  .values_list('pk', flat=True)) if work else set()
    done = {r['milestone'].evidence_id for r in stages if r['milestone']}
    proofs = dict(public_evidence(case.evidence.filter(pk__in=done)).values_list('pk', 'sha256')) if done else {}
    rows = []
    for stage in stages:
        if milestones and stage['on_signing']:
            continue
        pos = stage['position']
        invoice = invoice_state.current(by_stage.get(pos, ()))
        if invoice:
            preparation_access(actor, invoice.preparation)
            if getattr(invoice, 'invoiceissue', None) is not None:
                continue
        planned, milestone, handoff = stage['planned'], stage['milestone'], stage['handoff']
        day = stage['plan_date']
        native = invoice_state.of_stage(stage, invoice, terms['currency'])
        kind, detail = native['code'], native['detail']
        work_id = work.get(keys[pos])
        fields = None
        if invoice:
            if draft_stop_history(invoice).exists():
                kind, detail = 'missing', 'This draft was cancelled. Review the original preparation.'
            elif InvoiceJob.objects.filter(invoice=invoice, kind='issue').exists():
                kind, detail = 'missing', 'Check the original issue attempt before taking another step.'
            detail = 'No invoice number yet. ' + detail
        elif work_id and work_id not in visible:
            kind, detail = 'missing', 'I can’t verify the preparation status with your current access.'
        elif work_id:
            kind, detail = 'started', 'Check the original preparation before starting anything else.'
        elif milestone and (milestone.evidence_id not in proofs or handoff and (
                handoff.milestone_id != milestone.pk or handoff.payload.get('evidence_id') != milestone.evidence_id
                or handoff.payload.get('evidence_sha256') != proofs[milestone.evidence_id])):
            kind, detail = 'missing', 'The completion and Finance handoff need verification.'
        elif kind == 'ready':
            detail = ('Signing stage' if stage['on_signing'] else
                      f"Completed by {display(milestone.completed_by.get_full_name() or milestone.completed_by.get_username())}"
                      f" on {say_day(timezone.localdate(milestone.completed_at))}")
            if can_start:
                fields = dict(mode='signing' if stage['on_signing'] else 'completion', coverage_id=coverage.pk)
                if handoff:
                    fields['handoff_id'] = handoff.pk
            else:
                detail += ' · You can view this stage here. Finance must start preparation.'
        elif milestone or not planned:
            kind = 'missing'
        if day:
            detail += (' · Signed ' if stage['on_signing'] else ' · Planned end ') + say_day(day)
        elif planned:
            detail += ' · Planned end not recorded'
        name = display(stage['name'])
        if planned and planned.name != stage['name']:
            name += ' · ' + display(planned.name)
        amount = money(terms['currency'], stage['amount'])
        project = workspace_name(case) + (' · Sample' if case.synthetic else '')
        text = f"{project} · {name} · {stage['percent']}% · {amount}\n{detail}"
        rows.append(dict(kind=kind, text=text, case_id=str(case.pk), fields=fields, client=display(terms['client']),
                         day=day.isoformat() if day else '', position=pos, revision=case.revision,
                         proof=coverage.evidence.sha256, agreement=display(terms['reference']), draft=invoice.pk if invoice else None,
                         work_id=work_id if work_id in visible else None))
    return rows


@read_observation
def _read(conversation, scope, window, offset, milestones):
    actor, anchor = conversation.actor, conversation.case
    if conversation.persona != 'chidi' or not actor.is_active or conversation.actor_id != actor.pk:
        raise PermissionDenied
    if (type(window) is not int or not 0 <= window <= 10000 or type(offset) is not int
            or not 0 <= offset < PROJECTS * 40 or offset % PAGE or type(milestones) is not bool):
        raise ValidationError('Check the current stage list.')
    projects = project_cases(actor).filter(tenant=anchor.tenant, synthetic=anchor.synthetic,
        pk__in=scope.values('pk')).filter(pk__in=granted(actor, ['case.read', 'finance.read']).values('pk'))
    if conversation.scope == 'project':
        projects = projects.filter(pk=anchor.pk)
    if not projects.exists():
        raise PermissionDenied
    signed = BillingCoverage.objects.filter(case=OuterRef('pk'), evidence__case=OuterRef('pk'),
                                            evidence__source__startswith=signed_billing.SOURCE)
    first = window * PROJECTS
    batch = list(projects.filter(Exists(signed)).order_by('title', 'pk')[first:first + PROJECTS + 1])
    ids = [c.pk for c in batch[:PROJECTS]]
    try:
        allowed = set(project_candidates(conversation, INVOICE).filter(pk__in=ids).values_list('pk', flat=True)) if ids else set()
    except PermissionDenied:
        allowed = set()
    cache = getattr(conversation, '_chat_read_cache', {})
    day = str(timezone.localdate())
    key = (MODE, actor.pk, str(conversation.pk), day, tuple(ids), tuple(sorted(allowed)), window, offset, milestones)
    if key in cache:
        return cache[key]
    rows, missing, budget = [], 0, ReadBudget()
    with limit_queries(600):
        for case in batch[:PROJECTS]:
            try:
                rows.extend(_stages(actor, case, case.pk in allowed, milestones, budget))
            except (PermissionDenied, ValidationError, ReadLimit):
                missing += 1
    rows.sort(key=lambda r: (list(LABELS).index(r['kind']), r['day'] or '9999', r['case_id'], r['position']))
    more = ((window, offset + PAGE) if offset + PAGE < len(rows) else
            (window + 1, 0) if len(batch) > PROJECTS else None)
    pin = digest([actor.pk, str(conversation.pk), day, list(map(str, ids)), window, offset, milestones, rows, missing, more])
    cache[key] = (pin, rows[offset:offset + PAGE], more, len(ids), missing)
    return cache[key]


def available(conversation, scope):
    """First-page preparation opportunities, separate from assigned work and approval queues."""
    try:
        _, rows, more, _, missing = _read(conversation, scope, 0, 0, False)
    except PermissionDenied:
        # No visible Finance project in this chat.
        return [], False
    except (ValidationError, ReadLimit):
        return [], True
    return [r for r in rows if r['fields']], bool(missing or more)


def _previous(conversation, scope, state):
    if state.get('mode') != MODE or not state.get('pin'):
        raise ValidationError('Check billing again.')
    data = _read(conversation, scope, state.get('window'), state.get('offset'), state.get('milestones'))
    if state['pin'] != data[0]:
        raise ValidationError('The available stages changed.')
    return data


def current(conversation, scope, state):
    try:
        _previous(conversation, scope, state)
        return True
    except (PermissionDenied, ValidationError, ReadLimit):
        return False


def proposal_current(conversation, state):
    """Recheck the same displayed item before the ordinary invoice line can accept confirmation."""
    from .chat_briefing import _scope

    source = state.get('invoice_ready') or {}
    index = source.get('index')
    if (state.get('line') != INVOICE or type(index) is not int or not 0 <= index < PAGE):
        return False
    try:
        rows = _previous(conversation, _scope(conversation), source)[1]
    except (PermissionDenied, ValidationError, ReadLimit):
        return False
    return (index < len(rows) and rows[index]['fields'] is not None and state.get('case_id') == rows[index]['case_id']
            and state.get('values') == rows[index]['fields'])


class _InvoiceProposal(Flow):
    """Pin exact IDs from the list to the native choices in a single read. Never substitute another source."""

    def choose(self, name, label, rows, **options):
        rows = list(rows)
        selected = next((r for r in rows if r[0] == self.values.get(name)), None)
        if selected is None:
            raise ValidationError('Refresh the current billing sources.')
        self.pins[name] = digest(selected[1])
        return super().choose(name, label, rows, **options)


@read_observation
def _proposal(conversation, state, row, index):
    """A fresh flow has no pending confirmation. Only the next turn can start the work."""
    fields, cid = row['fields'], row['case_id']
    seed = dict(flow='start', line=INVOICE, case_id=cid, values=fields, invoice_ready={**state, 'index': index})
    f = _InvoiceProposal(conversation, '', seed, str(uuid4()))
    try:
        start(f)
    except Stop as stop:
        proposal = stop.args[0]
        if (proposal.state.get('asking') == 'confirm' and proposal.state['values'] == fields
                and proposal.state.get('case_id') == cid and f.case.revision == row['revision']):
            proposal.answer = f"Client · {row['client']} · Signed SOW {row['agreement']}\n{row['text']}\n\n" + proposal.answer
            return proposal
    raise ValidationError('Check the available sources in the invoice line.')


def reply(conversation, scope, q, previous):
    window = offset = 0
    milestones = 'milestones' in q or 'completed' in q
    choose = PREPARE.fullmatch(q)
    try:
        if choose or q in MORE + BACK:
            data = _previous(conversation, scope, previous)
            milestones = previous['milestones']
            if choose:
                rows = data[1]
                ready = [i for i, row in enumerate(rows) if row['fields']]
                if not ready:
                    return Reply('I can’t start a new invoice from any item on this page. Check the current billing stages.',
                                 state=previous, suggestions=[QUESTION, 'Show billing stages'])
                index = ordinal(choose[1]) if choose[1] else ready[0] if len(ready) == 1 else None
                if index not in ready:
                    return Reply('Choose one of the ready items on this page. I haven’t started an invoice.',
                                 state=previous, suggestions=[f'Prepare item {i+1}' for i in ready] or [QUESTION])
                return _proposal(conversation, previous, rows[index], index)
            if q in BACK:
                window, offset = previous['window'], max(0, previous['offset'] - PAGE)
            elif data[2]:
                window, offset = data[2]
            else:
                return Reply('That’s the end of the stages I checked.', suggestions=[QUESTION])
        pin, rows, more, count, missing = _read(conversation, scope, window, offset, milestones)
    except PermissionDenied:
        return Reply('I need current Finance access in this chat to check signed billing stages.')
    except (ValidationError, ReadLimit, Unavailable):
        return Reply('The billing sources or your access changed. Refresh the list before choosing a stage.',
                     status='Check again', suggestions=[QUESTION])
    lines, links, ideas = [], {}, []
    if not count:
        lines.append('I couldn’t verify a signed billing record here. Check the signed statement of work first.')
    elif not rows:
        lines.append('I found no unissued stages in the signed records I could check.')
    else:
        available = sum(row['fields'] is not None for row in rows)
        lines.append(('I can start preparation for one invoice on this page.' if available == 1 else
                      f'I can start preparation for {available} invoices on this page.' if available else
                      'I found no new invoices you can start on this page.') + ' Amounts come from the signed SOW.')
    for index, row in enumerate(rows, 1):
        lines.append(f"{index}. {LABELS[row['kind']]} · {row['text']}")
        url = f"/work/{row['work_id']}" if row['work_id'] else f"/projects/{row['case_id']}/money"
        links.setdefault(url, link(f"Open {'work' if row['work_id'] else 'billing'} for item {index}", url))
        if row['fields']:
            ideas.append(f'Prepare item {index}')
    if len(ideas) == 1:
        ideas = ['Prepare it']
    if missing:
        lines.append(f'I couldn’t verify {missing} of the {count} billing records in this check.')
    if more:
        ideas.insert(0, 'Next stages')
    if offset:
        ideas.append('Previous stages')
    ideas += ['Show billing stages', 'Show my invoices']
    metrics = [metric(LABELS[k], sum(r['kind'] == k for r in rows)) for k in ('ready', 'draft', 'waiting')] if rows else []
    return Reply('\n\n'.join(lines), title='Milestone billing' if milestones else 'Invoice readiness',
                 state=dict(mode=MODE, pin=pin, window=window, offset=offset, milestones=milestones),
                 status='Partial check' if more or missing else 'Checked', metrics=metrics, links=list(links.values()),
                 suggestions=ideas[:6])

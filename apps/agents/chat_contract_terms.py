"""Private F45 lifecycle and F31 preparation handoff using the native coverage service."""
import re
from datetime import date

from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Case, Evidence
from apps.documents.contracts import digest, validate
from apps.finance import contract_coverage as cc
from apps.identity.services import require

from .chat_line_tools import Flow, Stop, Unavailable, parse_day
from .chat_types import Reply

OPEN = re.compile(r'(?:please )?(draft contract terms from evidence|(?:show|open|check) contract '
                  r'(?:terms|preparation)) #?([1-9]\d{0,15})', re.I)
TRANSITIONS = {'Validate terms': 'validated', 'Activate terms': 'active', 'Revoke terms': 'revoked'}
OPTIONS = {'draft': ['Validate terms'], 'validated': ['Activate terms', 'Revoke terms'],
           'active': ['Assess coverage', 'Revoke terms'], 'revoked': []}
ACTIONS = [*TRANSITIONS, 'Assess coverage', 'Request preparation', 'Receive preparation']
CONFIRM = 'Confirm contract action'
ERRORS = (PermissionDenied, ValidationError, ObjectDoesNotExist, Unavailable)


def matches(question, state):
    q = question.strip().rstrip('?.')
    return bool(OPEN.fullmatch(q) or state.get('subject') and (
        state.get('asking') or q.casefold() in [s.casefold() for s in [*ACTIONS, CONFIRM, 'Cancel']]))


def needs_worker(*args, **kwargs):
    return False


def _draft(case, proof):
    value = cc.supplied_json(proof)
    ids = {k: {'type': 'integer', 'minimum': 1, 'maximum': 2**63-1}
           for k in ('coverage_id', 'register_id', 'contract_id')}
    validate(cc.obj({**ids, 'terms': cc.TERMS}), value)
    return cc.CoverageTerms(case=case, coverage=cc.exact(case, cc.BillingCoverage, value['coverage_id']),
                            register=cc.exact(case, cc.CoverageSource, value['register_id']),
                            contract=cc.exact(case, cc.CoverageSource, value['contract_id']),
                            payload=value['terms'], sha256=cc.digest(value['terms']), evidence=proof)


def _read(c, state):
    from .assistant import open_cases
    if c.persona != 'chidi':
        raise PermissionDenied
    cases = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    cases = cases.filter(tenant=c.case.tenant, synthetic=c.case.synthetic)
    pk, subject = state['target'], state['subject']
    if subject == 'draft':
        proof = Evidence.objects.select_related('case').defer('body').get(case__in=cases, kind='coverage_terms', pk=pk)
        require(c.actor, proof.case, 'case.read')
        require(c.actor, proof.case, 'coverage.configure')
        terms = _draft(proof.case, proof)
        cc.terms_access(c.actor, terms, 'configure')
    elif subject == 'request':
        request = cc.CoveragePreparationRequest.objects.get(assessment__terms__case__in=cases, pk=pk)
        route = cc.preparation_route(request)
        if route['recipient'].pk != c.actor.pk or route['state'] != 'ready':
            raise PermissionDenied
        terms = route['assessment'].terms
        cc.terms_access(c.actor, terms, 'receive')
        require(c.actor, terms.case, 'finance.billing.prepare')
    else:
        terms = cc.CoverageTerms.objects.get(case__in=cases, pk=pk)
    require(c.actor, terms.case, 'case.read')
    cc.terms_access(c.actor, terms, current=False)
    return terms


def _pin(terms):
    return digest([str(terms.case_id), terms.case.revision, terms.pk, terms.sha256,
                   terms.evidence_id, terms.contract.sha256, terms.register.sha256])


def current(c, state):
    try:
        if not state:
            return True
        terms = _read(c, state)
        if state.get('action') == 'Request preparation':
            cc.terms_access(c.actor, terms, 'prepare')
        return _pin(terms) == state['pin']
    except ERRORS:
        return False


def _describe(terms):
    p = terms.payload
    return (f"{terms.case.title} · {terms.contract.payload['customer']} · {terms.contract.payload['service']}\n"
            f"Coverage #{terms.coverage_id} · register #{terms.register_id} · contract #{terms.contract_id} · "
            f"evidence #{terms.evidence_id}\n"
            f"Review {p['review_requirement']} · reviewer {p['reviewer_id'] or 'unassigned'} · "
            f"owner {p['owner_id'] or 'unassigned'}\n"
            f"Schedule · {p.get('schedule_interpretation', {}).get('mode', 'unknown').replace('_', ' ')}\n"
            f"Invoice verification · {p.get('invoice_verification', {}).get('method', 'unknown').replace('_', ' ')}"
            f" · verifier {p.get('invoice_verification', {}).get('verifier_id') or 'unassigned'}")


def _overview(terms, prefix=''):
    event = terms.events.latest('pk')
    state = dict(subject='terms', target=terms.pk, pin=_pin(terms))
    return Reply(prefix + _describe(terms) + ''.join('\n' + s for s in event.findings[:6]),
                 state=state, title=f'Contract terms #{terms.pk} · v{terms.version}', kind='lines',
                 status=event.state.title(), suggestions=OPTIONS[event.state])


def _id(raw):
    if not re.fullmatch(r'#?[1-9]\d{0,15}', raw):
        raise ValueError
    return int(raw.lstrip('#'))


def _execute(f, terms):
    actor, case, action = f.actor, terms.case, f.state['action']
    rev = case.revision
    args = actor, case.pk, terms.pk
    effect = f"{action} · {f.title}\n{_describe(terms)}"
    if action == 'Draft terms':
        f.confirm(CONFIRM, f.state['pin'], effect)
        saved = cc.draft_terms(actor, case.pk, terms.coverage_id, terms.register_id, terms.contract_id,
                               terms.payload, terms.evidence_id, rev)
        case.refresh_from_db()
        saved.case = case
        return _overview(saved, f"Saved terms #{saved.pk}.\n")
    if action == 'Receive preparation':
        pk = f.state['target']
        request = cc.exact(case, cc.CoveragePreparationRequest, pk)
        row = request.payload['obligation']
        f.confirm(CONFIRM, [f.state['pin'], pk], effect + f"\nRequest #{pk} · {row['start']} to {row['end']}. "
                  "This acknowledges the internal handoff only.")
        receipt = cc.receive_preparation(actor, case.pk, pk, None, rev)
        cc.receipt_identity(receipt)
        case.refresh_from_db()
        state = dict(subject='request', target=pk, pin=_pin(terms))
        return Reply(f'Preparation request #{pk} received. Receipt #{receipt.pk}. No invoice was issued.',
                     state=state, status='Received', kind='lines')
    if action in TRANSITIONS:
        purpose = 'configure' if action == 'Validate terms' else 'activate'
        cc.terms_access(actor, terms, purpose, current=action != 'Revoke terms')
        proof = f.field('proof_id', 'Decision evidence', 'Which decision evidence number supports this change?',
                        parse=_id)
        cc.evidence(case, proof, 'coverage_decision', [terms.register.reference, terms.contract.reference], purpose)
        f.confirm(CONFIRM, [f.state['pin'], action, proof], effect)
        cc.transition(*args, TRANSITIONS[action], proof, rev)
        case.refresh_from_db()
        return _overview(terms)
    if action == 'Assess coverage':
        require(actor, case, 'coverage.assess')
        day = f.field('as_of', 'As of', 'Through which day should I check the schedule?',
                      parse=lambda raw: parse_day(raw).isoformat(), suggestions=['Today'])
        when = date.fromisoformat(day)
        snapshot, result = cc.projection(actor, terms, when)
        f.confirm(CONFIRM, [f.state['pin'], snapshot, result], effect + '\nSave an assessment of the supplied schedule.')
        record = cc.assess(*args, when, rev)
        if record.snapshot != snapshot or record.result != result:
            raise Unavailable('The assessment changed. Reopen the terms to check the latest schedule.')
        case.refresh_from_db()
        reply = _overview(terms)
        rows = result['obligations']
        summary = [f"Assessment #{record.pk} · {result['status']} as of {day} · {len(rows)} scheduled periods"]
        summary.extend(result['findings'][:6])
        summary.extend(f"{r['start']} to {r['end']} · bill {r['bill_on']} · {r['status'].replace('_', ' ')}"
                       for r in rows[:12])
        if len(rows) > 12:
            summary.append('Showing the first 12 periods.')
        reply.answer = '\n'.join(summary)
        if result['status'] == 'assessed' and any(r['status'] == 'missing_invoice' for r in rows):
            reply.state['assessment'] = record.pk
            reply.suggestions = ['Request preparation', 'Assess coverage']
        return reply
    if action == 'Request preparation' and f.state.get('assessment'):
        cc.terms_access(actor, terms, 'prepare')
        assessment = cc.CoverageAssessment.objects.get(pk=f.state['assessment'], terms=terms)
        result = cc.current_assessment(actor, assessment)
        obligation = f.choose('obligation', 'Uncovered period',
                              [(r['key'], f"{r['start']} to {r['end']} · bill {r['bill_on']}")
                               for r in result['obligations'] if r['status'] == 'missing_invoice'], auto=False)
        recipient = f.field('recipient', 'Finance preparer', 'Which internal Finance preparer? Give their user number.',
                            parse=_id)
        person = get_user_model().objects.get(pk=recipient, is_active=True)
        cc.terms_access(person, terms, 'receive')
        require(person, case, 'finance.billing.prepare')
        f.confirm(CONFIRM, [f.state['pin'], assessment.pk, obligation, recipient],
                  effect + f"\nAssign internal preparation to {person.get_username()}. No invoice will be issued.")
        request = cc.request_preparation(actor, case.pk, assessment.pk, obligation, recipient, rev)
        case.refresh_from_db()
        state = dict(subject='terms', target=terms.pk, pin=_pin(terms))
        return Reply(f'Preparation request #{request.pk} recorded. The assigned preparer can say '
                     f'“Show contract preparation #{request.pk}”. No invoice was issued.', state=state, status='Recorded', kind='lines')
    raise Unavailable('Reopen the terms and assess the current schedule first.')


def handle(c, question, previous, key, *, hint=None):
    q = question.strip().rstrip('?.')
    opening = OPEN.fullmatch(q)
    if q.casefold() == 'cancel':
        return Reply('I discarded the contract proposal.')
    if opening:
        subject = {'terms': 'terms', 'preparation': 'request', 'evidence': 'draft'}[opening[1].lower().split()[-1]]
        state = dict(subject=subject, target=int(opening[2]))
    else:
        state = dict(previous)
    try:
        with transaction.atomic():
            terms = _read(c, state)
            pin = _pin(terms)
            if not opening and pin != state.get('pin'):
                raise Unavailable('The contract changed. Reopen it before deciding.')
            state['pin'] = pin
            if opening and state['subject'] == 'terms':
                return _overview(terms)
            if opening:
                state['action'] = 'Draft terms' if subject == 'draft' else 'Receive preparation'
            elif not state.get('asking'):
                state['action'] = next((a for a in ACTIONS if a.casefold() == q.casefold()), '')
            f = Flow(c, question, state, key)
            f.title = f'Contract terms #{terms.pk}' if terms.pk else 'Evidenced contract terms'
            f.case = terms.case
            return _execute(f, terms)
    except Stop as stop:
        reply = stop.args[0]
        reply.kind = 'lines'
        return reply
    except ERRORS as exc:
        return Reply(exc.message if isinstance(exc, Unavailable) else
                     'I couldn’t verify the exact sources, authority or current step. Reopen the contract to check.',
                     status='Check required', kind='lines')

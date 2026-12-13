"""The client statement of work in PSL's own Scope of Work layout (design engineer, 5 Dec 2026).

PSL's sample ("Sample Scope of Work.pptx", the NGX project) sets the sections: cover, contents, project overview, project
objectives, scope deliverables (design and development), core functional modules, timeline (weeks and a week-by-week
milestone chart), pricing, communication and governance, engagement summary (with the delay clause and what is out of
scope), the client's acknowledgement and who prepared it.

Where each value comes from (nothing here invents a business value; the line's stations are apps/pmo/commercial_stations.py):

* deliverables, core modules and out of scope: the Costing line's scope (station 1), proposed by Tola from the bid and
  the requirements and confirmed by the PM;
* timeline: the milestones of the estimates (station 2);
* the total: the approved proposal's price (after any discount agreed with the client), never recomputed here; the client
  sees the price only, never cost, contingency or margin;
* billing structure: the billing split on the approved proposal (station 4); Finance reads the signed SOW's split as its
  source, nothing here makes invoices;
* cover brief, overview and objectives: drafted by Tola from the bid document and the scope, checked by the PM (station 7);
  the controlled document review checks the whole SOW before it goes out;
* included items: the costing's team roles and running costs that have days or amounts, by name, each "Included";
* prepared by: the PM who saved the overview (name and email from their account) and the organisation's office address.

Anything missing stops the SOW with a message that says what to add.
"""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.services import add_evidence, bump, event, lock_case
from apps.documents.contracts import digest
from apps.identity.services import require

from .sow_models import OrganisationDetails, SowDocument

LAYOUT = 'psl_sow_v1'
TEMPLATE_NAME = 'Scope of Work (PSL layout)'
TEMPLATE_LABEL = "PSL's Scope of Work layout, version 1 (from PSL's sample SOW, 5 Dec 2026)"
SECTIONS = ['executive_summary', 'scope', 'timeline', 'commercial_terms', 'risks', 'dependencies', 'status', 'next_steps']
DEFINITION = {'document_type': 'sow', 'layout': LAYOUT, 'required_fields': SECTIONS, 'audience_fields': {'client': SECTIONS}}
ORGANISATION = 'The Product Studio'

# PSL's standard wording from its sample SOW.
GOVERNANCE = [
    {'title': 'Weekly Status Report', 'description': 'Project progress, completed activities, upcoming tasks, risks, and key decisions.'},
    {'title': 'Monthly Project Review', 'description': 'Milestone review, project health, and strategic decision-making.'},
    {'title': 'Email Communication', 'description': 'Day-to-day coordination, approvals, and project updates as required.'},
]
DELAY_CLAUSE = 'Kindly note the project timeline will be extended by one week for each delayed client deliverable.'
EXTENSION_NOTE = 'Timeline extensions from delays or added scope may accrue supplementary expenses.'
PRICE_NOTE = 'All-in cost for the design and development deliverables outlined in this scope. Net of taxes and expenses, in {currency}.'
CURRENCY_NAMES = {'NGN': 'Naira', 'USD': 'US dollars', 'GBP': 'Pounds sterling', 'EUR': 'Euro'}
CURRENCY_SIGNS = {'NGN': '₦', 'USD': '$', 'GBP': '£', 'EUR': '€'}
RUNNING_NAMES = {
    'infrastructure': 'Infrastructure and hosting', 'qa_operations': 'Quality assurance operations', 'ai': 'AI services',
    'third_party_apis': 'Third-party APIs and software', 'security_testing': 'Security testing',
    'maintenance': 'Post-launch maintenance',
}

# Records PSL carries forward from the bid into the SOW (PSL's SOW process note), by evidence kind, in plain words.
CARRIED = [('requirements', 'Requirements'), ('prd', 'Approved proposal / PRD'), ('sow', 'Scope, deliverables, assumptions and exclusions'),
           ('engineering_estimate', 'Technical solution and engineering estimate'),
           ('security_estimate', 'Security framework and estimate'), ('plan', 'Timeline, resources and dependencies'),
           ('scope_baseline', 'Agreed scope baseline'), ('contract', 'Contractual obligations and acceptance criteria'),
           ('client_feedback', 'Client feedback'), ('change_request', 'Change requests')]
SOURCE_CHARS = 6000



# The organisation's office address. PSL's is permanent (design engineer, 5 Dec 2026): it is not typed anywhere, it is
# recorded for the organisation from this constant when the organisation is started
# (apps/policy/organisation_rules.record_address, `manage.py record_organisation_address`).
OFFICE_ADDRESSES = {'psl': '10B Admiralty Way, Lagos'}


def office_address(case):
    row = OrganisationDetails.objects.filter(tenant=case.tenant, synthetic=case.synthetic).order_by('-pk').first()
    return row.office_address if row else None


@transaction.atomic
def set_office_address(actor, case_id, address):
    """Record the organisation's office address on its home workspace (a change is a new row)."""
    from apps.policy.organisation_rules import current_set

    case = lock_case(actor, case_id, 'policy.configure')
    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None or rule_set.home_id != case.pk:
        raise ValidationError('Set the office address on the organisation’s home workspace.')
    from .commercial_stations import _clean
    text = _clean(address, 300, 'the office address')
    if office_address(case) == text:
        return OrganisationDetails.objects.filter(tenant=case.tenant, synthetic=case.synthetic).order_by('-pk').first()
    row = OrganisationDetails.objects.create(tenant=case.tenant, synthetic=case.synthetic, office_address=text, actor=actor)
    event(actor, case, 'organisation.office_address_recorded', details=row.pk)
    bump(case)
    return row


# What the SOW reads.

def names(case):
    """(client name, project name) from the project's client contact record and title ("Client · product")."""
    from apps.core.models import ClientContactRevision

    contact = ClientContactRevision.objects.filter(case=case, purpose='project').order_by('-number').first()
    title = case.title.strip()
    client, _, product = title.partition(' · ')
    return (contact.client_name if contact else client.strip()) or title, (product.strip() or title)


def _number(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return number if number.is_finite() else None


def money(currency, amount):
    """'₦20,790,000' or '₦20,790,000.50': the sign (or code) and the amount with separators."""
    sign = CURRENCY_SIGNS.get(currency or '', (currency or '') + ' ')
    negative = amount < 0
    rounded = abs(amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    whole, _, cents = format(rounded, 'f').partition('.')
    cents = cents.rstrip('0')
    text = ('-' if negative else '') + format(int(whole), ',') + ('.' + cents.ljust(2, '0') if cents else '')
    return sign + text


def price(revision):
    """(currency, total as Decimal) the client pays: the approved proposal's price after any client discount, or None."""
    from .proposal_discount import current as discount, figures

    agreed = discount(revision)
    values = figures(revision, agreed.kind, agreed.value) if agreed else figures(revision)
    total = _number(values.get('price_after'))
    if total is None or total <= 0 or not values.get('currency'):
        return None
    return values['currency'], total


def included(revision):
    """The costing's team roles and running costs that have days or amounts, by plain name, each Included."""
    from .project_rates import card_roles
    from .proposal_discount import bound_run

    run = bound_run(revision)
    if run is None:
        return []
    roles, _ = card_roles(run.rule)
    role_names = {key: name for key, name, _ in roles}
    out = []
    for row in run.inputs if isinstance(run.inputs, list) else []:
        key, value = str(row.get('key', '')), _number(row.get('value'))
        if value is None or value <= 0:
            continue
        kind, _, name = key.partition(':')
        if kind == 'days':
            out.append(role_names.get(name) or name.replace('_', ' ').capitalize())
        elif kind == 'running':
            out.append(RUNNING_NAMES.get(name) or name.replace('_', ' ').capitalize())
    return [{'item': item, 'status': 'Included'} for item in dict.fromkeys(out)]


def carried_forward(actor, case, revision):
    """The records carried forward from the received bid into this project, as the agent and the PM read them.

    [{'key', 'label', 'evidence_id' (or None), 'text'}]: the received bid's original document, the proposal's sources and the
    latest readable record of each kind PSL carries forward. Private records stay out.
    """
    from django.core.exceptions import PermissionDenied
    from .bid_sharing import available, original_document_text
    rows = []
    try:
        # The bid as the reader may open it (its sharing state included); none when they may not.
        bid = available(actor, case).filter(case=case).first()
    except PermissionDenied:
        bid = None
    if bid is not None:
        text = original_document_text(actor, bid) if bid.current_intake_id else ''
        if text:
            rows.append({'key': 'bid_document', 'label': 'Received bid: the client’s original document', 'evidence_id': None,
                         'text': text[:SOURCE_CHARS]})
        if bid.current_intake_id and bid.current_intake.note:
            rows.append({'key': 'bid_intake', 'label': 'Received bid: intake note', 'evidence_id': None,
                         'text': bid.current_intake.note[:SOURCE_CHARS]})
    seen = set()
    ids = [pk for pk in (revision.sources or {}).values() if isinstance(pk, int)] + [revision.context_id] if revision else []
    pinned = {e.kind: e for e in public_evidence(Evidence.objects.filter(case=case, pk__in=ids))}
    for kind, label in CARRIED:
        evidence = pinned.get(kind) or public_evidence(Evidence.objects.filter(case=case, kind=kind)).order_by('-version').first()
        if evidence is None or evidence.pk in seen:
            continue
        seen.add(evidence.pk)
        rows.append({'key': kind, 'label': label, 'evidence_id': evidence.pk, 'text': evidence.body[:SOURCE_CHARS]})
    return rows


def preparer(user):
    return {'name': (user.get_full_name() or '').strip(), 'email': (user.email or '').strip()}


def records(revision):
    """The line's records the SOW is drafted from: scope, estimates, billing split and overview (None when missing)."""
    from . import commercial_stations as st
    case = revision.dossier.case
    return {'scope': st.current_scope(case), 'estimates': st.current_estimates(case), 'split': st.current_split(revision),
            'narrative': st.current_narrative(revision)}


def blockers(case, revision):
    """Everything that stops the SOW, each in words that say what to add; [] when it can be drafted."""
    if revision is None:
        return ['No proposal is ready yet.']
    found = []
    r = records(revision)
    if r['scope'] is None:
        found.append('Confirm the scope (deliverables, modules, out of scope) on the Costing line.')
    if r['estimates'] is None or (r['scope'] is not None and r['estimates'].scope_id != r['scope'].pk) or not r['estimates'].payload.get('milestones'):
        found.append('Record the estimates and milestones for the current scope.')
    if r['split'] is None:
        found.append('Propose the billing split on the commercial proposal.')
    if r['narrative'] is None:
        found.append('Check and save the SOW overview and objectives.')
    if price(revision) is None:
        found.append('The proposal has no known price, so the SOW cannot state the total. Complete the costing first.')
    if not included(revision):
        found.append('The costing lists no team roles or running costs, so the SOW cannot say what is included.')
    pm = r['narrative'].actor if r['narrative'] else None
    if pm is not None:
        who = preparer(pm)
        if not who['name'] or not who['email']:
            found.append(f'Add a full name and an email address to the PM’s account ({pm.username}); the SOW says who prepared it.')
    if not office_address(case):
        found.append('The organisation’s office address is not recorded yet; the SOW prints it under “Prepared by”. '
                     'Ask the administrator to record it (manage.py record_organisation_address).')
    return found


def build(case, revision, *, on=None):
    """The PSL-layout SOW (structured, every section) for this approved proposal and the line's records."""
    found = blockers(case, revision)
    if found:
        raise ValidationError(found)
    r = records(revision)
    scope, estimates, split, narrative = (r[k].payload for k in ('scope', 'estimates', 'split', 'narrative'))
    currency, total = price(revision)
    client, project = names(case)
    on = on or timezone.localdate()
    milestones = estimates['milestones']
    weeks = max(row['end_week'] for row in milestones)
    who = preparer(r['narrative'].actor)
    sections = ['Overview', 'Project Objective', 'Scope Deliverables', 'Core Functional Modules', 'Timeline', 'Pricing', 'Summary']
    return {
        'layout': LAYOUT, 'template_label': TEMPLATE_LABEL,
        'cover': {'month': f'{on:%B %Y}', 'title': 'Scope of Work', 'brief': narrative['brief'], 'client': client, 'project': project},
        'contents': [{'number': f'{i:02d}', 'title': title} for i, title in enumerate(sections, 1)],
        'overview': narrative['overview'],
        'objectives': narrative['objectives'],
        'design_deliverables': scope['design_deliverables'],
        'development_deliverables': scope['development_deliverables'],
        'modules': scope['modules'],
        'timeline': {'weeks': weeks, 'milestones': milestones},
        'pricing': {'currency': currency, 'total': format(total, 'f'), 'total_text': money(currency, total),
                    'note': PRICE_NOTE.format(currency=CURRENCY_NAMES.get(currency, currency)),
                    'billing_stages': split['billing_stages'], 'included': included(revision)},
        'governance': GOVERNANCE,
        'summary': {'total_text': money(currency, total), 'duration': f'{weeks} week' + ('s' if weeks != 1 else ''),
                    'delay_clause': DELAY_CLAUSE, 'billing_stages': split['billing_stages'],
                    'milestones': [row['name'] for row in milestones],
                    'out_of_scope': [EXTENSION_NOTE, *scope['out_of_scope']]},
        'acknowledgement': {'client': client, 'fields': ['Name', 'Designation', 'Date', 'Signature']},
        'prepared_by': {'name': who['name'], 'organisation': ORGANISATION, 'email': who['email'], 'office': office_address(case)},
        'proposal': {'id': revision.pk, 'number': revision.number}, 'prepared_on': on.isoformat(),
        'records': {k: r[k].pk for k in r},
    }


def _items(rows):
    return '\n'.join(f'{i:02d}. {row["title"]}: {row["description"]}' for i, row in enumerate(rows, 1))


def submission_fields(document, revision):
    """The controlled document's sections, written from the PSL-layout SOW, each cited to its records."""
    r = records(revision)
    narrative, scope, estimates = r['narrative'], r['scope'], r['estimates']
    cites = sorted({narrative.evidence_id, scope.evidence_id, revision.context_id, *narrative.payload['source_ids'], *scope.payload['source_ids']})
    d = document
    stages = '\n'.join(f'{row["percent"]}% {row["name"]}: {row["trigger"]}' for row in d['pricing']['billing_stages'])
    milestones = '\n'.join(f'{row["name"]}: week {row["start_week"]}' + (f' to week {row["end_week"]}' if row['end_week'] != row['start_week'] else '')
                           for row in d['timeline']['milestones'])
    scope_text = [f'Design deliverables\n{_items(d["design_deliverables"])}' if d['design_deliverables'] else '',
                  f'Development deliverables\n{_items(d["development_deliverables"])}' if d['development_deliverables'] else '',
                  f'Core functional modules\n{_items(d["modules"])}',
                  'Out of scope\n' + '\n'.join('- ' + item for item in d['summary']['out_of_scope'])]
    governance = '\n'.join(f'{row["title"]}: {row["description"]}' for row in d['governance'])
    who = d['prepared_by']
    own = [scope.evidence_id]
    return {
        'executive_summary': {'text': f'{d["cover"]["brief"]}\n\nProject overview\n{d["overview"]}\n\nProject objectives\n{_items(d["objectives"])}', 'evidence_ids': cites},
        'scope': {'text': '\n\n'.join(part for part in scope_text if part), 'evidence_ids': sorted({scope.evidence_id, *scope.payload['source_ids']})},
        'timeline': {'text': f'Duration: {d["summary"]["duration"]}\n{milestones}\n\n{DELAY_CLAUSE}', 'evidence_ids': [estimates.evidence_id]},
        'commercial_terms': {'text': f'Total cost: {d["pricing"]["total_text"]}. {d["pricing"]["note"]}\n\nBilling structure\n{stages}\n\nIncluded\n'
                             + '\n'.join(f'{row["item"]}: {row["status"]}' for row in d['pricing']['included']), 'evidence_ids': [revision.context_id]},
        'risks': {'text': f'{EXTENSION_NOTE} {DELAY_CLAUSE}', 'evidence_ids': own},
        'dependencies': {'text': 'The timeline depends on the client’s deliverables arriving when planned. ' + DELAY_CLAUSE, 'evidence_ids': [estimates.evidence_id]},
        'status': {'text': f'Prepared from commercial proposal {revision.number} for the client’s acknowledgement. '
                           'Signed and sealed by an authorised representative of ' + d['acknowledgement']['client'] + '.', 'evidence_ids': [narrative.evidence_id]},
        'next_steps': {'text': f'Communication and governance\n{governance}\n\nPrepared by {who["name"]}, {who["organisation"]}, '
                               f'{who["email"]}, {who["office"]}.', 'evidence_ids': [narrative.evidence_id]},
    }


def is_psl_layout(template):
    return template.definition.get('layout') == LAYOUT


def bind(version, revision, document):
    r = records(revision)
    return SowDocument.objects.create(version=version, scope=r['scope'], estimates=r['estimates'], split=r['split'],
                                      narrative=r['narrative'], payload=document, sha256=digest(document))


def for_version(version):
    return SowDocument.objects.filter(version=version).first() if version else None


# Organisation setup: PSL's template.

def load_template(actor, case, evidence=None):
    """Register PSL's SOW template (version 1 of PSL's layout) on a project when it has none; returns it or None."""
    from apps.documents.controlled import register_template
    from apps.documents.models import Template

    existing = Template.objects.filter(case=case, definition__layout=LAYOUT).order_by('-version').first()
    if existing:
        return None
    case.refresh_from_db(fields=['revision'])
    if evidence is None:
        evidence = add_evidence(actor, case.pk, 'policy_decision',
                                f'{TEMPLATE_LABEL}. The layout PSL uses for every client statement of work.',
                                'psl-sow-template/v1')
        case.refresh_from_db(fields=['revision'])
    return register_template(actor, case.pk, TEMPLATE_NAME, DEFINITION, evidence.pk, case.revision)


def client_of(case):
    """The client's name before any contact is recorded: the client in the project's title ("Client · product"), else the bid's
    prospect name; None when neither is recorded."""
    from .rfp_models import RFPIntakeSourceContext

    client, separator, _ = case.title.partition(' · ')
    if separator and client.strip():
        return client.strip()
    seen = (RFPIntakeSourceContext.objects.filter(intake__rfp__case=case).exclude(prospect_name__isnull=True).exclude(prospect_name='')
            .order_by('-pk').values_list('prospect_name', flat=True).first())
    return seen.strip() if seen else None


def signed_price(actor, case, action='finance.read'):
    """The price of the proposal behind the current signed baseline, for the people who may read the project's money; or None.

    The signed SOW's total is the approved proposal's price after any client discount. This reads the proposal itself, so it holds
    before a SOW document was kept as a separate record. `stages` is the number of billing stages in its split (None when unknown).
    Read only; an unknown price is None, never zero."""
    from .commercial_models import BaselineAdoption
    from .models import Baseline

    require(actor, case, action)
    baseline = Baseline.objects.filter(case=case).first()
    if baseline is None or baseline.signed_id is None:
        return None
    adoption = (BaselineAdoption.objects.filter(revision__dossier__case=case, response__evidence_id=baseline.signed_id)
                .select_related('revision').order_by('-pk').first())
    if adoption is None:
        return None
    known = price(adoption.revision)
    if known is None:
        return None
    split = records(adoption.revision)['split']
    rows = split.payload.get('billing_stages') if split else None
    # 10 Dec 2026 (finding 43): each stage's amount is its share of the signed price, the last stage taking the rounding (as Costing's
    # Client signs station shows it). Read only; no stage terms or invoices are created from it.
    amounts, given = [], Decimal('0.00')
    for i, row in enumerate(rows or []):
        amount = known[1] - given if i == len(rows) - 1 else (known[1] * Decimal(row['percent']) / 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        given += amount
        amounts.append({'name': row['name'], 'percent': row['percent'], 'trigger': row['trigger'], 'amount': amount})
    return {'currency': known[0], 'total': format(known[1], 'f'), 'stages': len(rows) if rows else None,
            'split': amounts, 'signed_id': baseline.signed_id, 'signed_at': baseline.signed.created_at}


# Finance reads the signed SOW's stages.

def signed_billing_stages(actor, case):
    """The billing stages of the SOW behind the current signed baseline, for Finance to set up billing from; or None.

    Read only: nothing here creates billing stages or invoices.
    """
    from .commercial_models import BaselineAdoption, CommercialDocumentBinding
    from .models import Baseline

    require(actor, case, 'finance.read')
    baseline = Baseline.objects.filter(case=case).first()
    if baseline is None or baseline.signed_id is None:
        return None
    adoption = (BaselineAdoption.objects.filter(revision__dossier__case=case, response__evidence_id=baseline.signed_id)
                .select_related('revision').order_by('-pk').first())
    if adoption is None:
        return None
    binding = (CommercialDocumentBinding.objects.filter(revision=adoption.revision).select_related('version')
               .order_by('-pk').first())
    document = for_version(binding.version) if binding else None
    if document is None:
        return None
    pricing = document.payload['pricing']
    total = Decimal(pricing['total'])
    stages = list(pricing['billing_stages'])
    rows = []
    allocated = Decimal('0.00')
    for idx, row in enumerate(stages):
        if idx == len(stages) - 1:
            amount = (total - allocated).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            amount = (total * Decimal(row['percent']) / 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            allocated += amount
        rows.append({**row, 'amount': format(amount, 'f')})
    return {'currency': pricing['currency'], 'total': pricing['total'], 'stages': rows, 'version_id': binding.version_id,
            'proposal_number': adoption.revision.number}


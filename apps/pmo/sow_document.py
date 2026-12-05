"""The client statement of work in PSL's own Scope of Work layout (design engineer, 5 Dec 2026).

PSL's sample ("Sample Scope of Work.pptx", the NGX project) sets the sections: cover, contents, project overview, project
objectives, scope deliverables (design and development), core functional modules, timeline (weeks and a week-by-week
milestone chart), pricing, communication and governance, engagement summary (with the delay clause and what is out of
scope), the client's acknowledgement and who prepared it.

Where each value comes from (nothing here invents a business value):

* overview, objectives, deliverables and modules: the PM's SOW inputs, usually drafted by the agent from the won bid's
  document, the requirements and the PM's scope (apps/agents/sow_writer.py), cited to those records; the PM checks them
  and the controlled document review checks the whole SOW before it goes out;
* the total: the approved proposal's price (after any discount agreed with the client), never recomputed here; the client
  sees the price only, never cost, contingency or margin;
* billing stages: entered by the PM on the proposal version (name, percentage, when it is billed), adding up to 100%.
  They are part of what the commercial approvals approve: once anyone has decided on the proposal they cannot change;
  a revised proposal carries new stages. Finance reads the signed SOW's stages as its source; nothing here makes invoices;
* timeline: the PM's milestones with their start and end weeks (the agent may propose them from the plan and estimates);
* out of scope: the PM's list (the agent may propose it from the bid);
* included items: the costing's team roles and running costs that have days or amounts, by name, each "Included";
* prepared by: the PM's name and email from their account and the organisation's office address from Setup.

Anything missing stops the SOW with a message that says what to add.
"""
import json
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.services import add_evidence, bump, event, lock_case
from apps.documents.contracts import digest
from apps.identity.services import require
from apps.policy.services import decision_authority

from .sow_models import OrganisationDetails, SowDocument, SowInputs

LAYOUT = 'psl_sow_v1'
TEMPLATE_NAME = 'Scope of Work (PSL layout)'
TEMPLATE_LABEL = "PSL's Scope of Work layout, version 1 (from PSL's sample SOW, 5 Dec 2026)"
SECTIONS = ['executive_summary', 'scope', 'timeline', 'commercial_terms', 'risks', 'dependencies', 'status', 'next_steps']
DEFINITION = {'document_type': 'sow', 'layout': LAYOUT, 'required_fields': SECTIONS, 'audience_fields': {'client': SECTIONS}}
EVIDENCE_KIND = 'sow_inputs'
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
RUNNING_NAMES = {'infrastructure': 'Infrastructure and hosting', 'qa_operations': 'Quality assurance operations', 'ai': 'AI services'}

LIMITS = {'brief': 300, 'overview': 3000, 'title': 120, 'description': 400, 'item': 160, 'trigger': 160}
COUNTS = {'objectives': (1, 6), 'design_deliverables': (0, 6), 'development_deliverables': (0, 6), 'modules': (1, 8),
          'milestones': (1, 14), 'billing_stages': (1, 6), 'out_of_scope': (1, 14)}
MAX_WEEKS = 52
PERCENT = re.compile(r'^\d{1,3}(\.\d{1,2})?$')

# Records PSL carries forward from the bid into the SOW (PSL's SOW process note), by evidence kind, in plain words.
CARRIED = [('requirements', 'Requirements'), ('prd', 'Approved proposal / PRD'), ('sow', 'Scope, deliverables, assumptions and exclusions'),
           ('engineering_estimate', 'Technical solution and engineering estimate'),
           ('security_estimate', 'Security framework and estimate'), ('plan', 'Timeline, resources and dependencies'),
           ('scope_baseline', 'Agreed scope baseline'), ('contract', 'Contractual obligations and acceptance criteria'),
           ('client_feedback', 'Client feedback'), ('change_request', 'Change requests')]
SOURCE_CHARS = 6000


def _clean(value, limit, what):
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f'Enter {what}.')
    text = ' '.join(value.split()) if limit <= LIMITS['description'] else value.strip()
    if len(text) > limit:
        raise ValidationError(f'Keep {what} to {limit} characters or fewer.')
    return text


def _list(value, key, what):
    low, high = COUNTS[key]
    items = value.get(key) or []
    if not isinstance(items, list):
        raise ValidationError(f'Enter {what} as a list.')
    if len(items) < low:
        raise ValidationError(f'Add at least {low} {what}.' if low > 1 else f'Add {what}.')
    if len(items) > high:
        raise ValidationError(f'Keep {what} to {high} or fewer.')
    return items


def _titled(value, key, what):
    rows = []
    for index, row in enumerate(_list(value, key, what), 1):
        if not isinstance(row, dict):
            raise ValidationError(f'{what.capitalize()} {index}: enter a title and a description.')
        rows.append({'title': _clean(row.get('title'), LIMITS['title'], f'a title for {what} {index}'),
                     'description': _clean(row.get('description'), LIMITS['description'], f'a description for {what} {index}')})
    return rows


def percent(value):
    """A billing percentage as a Decimal (two places at most, more than 0, at most 100), or a ValidationError."""
    text = str(value).strip() if isinstance(value, (str, int)) and not isinstance(value, bool) else ''
    if not PERCENT.fullmatch(text):
        raise ValidationError('Enter each billing percentage as a number such as 30 or 12.5.')
    number = Decimal(text)
    if not 0 < number <= 100:
        raise ValidationError('Each billing percentage must be more than 0 and at most 100.')
    return number


def checked_stages(stages):
    """Billing stages in canonical form; they must add up to exactly 100%."""
    rows, total = [], Decimal(0)
    for index, row in enumerate(stages, 1):
        if not isinstance(row, dict):
            raise ValidationError(f'Billing stage {index}: enter a name, a percentage and when it is billed.')
        share = percent(row.get('percent'))
        total += share
        rows.append({'name': _clean(row.get('name'), LIMITS['item'], f'a name for billing stage {index}'),
                     'percent': format(share.normalize(), 'f') if share == share.to_integral() else format(share, 'f'),
                     'trigger': _clean(row.get('trigger'), LIMITS['trigger'], f'when billing stage {index} is billed')})
    if total != 100:
        raise ValidationError(f'The billing stages add up to {format(total.normalize(), "f")}%; they must add up to exactly 100%.')
    return rows


def checked_milestones(milestones):
    rows = []
    for index, row in enumerate(milestones, 1):
        if not isinstance(row, dict):
            raise ValidationError(f'Milestone {index}: enter a name and its start and end weeks.')
        name = _clean(row.get('name'), LIMITS['item'], f'a name for milestone {index}')
        start, end = row.get('start_week'), row.get('end_week')
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= MAX_WEEKS:
            raise ValidationError(f'{name}: enter a start week and an end week from 1 to {MAX_WEEKS}, the end not before the start.')
        rows.append({'name': name, 'start_week': start, 'end_week': end})
    return rows


def checked_inputs(value):
    """The PM's SOW inputs in canonical form, or a ValidationError naming the first thing to fix."""
    if not isinstance(value, dict):
        raise ValidationError('Enter the SOW details.')
    sources = value.get('source_ids') or []
    if not isinstance(sources, list) or len(sources) > 20 or any(type(pk) is not int or pk < 1 for pk in sources):
        raise ValidationError('Cite at most 20 project records.')
    out = {
        'brief': _clean(value.get('brief'), LIMITS['brief'], 'a one-line brief for the cover'),
        'overview': _clean(value.get('overview'), LIMITS['overview'], 'the project overview'),
        'objectives': _titled(value, 'objectives', 'project objectives'),
        'design_deliverables': _titled(value, 'design_deliverables', 'design deliverables'),
        'development_deliverables': _titled(value, 'development_deliverables', 'development deliverables'),
        'modules': _titled(value, 'modules', 'core functional modules'),
        'milestones': checked_milestones(_list(value, 'milestones', 'milestones')),
        'billing_stages': checked_stages(_list(value, 'billing_stages', 'billing stages')),
        'out_of_scope': [_clean(item, LIMITS['item'], f'out-of-scope item {index}')
                         for index, item in enumerate(_list(value, 'out_of_scope', 'out-of-scope items'), 1)],
        'source_ids': sorted(set(sources)),
        'drafted_by_agent': value.get('drafted_by_agent') is True,
    }
    if not out['design_deliverables'] and not out['development_deliverables']:
        raise ValidationError('Add at least one design or development deliverable.')
    return out


def current(revision):
    """The SOW inputs in force on this proposal version: the newest row nothing replaces, or None."""
    if revision is None:
        return None
    return (SowInputs.objects.filter(revision=revision, successor__isnull=True).select_related('actor', 'evidence')
            .order_by('-pk').first())


def stages_locked(revision):
    return revision.decisions.exists()


@transaction.atomic
def record(actor, case_id, revision_id, value, operation_key, expected, predecessor_id=None):
    """The PM records the SOW inputs on the current proposal version (a change is a new row naming the one it replaces)."""
    from . import commercial
    from .commercial_models import BaselineAdoption, CommercialDocumentBinding
    from .models import RFPResponse

    case = lock_case(actor, case_id, 'commercial.prepare')
    payload = checked_inputs(value)
    old = SowInputs.objects.filter(operation_key=operation_key).first()
    if old:
        if (old.actor_id, old.revision_id, old.payload, old.predecessor_id) != (actor.pk, revision_id, payload, predecessor_id):
            raise ValidationError('IDEMPOTENCY_CONFLICT: this request was already used for different SOW details.')
        return old
    if case.revision != expected:
        raise ValidationError('Stale revision; refresh before retrying')
    require(actor, case, 'evidence.add')
    authority = decision_authority(actor, case, 'PM')
    revision = commercial.current_revision(case, revision_id)
    if RFPResponse.objects.filter(commercial=revision).exists():
        raise ValidationError('A bid response is not a project SOW.')
    if commercial.terminal(revision) or BaselineAdoption.objects.filter(revision=revision).exists():
        raise ValidationError('This proposal is closed; a revised proposal carries new SOW details.')
    if CommercialDocumentBinding.objects.filter(revision=revision).exists():
        raise ValidationError('The SOW is already drafted from this proposal; a revised proposal carries new SOW details.')
    in_force = current(revision)
    if (in_force.pk if in_force else None) != predecessor_id:
        raise ValidationError('STALE_VERSION: the SOW details on this proposal changed; refresh and try again.')
    if stages_locked(revision) and (in_force is None or in_force.payload['billing_stages'] != payload['billing_stages']):
        raise ValidationError('The billing stages are part of the commercial approval, and approvals have started on this '
                              'proposal. Prepare a revised proposal to change them.')
    cited = list(public_evidence(Evidence.objects.filter(case=case, pk__in=payload['source_ids'])).values_list('pk', flat=True))
    if len(cited) != len(payload['source_ids']):
        raise ValidationError('Cite only this project’s readable records.')
    evidence = add_evidence(actor, case.pk, EVIDENCE_KIND, json.dumps(
        {'kind': EVIDENCE_KIND, 'revision_id': revision.pk, 'inputs': payload}, sort_keys=True), f'psl-sow-inputs/v1:{revision.pk}')
    row = SowInputs.objects.create(revision=revision, payload=payload, sha256=digest(payload), evidence=evidence,
                                   predecessor=in_force, operation_key=operation_key, actor=actor)
    event(actor, case, 'commercial.sow_inputs_recorded', revision=revision.pk, inputs=row.pk, sha256=row.sha256,
          authority=authority, replaces=in_force.pk if in_force else None, drafted_by_agent=payload['drafted_by_agent'])
    case.refresh_from_db(fields=['revision'])
    bump(case)
    return row


# The organisation's office address (Setup).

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
    """'₦20,790,000' or '₦20,790,000.50': the sign (or code) and the amount with separators, no rounding."""
    sign = CURRENCY_SIGNS.get(currency or '', (currency or '') + ' ')
    whole, _, cents = format(amount, 'f').partition('.')
    cents = cents.rstrip('0')
    text = format(int(whole), ',') + ('.' + (cents + '0')[:2] if cents else '')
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


def won_bid(case):
    from .models import RFPDisposition
    row = (RFPDisposition.objects.filter(rfp__case=case, kind='route_a', outcome__result='won')
           .select_related('rfp__current_intake').order_by('-pk').first())
    return row.rfp if row else None


def carried_forward(actor, case, revision):
    """The records carried forward from the won bid into this project, as the agent and the PM read them.

    [{'key', 'label', 'evidence_id' (or None), 'text'}]: the won bid's original document, the proposal's sources and the
    latest readable record of each kind PSL carries forward. Private records stay out.
    """
    rows = []
    bid = won_bid(case)
    if bid is not None:
        from .bid_sharing import original_document_text
        text = original_document_text(actor, bid) if bid.current_intake_id else ''
        if text:
            rows.append({'key': 'bid_document', 'label': 'Won bid: the client’s original document', 'evidence_id': None,
                         'text': text[:SOURCE_CHARS]})
        if bid.current_intake_id and bid.current_intake.note:
            rows.append({'key': 'bid_intake', 'label': 'Won bid: received bid note', 'evidence_id': None,
                         'text': bid.current_intake.note[:SOURCE_CHARS]})
    seen = set()
    ids = [pk for pk in (revision.sources or {}).values() if isinstance(pk, int)] + ([revision.context_id] if revision else [])
    pinned = {e.kind: e for e in public_evidence(Evidence.objects.filter(case=case, pk__in=ids))}
    for kind, label in CARRIED:
        evidence = pinned.get(kind) or public_evidence(Evidence.objects.filter(case=case, kind=kind)).order_by('-version').first()
        if evidence is None or evidence.pk in seen:
            continue
        seen.add(evidence.pk)
        rows.append({'key': kind, 'label': label, 'evidence_id': evidence.pk, 'text': evidence.body[:SOURCE_CHARS]})
    return rows


def preparer(inputs):
    user = inputs.actor
    return {'name': (user.get_full_name() or '').strip(), 'email': (user.email or '').strip()}


def blockers(case, revision, inputs):
    """Everything that stops the SOW, each in words that say what to add; [] when it can be drafted."""
    found = []
    if revision is None:
        return ['No proposal is ready yet.']
    if inputs is None:
        return ['Enter the SOW details: overview, objectives, deliverables, modules, milestones, billing stages and what is out of scope.']
    if price(revision) is None:
        found.append('The proposal has no known price, so the SOW cannot state the total. Complete the costing first.')
    if not included(revision):
        found.append('The costing lists no team roles or running costs, so the SOW cannot say what is included.')
    who = preparer(inputs)
    if not who['name'] or not who['email']:
        found.append(f'Add a full name and an email address to the account of the PM who entered the SOW details '
                     f'({inputs.actor.username}); the SOW says who prepared it.')
    if not office_address(case):
        found.append('Add the organisation’s office address in Setup; the SOW prints it under “Prepared by”.')
    return found


def _weeks(milestones):
    return max(row['end_week'] for row in milestones)


def build(case, revision, inputs, *, on=None):
    """The PSL-layout SOW (structured, every section) for this approved proposal and its SOW inputs."""
    found = blockers(case, revision, inputs)
    if found:
        raise ValidationError(found)
    value = inputs.payload
    currency, total = price(revision)
    client, project = names(case)
    on = on or timezone.localdate()
    weeks = _weeks(value['milestones'])
    who = preparer(inputs)
    sections = ['Overview', 'Project Objective', 'Scope Deliverables', 'Core Functional Modules', 'Timeline', 'Pricing', 'Summary']
    return {
        'layout': LAYOUT, 'template_label': TEMPLATE_LABEL,
        'cover': {'month': f'{on:%B %Y}', 'title': 'Scope of Work', 'brief': value['brief'], 'client': client, 'project': project},
        'contents': [{'number': f'{i:02d}', 'title': title} for i, title in enumerate(sections, 1)],
        'overview': value['overview'],
        'objectives': value['objectives'],
        'design_deliverables': value['design_deliverables'],
        'development_deliverables': value['development_deliverables'],
        'modules': value['modules'],
        'timeline': {'weeks': weeks, 'milestones': value['milestones']},
        'pricing': {'currency': currency, 'total': format(total, 'f'), 'total_text': money(currency, total),
                    'note': PRICE_NOTE.format(currency=CURRENCY_NAMES.get(currency, currency)),
                    'billing_stages': value['billing_stages'], 'included': included(revision)},
        'governance': GOVERNANCE,
        'summary': {'total_text': money(currency, total), 'duration': f'{weeks} week' + ('s' if weeks != 1 else ''),
                    'delay_clause': DELAY_CLAUSE, 'billing_stages': value['billing_stages'],
                    'milestones': [row['name'] for row in value['milestones']],
                    'out_of_scope': [EXTENSION_NOTE, *value['out_of_scope']]},
        'acknowledgement': {'client': client, 'fields': ['Name', 'Designation', 'Date', 'Signature']},
        'prepared_by': {'name': who['name'], 'organisation': ORGANISATION, 'email': who['email'], 'office': office_address(case)},
        'proposal': {'id': revision.pk, 'number': revision.number}, 'inputs': inputs.pk, 'prepared_on': on.isoformat(),
    }


def _items(rows):
    return '\n'.join(f'{i:02d}. {row["title"]}: {row["description"]}' for i, row in enumerate(rows, 1))


def submission_fields(document, inputs, revision):
    """The controlled document's sections, written from the PSL-layout SOW, each cited to its records."""
    cites = sorted({inputs.evidence_id, revision.context_id, *inputs.payload['source_ids']})
    own = [inputs.evidence_id]
    d = document
    stages = '\n'.join(f'{row["percent"]}% {row["name"]}: {row["trigger"]}' for row in d['pricing']['billing_stages'])
    milestones = '\n'.join(f'{row["name"]}: week {row["start_week"]}' + (f' to week {row["end_week"]}' if row['end_week'] != row['start_week'] else '')
                           for row in d['timeline']['milestones'])
    scope = [f'Design deliverables\n{_items(d["design_deliverables"])}' if d['design_deliverables'] else '',
             f'Development deliverables\n{_items(d["development_deliverables"])}' if d['development_deliverables'] else '',
             f'Core functional modules\n{_items(d["modules"])}',
             'Out of scope\n' + '\n'.join('- ' + item for item in d['summary']['out_of_scope'])]
    governance = '\n'.join(f'{row["title"]}: {row["description"]}' for row in d['governance'])
    who = d['prepared_by']
    return {
        'executive_summary': {'text': f'{d["cover"]["brief"]}\n\nProject overview\n{d["overview"]}\n\nProject objectives\n{_items(d["objectives"])}', 'evidence_ids': cites},
        'scope': {'text': '\n\n'.join(part for part in scope if part), 'evidence_ids': cites},
        'timeline': {'text': f'Duration: {d["summary"]["duration"]}\n{milestones}\n\n{DELAY_CLAUSE}', 'evidence_ids': own},
        'commercial_terms': {'text': f'Total cost: {d["pricing"]["total_text"]}. {d["pricing"]["note"]}\n\nBilling structure\n{stages}\n\nIncluded\n'
                             + '\n'.join(f'{row["item"]}: {row["status"]}' for row in d['pricing']['included']), 'evidence_ids': [*own, revision.context_id]},
        'risks': {'text': f'{EXTENSION_NOTE} {DELAY_CLAUSE}', 'evidence_ids': own},
        'dependencies': {'text': 'The timeline depends on the client’s deliverables arriving when planned. ' + DELAY_CLAUSE, 'evidence_ids': own},
        'status': {'text': f'Prepared from commercial proposal {revision.number} for the client’s acknowledgement. '
                           'Signed and sealed by an authorised representative of ' + d['acknowledgement']['client'] + '.', 'evidence_ids': own},
        'next_steps': {'text': f'Communication and governance\n{governance}\n\nPrepared by {who["name"]}, {who["organisation"]}, '
                               f'{who["email"]}, {who["office"]}.', 'evidence_ids': own},
    }


def is_psl_layout(template):
    return template.definition.get('layout') == LAYOUT


def bind(version, inputs, document):
    return SowDocument.objects.create(version=version, inputs=inputs, payload=document, sha256=digest(document))


def for_version(version):
    return SowDocument.objects.filter(version=version).select_related('inputs').first() if version else None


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
    rows = [{**row, 'amount': format((total * Decimal(row['percent']) / 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), 'f')}
            for row in pricing['billing_stages']]
    return {'currency': pricing['currency'], 'total': pricing['total'], 'stages': rows, 'version_id': binding.version_id,
            'proposal_number': adoption.revision.number}


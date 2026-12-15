"""Native review, price discussion and versioned pack on existing bid responses."""
import re

from django.core.exceptions import ValidationError

from apps.core.factory_api import bid_pricing, bid_review, commands, reviews
from apps.identity.services import can
from apps.pmo import bid_negotiation, rfp_submission_pack as packs
from apps.workflows import factory_rfp, factory_rfp_submission_pack

from .chat_line_actions import VERDICTS, recorded
from .chat_line_bid_answers import number
from .chat_line_bid_prices import PRICES, amount, facts
from .chat_line_reviews import decision, show, versions
from .chat_line_tools import Unavailable, invoke, normal

CHECK = 'Show bid review'
PACK = 'Save bid pack'
REQUEST = 'Request bid pack review'
PRICING = {'set_quote': 'Set bid quote', 'request': 'Request bid discount', 'counter': 'Counter bid discount',
           'accept': 'Accept bid discount', 'apply': 'Apply bid discount', 'return': 'Return bid discount'}
ACTIONS = {
    'bid_review': r'(?:show|read|review|check) (?:me )?(?:this |the |my )?(?:bid|rfp) (?:response|approvals?|review|pack(?! pdf)|discount)',
    'bid_pack': r'(?:save|edit|update|prepare) (?:the |a )?(?:bid|rfp) (?:submission )?pack',
    'request_pack': r'(?:request (?:a |the )?(?:bid|rfp) (?:pack )?review|submit (?:the |a )?(?:bid|rfp) pack for review)',
    **{'quote_' + key: normal(label).replace(' bid ', ' (?:the |a )?(?:bid|rfp) ') for key, label in PRICING.items()},
    **{key: rf'{key} (?:the |this )?(?:bid|rfp) (?:response|pack|review|costing|terms)' for key in VERDICTS},
}


def read_packet(f, panel):
    if panel['number']:
        f.facts.append(('Response', f"v{panel['number']} · {panel['response']}"))
    for item in panel['requirements']:
        f.facts.append((f"{item['key']} · {item['disposition'].replace('_', ' ')}", item['response']))
    for section in panel['document_preview']:
        f.facts.append((section['heading'], section['text']))
    if panel['original']:
        f.facts.append(('Original price', panel['original']))
    if panel['terms']:
        f.facts.append(('Current terms', panel['terms']))
    if panel['last']:
        last = panel['last']
        f.facts.append(('Price discussion', f"{last['step']} · {last['after']} · {last['reason']}"))
    if panel['pack_values']:
        values = panel['pack_values']
        f.facts.append(('Pack', f"#{panel['pack_id']}"))
        for key, value in values.items():
            if value is not None and value != '':
                f.facts.append((key.replace('_', ' ').capitalize(), str(value)))


def approve(f, panel, action):
    possibilities = [d for d in panel['decisions'] if action in d['verdicts']]
    if not possibilities:
        raise Unavailable('This decision is not open for your role on the current response.')
    choice = f.choose('role', 'Decision', [(i, d['title'], d['role'], d['kind']) for i, d in enumerate(possibilities)],
                      prompt='Which exact review and role are you deciding?')
    target = possibilities[choice]
    body = dict(**versions(panel), kind='bid', subject=target['kind'], target_id=target['target'],
                role=target['role'], verdict=action, evidence_id=None)
    f.facts.append(('Review target', f"{target['kind']} #{target['target']} · {target['role']}"))
    if target['kind'] == 'response':
        if not panel['proof_id']:
            raise Unavailable('This response needs its original evidence before review.')
        body['evidence_id'] = panel['proof_id']
        f.facts.append(('Response evidence', f"#{panel['proof_id']}"))
    elif target['kind'] == 'commercial':
        prices = f.read(bid_pricing.detail, f.state['work_id'])
        if prices['commercial_revision_id'] != target['target'] or versions(prices) != versions(panel):
            raise Unavailable('This calculation does not match the current response. Check the latest bid pricing.')
        facts(f, prices)
        if not prices['amounts'] and not panel['original'] and action == 'approve':
            raise Unavailable('I couldn’t show an authorised price for this approval. Check the current bid calculation.')
    elif not panel['document_preview']:
        raise Unavailable('I couldn’t load the exact client document for this decision.')
    body['note'] = f.field('note', 'Review note', 'What did you verify and why are you making this decision?')
    decision(f, action, body, target)
    invoke(f.actor, reviews.review, f.state['work_id'], body=body)
    return recorded(f, 'I recorded your decision on this exact bid version.', suggestions=[CHECK])


def pack(f, panel):
    if not panel['pack_response_id']:
        raise Unavailable('I need a current response that you’re authorised to package.')
    cover = f.field('cover_note', 'Cover note', 'What wording should accompany the client pack? Say “skip” for none.',
                    skip=True, max_len=4000)
    extension = f.field('file_extension', 'File type', 'Which file extension was requested? For example, PDF. Say “skip” if unstated.',
                        skip=True, max_len=16)
    count = f.field('file_count', 'Files', 'How many files did the client request? Say “skip” if unknown.', skip=True, parse=number)
    limit = f.field('file_size_bytes', 'Bytes per file', 'What is the file size limit in bytes? Say “skip” if unknown.',
                    parse=number, skip=True)
    rule = f.choose('file_size_rule', 'Limit', list(packs.SIZE_RULES.items())) if limit else ''
    body = dict(**versions(panel), response_id=panel['pack_response_id'], base_pack_id=panel['pack_id'],
                cover_note=cover or '', file_extension=extension or '', file_count=count, file_size_rule=rule, file_size_bytes=limit)
    f.confirm('Confirm bid pack', body, 'I’ll save a new draft on this response. Missing file requirements stay unknown. '
              'Review and delivery are separate steps.')
    invoke(f.actor, commands.save_bid_pack, f.state['work_id'], body=body)
    return recorded(f, 'I saved the pack draft. Check the generated document before requesting review.', suggestions=[CHECK, 'Continue work'])


def quote_basis(value):
    basis = normal(value).replace(' ', '_')
    if not re.fullmatch('[a-z][a-z0-9_]{0,79}', basis):
        raise ValueError
    return basis


def negotiate(f, row, panel, key):
    if key not in panel['price_actions']:
        raise Unavailable('The current price and your role do not permit this step. Check the latest bid review.')
    body = dict(**versions(panel), action=key, previous=panel['last']['id'] if panel['last'] else None)
    if key == 'set_quote':
        body['value'] = f.field('amount', 'Quote in NGN', 'What is the opening quotation in naira?', parse=amount)
        body['basis'] = f.field('amount_basis', 'Price basis', 'Which price basis applies to this quote?', parse=quote_basis)
    else:
        price = bid_negotiation.quote(row)
        if not price or format(price['amount'], 'f') != panel['original']:
            raise Unavailable('The exact quote or declared currency changed. Check the current bid review.')
        f.facts.append(('Basis', f"{price['currency']} · {price['basis'].replace('_', ' ')}"))
        if key in ('request', 'counter'):
            mode = f.choose('mode', 'Discount type', [('percentage', 'Percentage'), ('amount', 'Fixed amount', 'amount')])
            value = f.field('amount', 'Discount', 'What discount is proposed? Enter a percentage number or the fixed amount.',
                            parse=amount)
            try:
                after = bid_negotiation.price_after(price['amount'], mode, value)
            except ValidationError as exc:
                raise Unavailable(exc.messages[0]) from None
            body.update(mode=mode, value=value)
            f.facts.append(('Proposed price', f"{price['currency']} {after}"))
        if key == 'request':
            body['proof_id'] = f.choose('evidence_id', 'Client request evidence',
                                        [(r['id'], f"{r['kind'].replace('_', ' ')} · #{r['id']}") for r in panel['proofs']], auto=False)
    if key in ('set_quote', 'apply'):
        body['terms'] = f.field('terms', 'New client terms', 'What exact terms should accompany this quotation?', max_len=4000)
    body['reason'] = f.field('reason', 'Reason', 'What is the basis for this pricing decision?')
    effect = ('I’ll update the quote and require fresh reviews before submission.' if key in ('apply', 'set_quote')
              else 'I’ll record this step in the negotiation. The client price changes only when applied to a fresh response.')
    f.facts.append(('Price decision', PRICING[key]))
    f.confirm('Confirm bid pricing step', body, effect)
    invoke(f.actor, bid_review.change, row.pk, body=body)
    return recorded(f, 'I recorded the pricing step. Check the latest quote and required reviews.', suggestions=[CHECK])


def apply(f, action, row):
    panel = f.read(bid_review.detail, row.pk)
    read_packet(f, panel)
    if action in VERDICTS:
        return approve(f, panel, action)
    if action == 'bid_pack':
        return pack(f, panel)
    if action.startswith('quote_'):
        return negotiate(f, row, panel, action.removeprefix('quote_'))
    choices = []
    for item in panel['decisions']:
        f.facts.append((item['title'], ', '.join(item['verdicts'])))
        choices.extend(v.title() + ' bid review' for v in item['verdicts'] if v in VERDICTS)
    document = factory_rfp.review_document(row)
    review_version = None
    if panel['pack_response_id']:
        choices.append(PACK)
        if document and panel['pack_id'] and can(f.actor, row.case, 'document.read'):
            state = factory_rfp_submission_pack.panel(f.actor, row, factory_rfp.response_for(row), document=document)
            review_version = state.get('submission_pack_review_version')
            if review_version:
                choices.insert(0, REQUEST)
    if action == 'request_pack':
        if not review_version:
            raise Unavailable('A saved pack and its exact controlled document must be ready for a new independent review.')
        current = f.read(commands.bid_pack, row.pk)
        if current['document_version_id'] != review_version.pk or current['pack_id'] != panel['pack_id']:
            raise Unavailable('The packet changed. Review the exact current client version again.')
        body = dict(**versions(panel), pack_id=panel['pack_id'], version_id=review_version.pk)
        f.facts.append(('Client document', f"Version #{review_version.pk}"))
        f.confirm('Confirm pack review request', body, 'I’ll request independent review of this pack. The client will not receive it now.')
        invoke(f.actor, commands.request_bid_review, row.pk, body=body)
        return recorded(f, 'I requested independent review of this exact pack.', suggestions=[CHECK])
    choices.extend(PRICING[key] for key in panel['price_actions'])
    if document and can(f.actor, row.case, 'document.read'):
        choices.append('Show bid submission')
    choices.extend([PRICES, 'Show bid answers'])
    if not panel['number']:
        f.facts.append(('Response', 'No current response is ready for review. Check the requirement answers and team inputs.'))
    return show(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), suggestions=list(dict.fromkeys(choices)), status='Bid review')

"""Read-only ways to name an issued invoice, including dictating a reference digit by digit."""
import re

DIGITS = 'zero one two three four five six seven eight nine'.split()
WORDS = {**{word: str(i) for i, word in enumerate(DIGITS)}, 'oh': '0'}
NUMBER = re.compile(r'(?:(?:please|chidi|could you|can you|show|show me|look up|open|check|what happened to|'
                    r'find|read|the|status of|give me|tell me about) ){0,7}(?:invoice )?(?:(?:psl|p s l) )?'
                    r'(?:invoice|inv|i n v)(?: number)? (?P<value>[a-z0-9 ]{1,86})')
CUSTOMER = re.compile(r'(?:(?:chidi|please|can you|could you) ){0,3}(?:show me|show|open|find|check|look up) '
                      r'(?:(?P<owner>[\w ]{1,100}) s (?:(?P<order>first|latest|last|most recent) )?invoice|'
                      r'(?:the )?(?:(?P<which>first|latest|last|most recent) )?invoice for (?P<client>[\w ]{1,100}))')


def question(q):
    """Require a whole lookup. Never translate a payment, reminder, approval or send."""
    if len(q) > 190:
        return {}
    q = q.removesuffix(' please')
    if match := NUMBER.fullmatch(q):
        parts = match['value'].split()
        value = ''.join(WORDS.get(word, word) for word in parts)
        if re.fullmatch(r'20[0-9]{6,10}', value):
            return {'number': 'PSL-INV-' + value[:4] + '-' + value[4:]}
        if re.fullmatch(r'[0-9]{4,6}', value):
            return {'suffix': value}
    if match := CUSTOMER.fullmatch(q):
        client = match['owner'] or match['client']
        if re.search(r'\b(?:quickbooks?|qbo|this|the|my|me|us|them|that|approval|payment|'
                     r'overdue|unpaid|draft|pending|reminder|send|approve|record|pay|work)\b', client):
            return {}
        return {'client': client.replace(' ', '-'), 'order': match['order'] or match['which'] or ''}
    return {}

"""A narrow, deterministic grammar for Finance report prompts and short follow-ups."""
import calendar
import re
from datetime import date, timedelta

from django.utils import timezone

from apps.finance.report_calculations import TITLES, period_after, period_start
from apps.finance.revenue import ZONE

MONTHS = {word.casefold(): i for i in range(1, 13) for word in (calendar.month_name[i], calendar.month_abbr[i])}
MONTHS['sept'] = 9
MONTH = '|'.join(sorted(MONTHS, key=len, reverse=True))
KINDS = {
    'units': r'business[\s-]*units?|unit (?:profit|performance|accounts|financials?|breakdown|report)|'
             r'bu(?:s)?(?: (?:performance|p&l|financials?|reports?))?|by (?:division|unit)',
    'forecast': r'cash[\s-]?(?:flow )?(?:forecast\w*|plans?|projection\w*)|forecast\w*|projected cash|'
                r'expected (?:cash|collections)|cash[\s-]?flow',
    'receivables': r'(?:accounts? )?receivables?|a/?r (?:aging|ageing|report)|'
                   r'customer (?:debts?|balances?)|(?:aged|outstanding) debt(?:ors?)?|debtors?',
    'accounts': r'management (?:accounts?|report\w*)|company (?:accounts?|financials?)|(?:my|our|the) financials|'
                r'(?:income|profit and loss) statements?|profit (?:and|&) loss|p\s*&\s*l|balance sheets?',
}
ORDER = list(TITLES)
GENERATE = (r'generat(?:e|ing)|produc(?:e|ing)|prepar(?:e|ing)|creat(?:e|ing)|mak(?:e|ing)|'
            r'run|build|draft|compile|assemble|put together|pull together|work on|draw up|'
            r'get (?:me |us )?started|regenerate|redo|rebuild|start|retry|recalculate')
REPORT = r'reports?|workbooks?|financial statements?|month[- ]end (?:statements?|pack)|reporting (?:pack|templates?|inputs?)'
APPROVAL = (r'approv(?:e|ed|al|er|ers)|sign off|submit(?:ted)?|submission|return|send back|review|'
            r'support (?:this|the) (?:figure|amount)|confirm (?:approval|return|submission|support)')
EXPLAIN = (r'explain|which figures|what figures|why|how (?:was|is|did)|trace|source|where|detail|tell me more|break (?:it|that) down|'
           r'how much|how are|what drove|tell me about|what about|income|loss|fees?|debt|earnings|costs?|assets?|liabilities|'
           r'cash|balance|earned|revenue|profit|expense\w*|variance|depreciation|cash balance|staff cost\w*|'
           r'closing cash|opening cash|ledger|sales|outstanding|verification|kyc|year to date|ytd')
FOLLOW = (r'go ahead|anyway|proceed|continue|regardless|yes|next|without|still|even so|'
          r'generate it|use what (?:you|we) have|with (?:what|the data) (?:you|we) (?:have|can find)|'
          r'partial|incomplete|preview|as is|with gaps|cancel|never mind|stop|no thanks|go on|carry on|despite|present|now|'
          r'watch|resume|recheck|refresh|ready|status|how far|progress|where are we|what (?:now|next)|'
          r'miss\w*|gaps?|inputs?|template|columns?|headings?|codes?|examples?|format|needed|available|file|link|download|copy|excel|export|show (?:me )?(?:it|that)|'
          r'another (?:report|month|period)|workspace|switch|instead|earlier|different month|same (?:one|month|period)|'
          r'compare|compar(?:ed|ison)|change\w*|versus|previous|last|summary|summari[sz]e|check again')
CANCEL = r'(?:please )?(?:cancel(?: (?:it|this|that|the request))?|stop|never\s*mind|no(?: thanks)?|forget it|leave it)(?: please)?'
CONFIRM = {'submitted': 'Confirm submission', 'approved': 'Confirm approval',
           'returned': 'Confirm return', 'support': 'Confirm support'}


def text(value):
    return ' '.join(value.casefold().replace('’', "'").split()).strip(' ,.!?')


def has(pattern, q):
    return bool(re.search(r'\b(?:' + pattern + r')\b', q))


def selection(q, count):
    index = re.fullmatch(r'(?:(?:use|choose|pick|the|option|workspace|report|number|no\.?)\s*)*#?'
                         r'([1-9]\d?|one|two|three|four|first|second|third|fourth)(?: one)?(?: please)?', q)
    if index:
        words = ('one', 'two', 'three', 'four', 'first', 'second', 'third', 'fourth')
        i = int(index[1]) - 1 if index[1].isdecimal() else words.index(index[1]) % 4
        if i < count:
            return i


def kind_for(q, previous):
    if previous.get('stage') == 'kind':
        idx = selection(q, len(ORDER))
        if idx is not None:
            return ORDER[idx]
    if (has(r'(?:customers|clients) (?:still )?(?:owe|owed|owing) us', q)
            and has(r'reconcil(?:e|iation)|reports?|workbooks?|inputs?', q)):
        return 'receivables'
    for kind, pattern in KINDS.items():
        if has(pattern, q):
            return kind
    if previous:
        for kind, words in [('accounts', 'accounts|management'), ('forecast', 'cash'),
                            ('units', 'units?'), ('receivables', 'a/?r')]:
            if re.fullmatch(r'(?:the )?(?:' + words + r')(?: one)?(?: please)?', q):
                return kind


def legacy_input(question):
    """The exact-figure reader can answer a dated standalone source question in one project."""
    q = text(question)
    return bool(has(r'what|which|how|where', q) and has('inputs?|missing|supply', q)
                and not has(GENERATE + '|check|upload|import|attach|quickbooks|qbo|my input|closing figures|closing balances?', q)
                and kind_for(q, {})
                and (has(r'20\d\d-\d\d', q) or re.search(r'\b(?:' + MONTH + r')\s+20\d\d\b', q)))


def ledger_query(question):
    """Identify a trial balance question. Read the supplied code as text, including any leading zeros."""
    q = text(question)
    if has(APPROVAL + r'|generate|prepare|submit|delete|create|edit|assign|change|update|replace|fix|post|upload|'
           r'bank account|chart of accounts|invoice|payment|payroll|workspaces?|projects?|compare|versus|'
           r'download|export|refresh|recheck|cancel|stop|do not|never', q):
        return None
    match = re.search(r'\b(?:account|acct\.?|gl)(?:\s+(?:number|no\.?|code))?(?:\s*[#:]\s*|\s+)'
                      r'[“"‘\x27]?([a-z0-9][a-z0-9_./-]{0,49})(?![\w./-])', question, re.I)
    if match:
        code = match[1].rstrip('.')
        if any(c.isdigit() for c in code):
            return {'mode': 'number', 'code': code}
    if has(r'account numbers?|account codes?|ledger accounts?|trial balance|accounts?', q) and has(r'codes?|numbers?', q):
        if has(r"missing|blank|without|no|unlinked|unknown|unmatched|not linked|lack\w*|doesn.t have|don.t have", q):
            return {'mode': 'missing'}
        return {'mode': 'numbers'}
    if has(r'trial balance|ledger accounts?|debits? (?:and|vs) credits?', q):
        return {'mode': 'balance' if not has(r'lines?|breakdown|ledger accounts?', q) else 'numbers'}


def ledger_followup(question, previous):
    return bool(previous.get('kind') == 'accounts' and previous.get('stage') in ('gaps', 'preview')
                and previous.get('books', {}).get('accounts', {}).get('rows')
                and not has(MONTH + r'|today|yesterday|month|year|for 20\d\d|as of|to date|'
                            r'20\d\d[-/]\d{1,2}|\d{1,2}[-/]20\d\d', text(question))
                and ledger_query(question))


def saved_selection(question, previous):
    """Only a deliberate read can move a private preview to its separate saved version."""
    if previous.get('stage') not in ('gaps', 'preview', 'interim', 'ledger', 'template_match'):
        return None
    match = re.fullmatch(r'(?:please )?(?:open|show|inspect|view|read|select)(?: me)? (?:the )?(?:current )?'
                         r'saved (?:report|version|edition)(?: (?:v|version )?([1-9]\d{0,8}))?(?: please)?', text(question))
    if match:
        return int(match[1] or '0')


def books_readiness(question):
    """A question about sufficient inputs is a report check, not a request to start a run."""
    q = text(question)
    return (has(r'quick[\s-]*books?|qbo', q) and has(REPORT + '|management accounts?|business.units?|forecast|template', q)
            and has(r'everything|enough|missing|what (?:else )?do (?:we|i) need|what.s (?:left|required)|ready|gaps?', q)
            and not has(r'upload|attach|send|publish|approv\w*|submit|record|weekly|project report|payroll', q))


def references_books(question, previous):
    """Follow-ups on the report's accounting evidence stay attached to the right cutoff and workspace."""
    if ledger_followup(question, previous):
        return True
    return (previous.get('stage') in ('gaps', 'preview', 'watch', 'ready')
            and has(r'go ahead|anyway|proceed|missing|gaps?|unknown|blank|needed|enough|'
                    r'for (?:this|that|the) (?:report|template)|which sources|what inputs', text(question)))


def briefing(question, previous):
    """Read-only talking points. Never treat a board request as a submission or send."""
    q = text(question)
    if previous.get('stage') in ('note', 'confirm', 'ledger', 'upload') or previous.get('attachments'):
        return False
    if has(r'send|email|publish|submit|sign off|approv\w*|reject|return|upload|replace|cancel|attach|'
           r'signed|historical|confirm|invoice|payment|client report|weekly|payroll report|project update', q):
        return False
    audience = r'(?:the |our |my )?(?:ceo|cfo|board|directors?|management|execs?|leadership)(?: team)?'
    brief = r'(?:briefing|brief|update|summary|talking points|headlines)'
    if has(audience + r' (?:version|takeaways)', q):
        return True
    if has(r'(?:finance|financial) (?:leadership |executive |board |management )?' + brief +
           r'|(?:finance|financial) (?:highlights|talking points)' +
           r'|(?:board|executive|leadership|ceo|cfo) (?:finance |financial )?' + brief +
           r'|(?:what (?:can|should|do|would) (?:we|i|you) (?:tell|say to|share with)|brief) ' + audience +
           r'|' + brief + r' (?:to|for|with) ' + audience, q):
        return True
    if previous.get('stage') not in ('edition', 'ready', 'gaps', 'preview'):
        return False
    return has(r'(?:make|keep) (?:that|it|this) (?:much |a little )?(?:shorter|brief|concise)|'
               r'(?:give me |just )?(?:the )?(?:talking points|headlines|short version|key takeaways)|'
               r'(?:in|to) (?:3|three|a few) (?:bullet points|bullets|sentences|lines)', q)


def full_month(q, previous):
    return bool(previous.get('cutoff') and previous.get('stage') in ('gaps', 'preview', 'interim', 'ready')
                and re.fullmatch(r'(?:(?:please|now) )?(?:(?:check|show(?: me)?|use|what about|switch to|go back to) )?'
                                 r'(?:the )?(?:full|whole|entire) month(?: please)?', q))


def matches(question, previous):
    """Keep specialised controls from swallowing invoice work and free-form questions."""
    q = text(question)
    stage = previous.get('stage')
    if stage == 'cancelled':
        stage = None
    if full_month(q, previous) or briefing(question, previous) or books_readiness(question) or saved_selection(question, previous) is not None:
        return True
    if stage and has(r'what do i have|what.s on my plate|my work|dashboard|to.do|start (?:a |the )?process', q) and not has(REPORT, q):
        return False
    if stage and has(r'upload|import|attach|replace|support|what figures|confirm complete coverage|confirm|sure|ok|okay|do it|please do', q):
        return True
    kind = kind_for(q, previous)
    if (has(r'invoices?|payments?|milestones?|issues?|projects?|payroll', q) and not kind and not has(REPORT, q)
            and not (stage and has(r'workspace|switch to (?:the )?project', q))):
        if not (stage == 'note' and not has(r'prepare|record|approve|issue|send|start|process', q)):
            return False
    if has(r'quick\s*books?|qbo', q) and not (
            has(r'management accounts?|business.units?|forecast|report template|finance report', q)
            or has(GENERATE, q) and has(REPORT, q)
            or references_books(question, previous)):
        return False
    if has(r'weekly|client report|leadership report|project report|payroll report|incident report|staff.cost report', q):
        return False
    if stage in ('workspace', 'note') and not has(r'what do i have|my work|dashboard|to.do|hello|good morning', q):
        return True
    if stage and (has(FOLLOW + '|' + EXPLAIN + '|' + APPROVAL + '|' + GENERATE + '|' + RELATIVE_MONTH, q)
                  or references_books(question, previous)
                  or has(MONTH + r'|today|yesterday|current|this month|next month|to date|20\d\d[-/]\d{1,2}|\d{1,2}[-/]20\d\d', q)
                  or selection(q, 12) is not None or re.fullmatch(CANCEL, q)):
        return True
    if has(REPORT, q):
        return True
    if kind:
        return bool(stage) or not legacy_input(question)
    return False


def month_label(period):
    return period_start(period).strftime('%B %Y')


def today_local():
    return timezone.localdate(timezone=ZONE)


# Resolve conversational language against a dated reading, never against the model's clock.
RELATIVE_MONTH = (r'(?:previous|prior|preceding) month|month before(?: that| last)?|'
                  r'(?:\d+|[a-z]+) months? ago|same (?:month|period) (?:last year|a year ago)|'
                  r'(?:same|equivalent) period (?:last month|a month earlier)')
SPOKEN_MONTHS = 'one two three four five six seven eight nine ten eleven twelve'.split()


def month_words(q, today, anchor='', cutoff=''):
    """Resolve month-only turns. 'Last month' stays relative to today, 'before that' uses the last reading."""
    if not has(RELATIVE_MONTH, q):
        return q
    other_dates = re.sub(r'\b(?:' + RELATIVE_MONTH + r')\b', '', q)
    if anchor and has(MONTH + r'|20\d\d(?:[-/]\d{1,2})?|today|this month|last month|month to date|mtd', other_dates):
        anchor, cutoff = '', ''
    reference = date.fromisoformat(anchor + '-01') if anchor else today

    def replace(match):
        phrase = match[0]
        count = re.fullmatch(r'(\d+|[a-z]+) months? ago', phrase)
        if count:
            word = count[1]
            if word in SPOKEN_MONTHS:
                offset = SPOKEN_MONTHS.index(word) + 1
            elif word.isdecimal() and len(word) <= 3 and 1 <= int(word) <= 120:
                offset = int(word)
            else:
                raise ValueError
            return period_after(today, -offset)
        if phrase == 'month before last':
            return period_after(today, -2)
        target = period_after(reference, -12 if 'year' in phrase else -1)
        if (cutoff or phrase.startswith(('same', 'equivalent'))) and not has('whole|full|entire', q):
            end = date.fromisoformat(cutoff) if cutoff else today if not anchor else None
            if end and end.day < calendar.monthrange(end.year, end.month)[1]:
                month = date.fromisoformat(target + '-01')
                return target + f'-{min(end.day, calendar.monthrange(month.year, month.month)[1]):02}'
        return target

    return re.sub(r'\b(?:' + RELATIVE_MONTH + r')\b', replace, q)


def dates(q, today, kind):
    """Return (calendar month, optional exact cutoff) pairs in question order."""
    if re.fullmatch(r'(?:the )?(?:current|present|now)(?: one| month| period)?(?: please)?', q):
        q = 'this month'
    q = re.sub(r'\b(?:last|previous|prior) (?:full |calendar |completed |closed )month\b|\bone month ago\b',
               'last month', q)
    # A single year qualifying a pair of named months belongs to both months.
    # Keep explicit years and unqualified conversational years separate.
    years = set(re.findall(r'\b20\d\d\b', q))
    common_year = int(next(iter(years))) if len(years) == 1 and len(
        re.findall(r'\b(?:' + MONTH + r')\b', q)) == 2 else None
    found = []
    consumed = []
    def add(m, month, day=None):
        if any(start < m.end() and m.start() < end for start, end in consumed):
            return
        consumed.append(m.span())
        if day:
            date.fromisoformat(day)
        if not re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])', month):
            raise ValueError
        found.append((m.start(), month, day or ''))

    for m in re.finditer(r'\b(\d{1,2})[/-](\d{1,2})[/-]((?:19|20|21)\d\d)\b', q):
        # Never silently turn a day/month/year cutoff into a whole month.
        if int(m[1]) <= 12:
            raise ValueError
        month = f'{m[3]}-{int(m[2]):02}'
        add(m, month, f'{month}-{int(m[1]):02}')
    for m in re.finditer(r'\b((?:19|20|21)\d\d)[-/](\d{1,2})(?:[-/](\d{1,2}))?\b', q):
        month = f'{m[1]}-{int(m[2]):02}'
        add(m, month, f'{month}-{int(m[3]):02}' if m[3] else None)
    for m in re.finditer(r'\b(\d{1,2})/((?:19|20|21)\d\d)\b', q):
        add(m, f'{m[2]}-{int(m[1]):02}')
    for m in re.finditer(r'\b(?:(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?)?(' + MONTH + r')\.?'
                         r'(?:\s+(\d{1,2})(?:st|nd|rd|th)?\b)?(?:[\s,]+((?:19|20|21)\d\d)\b)?\b', q):
        if m[2] == 'may' and not any([m[1], m[3], m[4]]) and q[m.end():].lstrip().startswith(('i ', 'we ', 'you ')):
            continue
        month = MONTHS[m[2]]
        year = int(m[4]) if m[4] else common_year or today.year - int(month > today.month and kind != 'forecast')
        if has('last year', q) and not m[4]:
            year = today.year - 1
        day = m[1] or m[3]
        period = f'{year:04}-{month:02}'
        add(m, period, f'{period}-{int(day):02}' if day else None)
    for m in re.finditer(r'\b(today|yesterday|current month|this month|last month|previous month|prior month|'
                         r'month to date|year to date|to date|month so far|next month|mtd|ytd|as of now|this period)\b', q):
        when = today - timedelta(days=int(m[1] == 'yesterday'))
        offset = -1 if m[1] in ('last month', 'previous month', 'prior month') else int(m[1] == 'next month')
        if found and m[1] in ('year to date', 'month to date', 'to date', 'ytd', 'mtd'):
            continue
        add(m, period_after(when, offset), when.isoformat() if not offset and kind != 'forecast' else '')
    return list(dict.fromkeys((month, day) for _, month, day in sorted(found)))


def decision(q):
    if has(r'do not|don\'t|never|cancel|already|how (?:do|can)|who (?:can|should|will)|should i|if', q):
        return ''
    for action, phrase in [('submitted', 'submit'), ('approved', 'approve|sign off'),
                           ('returned', 'return|send back'), ('support', 'support (?:this|the) (?:figure|amount)')]:
        if has(phrase, q):
            return action
    return ''


def confirmed(q, action):
    # Only the actor's own, exact confirmation is an approval. The model never supplies it.
    return q == text(CONFIRM[action])


def intent(question, previous, hint=None, *, template=False):
    """Resolve navigation from user words. Hints may narrow a read but cannot trigger a command."""
    q = text(question)
    hint = hint or {}
    stage = previous.get('stage')
    name = kind_for(q, previous)
    kind = name or previous.get('kind') or (hint.get('kind') if hint.get('kind') in ORDER else None)
    start = has(GENERATE, q) and not has(
        r"don['’]t|do not|never|avoid|cannot|can't|if|before|what (?:do|will|would)|how (?:do|would|can)|what if|can i", q)
    if start and has('draft', q) and has(r'show|find|what|where|open|copy|download|latest|read|status|explain', q):
        start = has(GENERATE.replace('|draft|', '|'), q)
    read = has(r'check|reconcile|reconciliation|readiness|ready|needed|missing|gaps?|inputs?|requirements?|should i|what do (?:we|i) need', q)
    follow = has(r'go ahead|go on|carry on|anyway|proceed|continue|regardless|even so|as is|with gaps|'
                 r'despite (?:the )?(?:missing|gaps)|just do it|without (?:them|that|those|it|the missing)|'
                 r'preview|incomplete|partial|use what (?:you|we) have|with (?:what|the data) (?:you|we) (?:have|can find)', q)
    if stage == 'gaps' and re.fullmatch(
            r'(?:yes|ok(?:ay)?|sure),? (?:please )?(?:make|prepare|generate|create|build|produce) '
            r'(?:(?:me|us) )?(?:it|(?:this|that|the|a) (?:(?:incomplete|private|excel) )?draft)(?: please)?', q):
        # This refers solely to the pending private preview. Never authorise a review decision.
        follow = True
    if re.fullmatch(CANCEL, q):
        return {'action': 'cancel'}
    selected = saved_selection(question, previous)
    if selected is not None:
        return dict(action='saved', version=selected, kind=previous.get('kind', ''), period=previous.get('period', ''))
    if ledger_followup(question, previous):
        return {'action': 'ledger', 'kind': 'accounts', 'period': previous.get('period', '')}
    if stage == 'confirm' and confirmed(q, previous.get('review', 'submitted')):
        return {'action': 'confirm'}
    review_question = has(APPROVAL, q) and has(
        r'can (?:i|we|this|it)|may (?:i|we)|should (?:i|we)|who|why|how|when|what|is (?:it|this|that)|has (?:it|this)', q)
    if stage == 'note' and not review_question and not has(r'cancel|show|prepare|download|start|generate', q):
        return {'action': 'note'}
    if stage == 'confirm' and q in ('yes', 'sure', 'confirm', 'go ahead', 'ok', 'do it', 'proceed'):
        return {'action': 'confirm_prompt'}
    brief = briefing(question, previous)
    reset = not brief and not name and (has(r'new report|another report|change (?:the )?report type|different report|'
                              r'what (?:kind|type)s? of reports?', q)
                          or start and has(r'a (?:finance |financial |monthly )?report', q) and not follow)
    if reset:
        kind = None
    explicit = decision(q)
    if brief:
        action = 'brief'
        kind = name or ('accounts' if has('finance|financial', q) else kind or 'accounts')
    elif books_readiness(question) or full_month(q, previous):
        action = 'readiness'
    elif has(r"don['’]t|do not|never|cancel", q):
        action = 'summary'
    elif review_question and not has('list|latest|show|download|which figures|what figures', q):
        action = 'review_info'
    elif explicit:
        action = explicit
    elif (has('approved', q) and has('latest|previous|earlier|versions?|editions?|most recent', q)
          and has('show|list|find|which|what', q) and not start and not has('download|export', q)):
        action = 'list'
        kind = name
    elif reset:
        action = 'generate'
    elif has('upload|import|attach|replace', q) and has(r'workbook|(?:completed|finished|existing|prepared) (?:finance )?report', q):
        action = 'upload_workbook'
    elif stage == 'comparison' and has('download|export|excel|copy|file link', q):
        action = 'download'
    elif not template and has(r'compare|comparison|versus|vs|what (?:has )?changed|month.?on.?month|month.?over.?month', q):
        action = 'compare'
    elif has(r'watch|resume (?:when|once)|when the (?:data|inputs|records|files) arrive', q):
        action = 'watch'
    elif stage in ('gaps', 'preview', 'template_match') and (follow or q in ('yes', 'yes please', 'do it', 'okay', 'sure', 'please do', 'ok')):
        action = 'preview'
    elif has('download|export|excel|copy|file link', q) and not start:
        action = 'download'
    elif has(r'progress|status|is it done|how far|update me|where are we|is (?:it|that) ready', q):
        action = 'status'
    elif has(r'list|recent|latest reports|already have|available|approved reports|saved reports|existing reports|show (?:me )?(?:our |my |the )?reports', q) and not name and has(REPORT, q) and not start:
        action = 'list'
        kind = None
    elif (stage in ('gaps', 'preview') and not start and has(r'blank|unknown|missing', q)
          and has(r'income|revenue|profit|debt|expenses?|closing cash|opening cash', q)):
        action = 'explain'
    elif read and (not start or has('before|without generating', q)):
        action = 'readiness'
    elif start or (stage in ('gaps', 'preview', 'ready') and q in ('generate it', 'please do', 'yes')):
        action = 'generate'
    elif stage in ('kind', 'period', 'workspace') or stage == 'list' and selection(q, 12) is not None:
        action = previous.get('action', 'summary')
    elif has(EXPLAIN, q):
        action = 'explain'
    elif not name and not stage and has(REPORT, q):
        action = 'generate'
    else:
        action = hint.get('intent') if hint.get('intent') in ('readiness', 'status', 'summary', 'compare', 'explain', 'download') else 'summary'
    if hint and not previous and action not in ('summary', 'readiness', 'status', 'compare', 'download', 'explain', 'review_info'):
        # A model-inferred report kind must be confirmed by the user before starting preparation.
        action = 'readiness'
    today = today_local()
    try:
        resolved = month_words(q, today, previous.get('period', ''), previous.get('cutoff', ''))
        periods = dates(resolved, today, kind)
        # A closing balance can describe the source month of a subsequent forecast.
        # Keep ambiguous ranges, cutoffs and comparisons explicit.
        if (kind == 'forecast' and action != 'compare' and len(periods) == 2
                and not any(day for _, day in periods)
                and re.search(r'\b(?:' + MONTH + r')(?:\s+20\d\d)?(?:.s)?\s+closing(?: cash)? '
                              r'(?:figures?|balances?|numbers?)\s+for (?:a |the )?(?:' + MONTH + r')\b', q)
                and period_after(date.fromisoformat(periods[0][0] + '-01'), 1) == periods[1][0]):
            periods = periods[1:]
    except ValueError:
        return {'action': action, 'kind': kind, 'invalid_date': True}
    if (has(r'q[1-4]|quarter|this week|last week|fiscal year|annual|yearly', q)
            or not periods and has(r'\d{1,2}/\d{1,2}/\d{4}|last year|this year', q)):
        return {'action': action, 'kind': kind, 'invalid_date': True}
    if len(periods) > 2 or len(periods) > 1 and (action != 'compare' or periods[0][0] == periods[1][0]):
        return {'action': action, 'kind': kind, 'invalid_date': True}
    if action == 'compare' and previous.get('period') and has(RELATIVE_MONTH, q) and len(periods) == 1:
        periods.insert(0, (previous['period'], previous.get('cutoff', '')))
    if action == 'compare' and len(periods) == 1 and previous.get('period') and (
            has('with|against|how (?:about|does)', q) or periods[0][0] != previous['period'] and not name):
        periods.insert(0, (previous['period'], previous.get('cutoff', '')))
    explicit_period = periods[0] if periods else None
    month, cutoff = explicit_period or (('', '') if reset else (previous.get('period', ''), previous.get('cutoff', '')))
    if not month and not start and action in ('summary', 'explain', 'status', 'readiness', 'compare', 'download'):
        if isinstance(hint.get('period'), str) and re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])', hint['period']):
            month = hint['period']
    if has('latest|most recent|other month|different month|another month|change (?:the )?(?:month|period)', q) and not periods:
        month, cutoff = '', ''
    if full_month(q, previous):
        cutoff = ''
    if month == today.strftime('%Y-%m') and not cutoff and kind != 'forecast':
        cutoff = today.isoformat()
    return dict(action=action, kind=kind or '', period=month, cutoff=cutoff,
                concise=action == 'brief' and has(r'shorter|short version|concise|three (?:lines|sentences)|3 lines', q),
                day_explicit=bool(cutoff and (explicit_period[1] if explicit_period else previous.get('day_explicit'))),
                other=periods[1][0] if len(periods) == 2 else previous.get('other', '') if stage == 'workspace' else '',
                other_cutoff=periods[1][1] if len(periods) == 2 else previous.get('other_cutoff', '') if stage == 'workspace' else '',
                latest=has('latest|most recent', q), time_explicit=bool(explicit_period))

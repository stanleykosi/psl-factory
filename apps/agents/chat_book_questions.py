"""Map ordinary staff questions to existing read-only accounting views."""
from decimal import Decimal

from . import chat_book_analysis as analysis
from .chat_report_intents import has


LATE = (r'overdue|past[ -]due|late (?:paying|with|payments?)|behind (?:with|on) payments?|'
        r'(?:days?|months?) late|late$')
OLDEST = (r'(?:over|older than|more than|beyond|past) (?:90|ninety) days?|'
          r'91(?:\+ ?days?| and (?:over|above)| days? (?:or more|and over))|oldest (?:age|ageing|aging) (?:band|bucket)')
CASH = (r'how much (?:cash|money) (?:is|do|did|have|has|are|was)|cash (?:have we|do we have|on hand|in (?:our|the) bank)|'
        r'(?:our|the company.s) (?:cash|bank balance)(?: now| today| right now)?$|status of (?:our|the) cash|'
        r'where (?:did|has) (?:all )?(?:the|our) (?:cash|money) (?:go|gone)')
PROFIT = (r'(?:our|the) bottom line|(?:are|were) we profitable|did we (?:turn|make|record) a (?:profit|loss)|'
          r'(?:how much|what) (?:profit|loss) did we (?:make|record)|are we (?:making|losing) money')
PERFORMANCE = (r'how (?:are we|(?:is|was) (?:our |the )?(?:company|business)) (?:doing|performing)|'
               r'(?:company|business) finances|(?:check|review|show|open) (?:me )?(?:our |the )?books|'
               r'financially (?:how are we|where do we stand)|how (?:do we look|are things) financially')
SUPPLIERS = r'suppliers?|vendors?|payables?|creditors?|we (?:still )?owe|bills?'
CUSTOMERS = r'clients?|customers?|receivables?|debtors?|owe us|owes us|owing us|paying us'
AGED = {'AgedReceivables', 'AgedReceivableDetail', 'AgedPayables', 'AgedPayableDetail'}


def direct(q, previous):
    """A question about actuals cannot grant access, change a record or assume a forecast."""
    if has(r'forecast\w*|projected|plan\w*|budget|template|generate|prepare|draft|create|send|email|'
           r'approve|post|issues?|remind\w*|record (?:a|the)|log|schedule|upload|pay|projects?|tasks?|approvals?|'
           r'milestones?|deliver\w*|work|assignments?|staff|payroll|team|bid|orders?|'
           r'how (?:can|should|could) (?:we|i)|(?:explain|define) (?:the term|what)', q):
        return ''
    if (has(r'quick[\s-]*books?|qbo|(?:our |the )?books|ledger', q)
            and has(r'up[ -]to[ -]date|how (?:recent|current|fresh)|last sync(?:ed)?|latest (?:transaction dates?|activity)', q)):
        return 'activity'
    if (has(r'unpaid|outstanding|past due|overdue', q) and has(r'quick[\s-]*books?|qbo', q)
            and has(r'invoices?', q) and not has(SUPPLIERS, q)):
        return 'AgedReceivableDetail'
    if has(LATE + '|' + OLDEST, q):
        suppliers, customers = has(SUPPLIERS, q), has(CUSTOMERS, q)
        if suppliers and customers:
            return 'choose_party'
        if suppliers:
            return 'AgedPayableDetail'
        if customers:
            return 'AgedReceivableDetail'
        if previous.get('view') in AGED and not has(r'invoices?', q):
            return previous['view']
    if has(r'what (?:do|did) we (?:still )?owe|how much (?:do|did) we owe (?:our |the )?(?:suppliers?|vendors?)', q):
        return 'AgedPayableDetail'
    if has(r'are we owed (?:any )?(?:money|cash)|how are collections (?:going|doing)|who hasn.t paid us', q):
        return 'AgedReceivableDetail'
    if has(CASH, q) and not has(r'owe\w*|make|earn|spend|spent|paid|payroll|invoice|customers?|vendors?|suppliers?', q):
        return 'CashFlow'
    if has(PROFIT, q) or analysis.focus(q, previous):
        return 'ProfitAndLoss'
    if q in ('how do we look', 'what are our financial risks', 'what are our risks right now'):
        return 'summary'
    if has(PERFORMANCE, q) and not has(r'projects?|bid|tasks?|budget|delivery|pipeline|team|approvals?|service|'
                                      r'invoices?|assignments?|costing|weekly|collections|milestones?', q):
        return 'summary'
    return ''


def answer(q, view, label, facts, money):
    if view == 'CashFlow' and has(CASH, q):
        fact = facts.get('Closing cash')
        if not fact or fact['amount'] is None:
            return f'QuickBooks did not give me a closing cash figure for {label}. I can’t confirm the bank balance.'
        return (f'QuickBooks shows closing cash of {money(fact["amount"], fact["currency"])} for {label}. '
                'Check the bank and any restrictions before treating this as money available to spend.')
    if view == 'ProfitAndLoss' and has(PROFIT, q):
        fact = facts.get('Net income')
        if not fact or fact['amount'] is None:
            return f'I can’t tell whether we made a profit in {label}. Net income is missing.'
        amount = Decimal(fact['amount'])
        if amount == 0:
            return f'QuickBooks reports zero net income for {label}.'
        outcome = 'a profit' if amount > 0 else 'a loss'
        return f'QuickBooks shows {outcome} of {money(amount.copy_abs(), fact["currency"])} for {label}.'
    return ''

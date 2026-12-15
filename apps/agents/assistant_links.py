"""Canonical links from trusted record identities to the current project screens."""


_PROJECT_TABS = {
    'packet': 'documents', 'requirements': 'documents', 'planning': 'documents', 'estimate': 'documents',
    'rate_card': 'documents', 'gate': 'delivery', 'report': 'delivery', 'milestone': 'milestones',
    'action': 'actions', 'meeting': 'registers', 'issue': 'registers', 'escalation': 'registers',
    'change': 'registers', 'emergency': 'registers', 'receipt': 'money', 'verified_cash': 'money',
    'allocation': 'money', 'handoff': 'money', 'payment': 'money', 'schedule': 'money', 'forecast': 'money',
    'accounts': 'accounts', 'ledger': 'accounts', 'hrfinance_snapshot': 'payroll',
}


def record_href(field, case_id, pk=None, *, document_id=None):
    if field == 'work':
        return f'/work/{pk}'
    if field == 'bid':
        return f'/received-bids/{case_id}'
    if field == 'invoice':
        return f'/finance/invoices/{case_id}/{pk}'
    if field == 'bu_report':
        return f'/api/v1/projects/{case_id}/assistant/business-unit-reports/{pk}'
    if field == 'payroll_report':
        return f'/projects/{case_id}/payroll/reports/{pk}'
    if field == 'finance_figure':
        # Finance readings and client document versions have independent ID spaces.
        return f'/api/v1/projects/{case_id}/finance-readings/{document_id}'
    project = f'/projects/{case_id}'
    tab = _PROJECT_TABS.get(field)
    return f'{project}/{tab}' if tab else project

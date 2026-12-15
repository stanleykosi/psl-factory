"""Staff-side destinations. These paths never confer access to a workspace."""


def project_tab(case_id, tab):
    if tab == 'templates':
        return '/setup/templates'
    if tab == 'month-end':
        return '/finance/month-end'
    if tab == 'hr':
        tab = 'payroll'
    root = f'/projects/{case_id}'
    return root if tab == 'journey' else f'{root}/{tab}'


def close_station(case_id, key):
    if key == 'payroll':
        return project_tab(case_id, 'payroll')
    if key == 'recognition':
        return '/finance/revenue'
    if key == 'finance_corrections':
        return project_tab(case_id, 'money')
    if key in ('finance_analysis', 'finance_schedules', 'ppe', 'ledger'):
        return project_tab(case_id, 'accounts')
    return '/finance/reports'

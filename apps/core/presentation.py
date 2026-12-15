"""Display aliases for generated examples; no mutation of source records."""
import re

HR_FIELD_LABELS = {
    'employee_id': 'Staff reference', 'bu': 'Business unit',
    'effective_from': 'Membership start date', 'effective_until': 'Membership end date',
    'role': 'Job role', 'monthly_pay': 'Monthly pay', 'currency': 'Pay currency',
    'gross_pay': 'Gross pay', 'deductions': 'Deductions', 'bank_account': 'Bank account',
    'home_address': 'Home address', 'date_of_birth': 'Date of birth',
}

SAMPLE_LABELS=[(('af13',),'Operational readiness'),(('d13',),'Payment review'),(('finance normal',),'Finance document intake'),(('private finance',),'Finance evidence review'),(('f01 missing',),'Transaction verification'),(('f01 duplicate',),'Transaction corrections'),(('f01','ledger'),'Finance transaction review'),(('b14','support','complaint'),'Customer support'),
        (('readiness','provider','adapter'),'Connections and services'),(('operations','recovery','protection','backup'),'Business continuity'),
        (('p14','costing','oracle'),'Project costing'),(('d03','billing'),'Billing review'),(('d11','migration'),'Migration planning'),
        (('p02','approval'),'Department approvals'),(('payroll','staff cost'),'Staff costs'),(('hr','f35'),'HR and Finance'),
        (('forecast',),'Cash forecast'),(('rfp',),'Proposals and opportunities'),(('emergency','glpi'),'Urgent changes'),
        (('partner',),'Partner services'),(('minutes','meeting','report'),'Meetings and reporting'),(('finance','invoice','cash'),'Finance workspace'),
        (('evidence',),'Document review'),(('delivery',),'Project delivery')]

def workspace_name(value):
    if isinstance(value,dict):title=value.get('title',value.get('case_title','Workspace'));sample=value.get('synthetic',False);kind=value.get('kind','')
    else:title=getattr(value,'title',str(value));sample=getattr(value,'synthetic',False);kind=getattr(value,'kind','')
    if not sample or not (title.lower().startswith('synthetic') or title=='Test engagement' or title.lower().startswith(('af13 synthetic ','d13 synthetic '))):return title
    lower=title.lower()
    for terms,label in SAMPLE_LABELS:
        if any(term in lower for term in terms):return label
    return 'Customer support' if kind=='support' else 'Project workspace'



HANDOFF_REFERENCE = re.compile(r'(?:Release · )?planning-packet-\d+')


def handoff_work_name(definition, reference, case):
    """The delivery work Planning's hand-off starts is named for its project ('Delivery · Ibadan Dairies · supplier ordering app'),
    not by its stored hand-off reference ('planning-packet-295'). None for any other work. `case` is a case or its title row."""
    if definition == 'delivery-release/v1' and isinstance(reference, str) and HANDOFF_REFERENCE.fullmatch(reference):
        return f'Delivery · {workspace_name(case)}'
    return None


def role_name(value):
    return {'PM': 'Project manager', 'PMO': 'Project management',
            'PMO Lead': 'Project management lead', 'Head of PMO': 'Head of project management',
            'CEO': 'Chief executive', 'CTO': 'Chief technology officer',
            'HR': 'Human resources', 'QA': 'Quality assurance',
            'BaaS': 'Banking as a service'}.get(value, value)


def readable(value):
    return str(value or '').replace('_', ' ').replace('.', ' · ').strip().capitalize()

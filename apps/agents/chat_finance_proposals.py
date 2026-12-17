"""Let the model choose an authorised form. Only the actor supplies values."""
from django.core.exceptions import PermissionDenied, ValidationError

from . import assistant, chat_lines, chat_reports


# Model arguments select an entry point only. Private answers stay with the native handler.
INTAKE = {
    'usage': ('usage', 'Client usage intake'),
    'budget_version': ('budget', 'Capture budget version'),
    'seal_period': ('budget', 'Seal monthly output'),
    'pooled_costs': ('allocations', 'Allocate staff costs by headcount'),
    'shared_services': ('allocations', 'Prepare shared-service allocation'),
    'bu_comparison': ('performance', 'Build BU comparison'),
    'progress_packet': ('progress', 'Capture progress packet'),
    'fixed_assets': ('finance_index', 'Show fixed asset stations'),
    'schedules': ('finance_index', 'Show schedule stations'),
    'forecast_stations': ('finance_index', 'Show forecast stations'),
    'forecast_runs': ('finance_index', 'Show forecast runs'),
    'contract_coverage': ('finance_index', 'Show contract register'),
    'payroll_stations': ('finance_index', 'Show my payroll work'),
    'accounts_stations': ('accounting', 'Check accounts progress'),
    'bu_stations': ('finance_index', 'Show BU stations'),
    'restatement': ('restatements', 'Request restatement'),
    'hr_request': ('hr_disclosures', 'Request HR disclosure'),
    'new_forecast': ('scenarios', 'Capture forecast scenario'),
    'roll_forward': ('scenarios', 'Roll forward forecast'),
    'report_adjustment': ('adjustments', 'Capture a reporting adjustment'),
}


def _targets(conversation):
    if conversation.persona != 'chidi' or not conversation.actor.is_active:
        raise PermissionDenied
    assistant.check(conversation.actor, conversation)
    options = dict(chat_lines.choices(conversation))
    if chat_reports._cases(conversation).filter(pk=conversation.case_id).exists():
        options.update(chat_reports.TITLES)
        options.update(reports='Choose a financial report', pack='Month-end pack of four reports')
    if not options:
        raise PermissionDenied
    options.update({name: prompt for name, (_, prompt) in INTAKE.items()})
    return options


def schema(conversation):
    options = _targets(conversation)
    return {
        'type': 'function',
        'function': {
            'name': 'prepare_work',
            'description': (
                'Open a private form or a scoped record list when the user wants to begin Finance work. '
                'This ends the conversation turn with a form instead of an answer. For investigation or eligibility '
                'questions use the relevant read tool. Use reports if the requested report type is unclear. This does not start a job, '
                'approve, post or send anything. Use a list to locate work without a number. Never use for confirmation.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {'target': {
                    'type': 'string', 'enum': list(options),
                    'description': '. '.join(f'{key} = {label}' for key, label in options.items()),
                }},
                'additionalProperties': False,
                'required': ['target'],
            },
        },
    }


def propose(conversation, question, key, **kwargs):
    # Discard all model arguments except the target.
    # A later, actor-authored turn must confirm the native proposal.
    target = kwargs.get('target')
    if set(kwargs) != {'target'} or type(target) is not str or target not in _targets(conversation):
        raise ValidationError('Choose a currently available Finance form.')
    if target in INTAKE:
        from .chat_operations import _tool
        name, prompt = INTAKE[target]
        return name, _tool(name).handle(conversation, prompt, {}, key)
    if target == 'pack':
        return 'reports', chat_reports.pack.handle(conversation, '', {}, key)
    if target == 'reports':
        return 'reports', chat_reports._choice({'action': 'readiness'}, key)
    if target in chat_reports.TITLES:
        return 'reports', chat_reports._period({'kind': target, 'action': 'readiness'}, key)
    hint = {'action': 'start', 'line': target}
    if target == chat_lines.INVOICE and len(question) <= 500 and not any(c in question for c in '\r\n;='):
        # Only the actor's own short sentence can identify an authorised project and billing basis.
        # Never feed the utterance into command parsing or let model arguments supply fields.
        hint['billing_request'] = question
    reply = chat_lines.handle(conversation, '', {}, key, hint=hint)
    if reply is None or reply.work_id or reply.state.get('flow') not in (None, 'start'):
        raise ValidationError('Please open the Finance form again.')
    return 'lines', reply

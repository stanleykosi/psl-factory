"""Let Tola's model-led loop open an authorised PMO intake form or resume active work.

Only the signed-in human supplies form values and confirmations. Model arguments
select an authorised PMO entry point or work number only.
"""
from django.core.exceptions import PermissionDenied, ValidationError

from . import assistant, chat_lines


COMPLETE_MILESTONE = 'complete_milestone'


def _targets(conversation):
    if conversation.persona != 'tola' or not conversation.actor.is_active:
        raise PermissionDenied
    assistant.check(conversation.actor, conversation)
    options = dict(chat_lines.choices(conversation))
    if not options:
        raise PermissionDenied
    # Milestone completion is a project-level action rather than a standalone line.
    if 'delivery-release/v1' in options or 'planning/v1' in options or 'pmo-weekly-report/v1' in options:
        options[COMPLETE_MILESTONE] = 'Complete a milestone'
    return options


def prepare_schema(conversation):
    options = _targets(conversation)
    return {
        'type': 'function',
        'function': {
            'name': 'prepare_work',
            'description': (
                'Open the native PMO intake form when the user explicitly wants to start, log or open a PMO process '
                '(such as a received bid, costing, engagement, planning, meeting minutes, issue, escalation, '
                'change request, emergency fix, weekly client report, leadership report, release readiness, '
                'hypercare, go-live acceptance, support handover, archive, project closure or milestone completion). '
                'This ends the turn with the intake form and never submits, approves or sends anything. '
                'Never call this for explanations, comparisons, readiness questions or hypotheticals.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'target': {
                        'type': 'string',
                        'enum': list(options),
                        'description': '. '.join(f'{key} = {label}' for key, label in options.items()),
                    },
                },
                'additionalProperties': False,
                'required': ['target'],
            },
        },
    }


def resume_schema():
    return {
        'type': 'function',
        'function': {
            'name': 'resume_work',
            'description': (
                'Resume, continue or inspect an active PMO work item so the user can see its current station, '
                'blockers and next action. Supply work_id if the user named a work number or it appeared in work/records; '
                'omit work_id to show the user’s active work items so they can pick one to resume. '
                'This ends the turn with the live work card and never approves or modifies anything.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'work_id': {
                        'type': 'integer',
                        'minimum': 1,
                        'maximum': 9999999999999999,
                    },
                },
                'additionalProperties': False,
                'required': [],
            },
        },
    }


def propose(conversation, question, key, **kwargs):
    target = kwargs.get('target')
    if set(kwargs) != {'target'} or type(target) is not str or target not in _targets(conversation):
        raise ValidationError('Choose a currently available PMO process.')
    if target == COMPLETE_MILESTONE:
        reply = chat_lines.handle(conversation, 'Complete a milestone', {}, key)
    else:
        reply = chat_lines.handle(conversation, '', {}, key, hint={'action': 'start', 'line': target})
    if reply is None or reply.work_id:
        raise ValidationError('Please open the PMO process form again.')
    return 'lines', reply


def resume(conversation, key, **kwargs):
    if conversation.persona != 'tola' or not conversation.actor.is_active:
        raise PermissionDenied
    assistant.check(conversation.actor, conversation)
    if not set(kwargs) <= {'work_id'}:
        raise ValidationError('Choose a valid PMO work item to resume.')
    work_id = kwargs.get('work_id')
    if work_id is not None and (type(work_id) is not int or not 1 <= work_id < 10**16):
        raise ValidationError('Choose a valid PMO work number.')
    prompt = f'Check progress on work #{work_id}' if work_id else 'Show my active work'
    reply = chat_lines.handle(conversation, prompt, {}, key)
    if reply is None:
        raise ValidationError('I couldn’t open that work item right now.')
    return 'lines', reply

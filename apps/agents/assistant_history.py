"""Owner-only conversation organisation. Keep messages, receipts and business work intact."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from . import assistant
from .assistant_models import AssistantConversation


def may_rename(row):
    if row.persona != 'zainab':
        return True
    if hasattr(row, '_recipient_only'):
        return not row._recipient_only
    return not assistant.payroll_report_only(row)


def after_conversation(rows, key):
    """Continue from a visible row, including moves from the pinned section to ordinary history."""
    current = get_object_or_404(rows.only('pk', 'case', 'pinned_at', 'updated_at'), pk=key)
    older = Q(updated_at__lt=current.updated_at) | Q(updated_at=current.updated_at, pk__lt=current.pk)
    same_pin = Q(pinned_at=current.pinned_at) & older
    if current.pinned_at is None:
        return rows.filter(same_pin)
    return rows.filter(same_pin | Q(pinned_at__lt=current.pinned_at) | Q(pinned_at__isnull=True))


@transaction.atomic
def organize(actor, conversation_id, action, name=None):
    """Apply absolute, repeatable actions without advancing the time of the last exchange."""
    row = get_object_or_404(AssistantConversation.objects.select_for_update(of=('self',)).select_related('case'),
                            pk=conversation_id, actor=actor)
    row.actor = actor
    try:
        assistant.check(actor, row)
    except PermissionDenied:
        raise Http404 from None
    if (action == 'rename') != (name is not None):
        raise ValidationError('Provide a name only when renaming a conversation.')
    changes = {}
    if action == 'rename':
        if not may_rename(row):
            raise PermissionDenied
        if not isinstance(name, str) or len(name) > 88 or '\x00' in name:
            raise ValidationError('Use up to 88 characters in the conversation name.')
        changes['custom_title'] = ' '.join(name.split()) or None
    elif action == 'archive':
        changes.update(archived_at=row.archived_at or timezone.now(), pinned_at=None)
    elif action == 'restore':
        changes['archived_at'] = None
    elif action == 'pin':
        if row.archived_at:
            raise ValidationError('Restore this conversation before pinning it.')
        changes['pinned_at'] = row.pinned_at or timezone.now()
    elif action == 'unpin':
        changes['pinned_at'] = None
    else:
        raise ValidationError('Choose a supported conversation action.')
    changed = [key for key, value in changes.items() if getattr(row, key) != value]
    if changed:
        for key in changed:
            setattr(row, key, changes[key])
        row.save(update_fields=changed)
    return row

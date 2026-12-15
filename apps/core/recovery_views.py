import uuid

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.password_validation import (
    CommonPasswordValidator, MinimumLengthValidator, NumericPasswordValidator, UserAttributeSimilarityValidator,
    validate_password,
)
from django.core.signing import BadSignature, Signer
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .account_delivery import valid_reset
from .alert_models import AccountDelivery

RESET_SESSION_KEY = 'factory_password_recovery'


class RecoveryPasswordForm(SetPasswordForm):
    def validate_password_for_user(self, user, password_field_name='password2'):
        password = self.cleaned_data.get(password_field_name)
        if password:
            try:
                validate_password(password, user, password_validators=[MinimumLengthValidator(12),
                    UserAttributeSimilarityValidator(), CommonPasswordValidator(), NumericPasswordValidator()])
            except forms.ValidationError as error:
                self.add_error(password_field_name, error)


@sensitive_variables('token')
def bind_recovery_session(request, token):
    request.session.pop(RESET_SESSION_KEY, None)
    try:
        key = uuid.UUID(Signer(salt='factory.password.recovery.v1').unsign(token))
    except (BadSignature, ValueError):
        return False
    row = AccountDelivery.objects.select_related('actor').filter(pk=key).first()
    if not row or not valid_reset(row, row.actor):
        return False
    request.session.cycle_key()
    request.session[RESET_SESSION_KEY] = str(key)
    return True


def recovery_session(request):
    key = request.session.get(RESET_SESSION_KEY)
    row = AccountDelivery.objects.select_related('actor').filter(pk=key).first() if key else None
    if not row or not valid_reset(row, row.actor):
        request.session.pop(RESET_SESSION_KEY, None)
        return None
    return row


@transaction.atomic
@sensitive_variables('data', 'form')
def change_recovered_password(request, row, data):
    actor = get_user_model().objects.select_for_update().get(pk=row.actor_id)
    row = AccountDelivery.objects.select_for_update().get(pk=row.pk)
    if not valid_reset(row, actor):
        request.session.pop(RESET_SESSION_KEY, None)
        return None, False
    form = RecoveryPasswordForm(actor, data)
    if not form.is_valid():
        return form, False
    form.save()
    row.consumed_at = timezone.now()
    row.save(update_fields=['consumed_at'])
    request.session.pop(RESET_SESSION_KEY, None)
    return form, True

"""Sending an issued invoice to the client by email (PSL's invoice rules, design engineer, 14 Dec 2026, rule 2).

Uses Django's mail settings. Sending is set up only when the deployment names the sending address
(`PSL_INVOICE_EMAIL_FROM`) and a mail server (`PSL_EMAIL_HOST`, with `PSL_EMAIL_PORT`, `PSL_EMAIL_USER` and
`PSL_EMAIL_PASSWORD`; config/settings.py). Until then nothing is sent and Finance downloads the PDF and records how it
was sent. Tests use Django's in-memory mail backend in place of a provider.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection

NOT_SET_UP = ('Sending invoices by email is not set up yet. Download the PDF, send it yourself and record how you sent it.')
SMTP = 'django.core.mail.backends.smtp.EmailBackend'


class NotSent(ValidationError):
    """Refused before anything left PSL Factory: nothing was sent."""


def configured():
    return bool(getattr(settings, 'INVOICE_EMAIL_FROM', '')) and (settings.EMAIL_BACKEND != SMTP or bool(settings.EMAIL_HOST))


def send(to, subject, body, filename, pdf, message_id):
    """Send one message with the PDF attached; returns the message id. Raises NotSent when sending is not set up."""
    if not configured():
        raise NotSent(NOT_SET_UP)
    message = EmailMessage(subject, body, settings.INVOICE_EMAIL_FROM, [to], headers={'Message-ID': message_id},
                           connection=get_connection(timeout=getattr(settings, 'EMAIL_TIMEOUT', None)))
    message.attach(filename, pdf, 'application/pdf')
    if message.send(fail_silently=False) != 1:
        raise NotSent('The mail server did not accept the message.')
    return message_id

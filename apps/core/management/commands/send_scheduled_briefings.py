"""Dispatch scheduled weekly executive/PMO/Finance briefings to opted-in staff via native account delivery."""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db.models import Q

from apps.core import account_delivery, briefings
from apps.core.alert_models import AlertPreference


class Command(BaseCommand):
    help = 'Queue scheduled weekly executive, PMO, and Finance briefings (and 25th month-end close nudges) for opted-in users.'

    def handle(self, *args, **options):
        prefs = AlertPreference.objects.filter(
            Q(email_requested=True) | Q(whatsapp_requested=True),
            actor__is_active=True,
        ).select_related('actor')
        checked = 0
        queued_users = 0
        for pref in prefs:
            checked += 1
            actor = pref.actor
            if briefings.scheduled_alerts(actor):
                account_delivery.queue_alerts(actor)
                queued_users += 1
        self.stdout.write(
            self.style.SUCCESS(f'Checked {checked} opted-in staff account(s); queued briefings for {queued_users} leader(s).')
        )

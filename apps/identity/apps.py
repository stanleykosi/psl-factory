from django.apps import AppConfig


class IdentityConfig(AppConfig):
    name = 'apps.identity'

    def ready(self):
        from . import staff_sessions  # noqa: F401 — register the ordinary login signal
        from django.db.models.signals import post_save

        from apps.policy.role_sync import membership_saved
        from .team_models import StaffMembership

        # 4 Dec 2026: Who does what (D05) follows staff roles; every membership change re-syncs the organisation.
        post_save.connect(membership_saved, sender=StaffMembership, dispatch_uid='psl.staff-role-sync')

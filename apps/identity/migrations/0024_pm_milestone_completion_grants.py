from django.db import migrations


def store(apps, schema_editor):
    """12 Dec 2026: each project's current PM gets milestone.complete on it (design engineer, finding 66).

    Uses the same rule as starting PMO work (pm_projects.store_missing_grants): only the person the project's current role
    assignment names as PM, and only the PM project actions. Nothing is stored for anyone else.
    """
    from django.contrib.auth import get_user_model

    from apps.core.models import Case
    from apps.identity.pm_projects import managed_cases, store_missing_grants
    from apps.identity.team_models import StaffMembership

    people = StaffMembership.objects.filter(active=True, role='pmo-lead', mode='member', user__is_active=True).values('user_id')
    for actor in get_user_model().objects.filter(pk__in=people):
        for case in Case.objects.filter(pk__in=managed_cases(actor), kind='project'):
            store_missing_grants(case, actor)


class Migration(migrations.Migration):
    # Only identity's own chain: on a fresh database no one is a PM yet, so the loop reads nothing from other apps. Depending
    # on later apps' migrations reorders the graph (workflows 0103 would run before identity's staff table exists).
    dependencies = [('identity', '0023_phase2_identity_indexes')]
    operations = [migrations.RunPython(store, migrations.RunPython.noop)]

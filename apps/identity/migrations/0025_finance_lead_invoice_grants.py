from django.db import migrations
from django.utils import timezone

GAP = 'factory.permission_missing'


def give(apps):
    """14 Dec 2026: each project's current Finance Lead gets the invoice line's actions on it (finance_projects), and work
    she started there that stopped only for one of them carries on.

    Same rule as a new Who does what version (finance_projects.store_missing_grants): only the current Finance Lead the
    project's current role assignment names Finance, and only the invoice line's actions. Production: her "Prepare an
    invoice" stopped at once at its agent step ("agent work on billing"). Woken: blocked work she runs on such a project,
    not cancelled or leased, whose recorded stop is still current and names one of these actions, which she now holds; it
    is set ready, as the factory does once a permission is held again (factory.resume_after_permission), and its held
    background request waits again, as factory_progress.wake_waiting does. Returns ({person: {case: actions}}, woken).
    """
    from django.contrib.auth import get_user_model

    from apps.core.models import Case
    from apps.identity.finance_projects import FINANCE_PROJECT_ACTIONS, finance_cases, store_missing_grants
    from apps.identity.services import can
    from apps.identity.team_models import StaffMembership

    people = StaffMembership.objects.filter(active=True, role='finance-lead', mode='lead', user__is_active=True).values('user_id')
    stored, projects = {}, {}
    for actor in get_user_model().objects.filter(pk__in=people):
        projects[actor.pk] = set(finance_cases(actor))
        for case in Case.objects.filter(pk__in=projects[actor.pk], kind='project').order_by('pk'):
            actions = store_missing_grants(case, actor)
            if actions:
                stored.setdefault(actor.pk, {})[case.pk] = actions
    if not any(projects.values()):
        return stored, []
    Work = apps.get_model('workflows', 'FactoryWork')
    Progress = apps.get_model('workflows', 'FactoryProgress')
    Audit = apps.get_model('core', 'Audit')
    now, woken = timezone.now(), []
    blocked = Work.objects.filter(status='blocked', cancel_requested=False, execution_binding__isnull=True,
                                  finding__startswith='Stopped: ', finding__contains='does not hold the permission',
                                  case_id__in={pk for cases in projects.values() for pk in cases}).order_by('pk')
    for work in blocked:
        person = work.preparer_id or work.actor_id
        if work.case_id not in projects.get(person, ()) or work.lease_until and work.lease_until > now:
            continue
        gap = Audit.objects.filter(case_id=work.case_id, action=GAP, data__work=work.pk).order_by('-pk').first()
        action = gap.data.get('permission') if gap and gap.data.get('revision') == work.revision else None
        if action not in FINANCE_PROJECT_ACTIONS or not can(get_user_model().objects.get(pk=person), Case.objects.get(pk=work.case_id), action):
            continue
        if not Work.objects.filter(pk=work.pk, status='blocked', revision=work.revision).update(
                status='ready', finding='', lease_until=None, revision=work.revision + 1):
            continue
        Audit.objects.create(case_id=work.case_id, actor_id=person, action='factory.permission_restored',
                             data={'work': work.pk, 'permission': action, 'by': 'identity.0025_finance_lead_invoice_grants'})
        Progress.objects.filter(work_id=work.pk, status='held').update(status='waiting', available_at=now, observation='',
                                                                      updated_at=now)
        woken.append(work.pk)
    return stored, woken


def forwards(apps, schema_editor):
    stored, woken = give(apps)
    for person, cases in stored.items():
        for case, actions in cases.items():
            print(f'\n  Finance Lead (account {person}) on project {case}: {", ".join(actions)}', end='')
    for work in woken:
        print(f'\n  Woke factory work {work}: its missing permission is now held', end='')


class Migration(migrations.Migration):
    # Only identity's own chain: on a fresh database no one is a Finance Lead yet, so nothing is read from other apps
    # (as 0024). Depending on later apps' migrations reorders the graph.
    dependencies = [('identity', '0024_pm_milestone_completion_grants')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]

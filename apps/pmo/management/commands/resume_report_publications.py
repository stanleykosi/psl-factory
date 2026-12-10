"""Carry on weekly reports and client minutes whose publication the database refused before D-245 (9 Dec 2026).

Until workflows 0128 the database refused the PM as publisher of an approved weekly report or client minutes (the
organisation's execution setting names nobody; the PM comes from Who does what). The refusal was not handled as a failure, so
the worker tried the same step again every few minutes and each try took one of the work's agent steps until none were left.

For each named work this command records every interrupted try as failed (the reason says why), gives back the steps those
tries took, and asks the background worker to carry on at once, so nobody has to press "Continue background work". Steps that
made progress stay counted, and nothing already recorded is changed or removed.

  python manage.py resume_report_publications --tenant psl                                      # lists, changes nothing
  python manage.py resume_report_publications --tenant psl --apply --resume-work 10 --resume-work 11
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from apps.core.services import event
from apps.workflows import factory_minutes, factory_reporting
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryActivity, FactoryAttempt, FactoryProgress, FactoryWork

LINES = (factory_minutes.DEFINITION, factory_reporting.DEFINITION)
FINISHED = ('verified', 'cancelled', 'followup_needed')
REASON = ('Publication refused by the database check before it accepted the PM from Who does what (D-245); '
          'this try made no change and its step is given back.')


def interrupted(work):
    """Planning tries of this work that started and never finished: each took one step and changed nothing."""
    settled = FactoryAttempt.objects.filter(activity_id=OuterRef('activity_id'), number=OuterRef('number'),
                                            phase__in=('observed', 'failed'))
    return list(FactoryAttempt.objects.filter(activity__work=work, activity__kind='ACT03', phase='started')
                .annotate(settled=Exists(settled)).filter(settled=False).order_by('pk'))


def describe(work):
    return f'Work {work.pk} ({work.case.title}, {work.request.get("reference", work.definition)})'


class Command(BaseCommand):
    help = 'Carry on weekly reports and client minutes whose publication was refused before D-245.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True)
        parser.add_argument('--apply', action='store_true', help='Make the change; without it only list.')
        parser.add_argument('--resume-work', type=int, action='append', default=[],
                            help='A weekly report or minutes work to carry on (needs --apply; repeat for more).')

    def handle(self, *args, tenant, apply=False, resume_work=(), **options):
        if resume_work and not apply:
            raise CommandError('--resume-work needs --apply.')
        if apply and not resume_work:
            raise CommandError('Name each work to carry on with --resume-work.')
        works = FactoryWork.objects.select_related('case').filter(case__tenant=tenant, definition__in=LINES).exclude(
            status__in=FINISHED).order_by('pk')
        if not apply:
            for work in works:
                tries = interrupted(work)
                self.stdout.write(f'{describe(work)}: {work.status}, {work.plan_revision} step(s) used, '
                                  f'{len(tries)} interrupted try(s) to give back. {work.finding[:120]}'.rstrip())
            self.stdout.write('Nothing was changed.')
            return
        for pk in resume_work:
            if not works.filter(pk=pk).exists():
                raise CommandError(f'Work {pk} is not an unfinished weekly report or minutes work in "{tenant}".')
        for pk in resume_work:
            self.stdout.write(self.resume(pk))

    def resume(self, pk):
        with transaction.atomic():
            work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'actor').get(pk=pk)
            if work.cancel_requested or work.status in FINISHED:
                raise CommandError(f'Work {pk} is {work.status}; nothing changed.')
            if work.lease_until and work.lease_until > timezone.now():
                raise CommandError(f'Work {pk} is being worked on right now; run this again in a few minutes.')
            tries = interrupted(work)
            for attempt in tries:
                FactoryAttempt.objects.create(activity=attempt.activity, number=attempt.number, phase='failed',
                                              fence=attempt.fence, observation=attempt.observation, result={'reason': REASON})
            FactoryActivity.objects.filter(pk__in={a.activity_id for a in tries}).exclude(
                attempts__phase='observed').update(status='failed')
            before = work.plan_revision
            work.plan_revision = max(0, before - len(tries))
            work.status, work.finding, work.observation_hash = 'ready', '', ''
            work.revision += 1
            work.save()
            event(work.execution_actor, work.case, 'factory.refused_publication_resumed', work=work.pk,
                  attempts=[a.pk for a in tries], steps_before=before, steps_after=work.plan_revision)
            wake_waiting(work.pk)
            # A request still marked running belongs to a worker whose try was refused (the work has no current lease).
            FactoryProgress.objects.filter(work=work, status='running').update(
                status='queued', token=None, observation='', available_at=timezone.now(), updated_at=timezone.now())
        return (f'{describe(work)}: {len(tries)} interrupted try(s) recorded as failed, steps {before} -> {work.plan_revision}; '
                'the background worker carries it on now.')

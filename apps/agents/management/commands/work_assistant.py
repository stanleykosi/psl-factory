from django.core.management.base import BaseCommand

from apps.agents.assistant import worker_once
from apps.agents import weekly_writer


class Command(BaseCommand):
    help = 'Process one saved synthetic department assistant request.'

    def handle(self, *args, **options):
        if weekly_writer.worker_once():
            self.stdout.write('Weekly report writing request processed')
        if worker_once():
            self.stdout.write('Assistant request processed')

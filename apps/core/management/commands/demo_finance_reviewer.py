"""Name the Finance Lead's current team members as demo Finance reviewers (psl-demo tenant only, synthetic, D-216).

Run after a Finance team member has accepted the Finance Lead's invitation and before the Finance lines are started.
`seed_demo_lines` runs the same repeatable step.
"""
from django.core.management.base import BaseCommand

from ._psl_demo_finance_reviewer import finance_reviewer


class Command(BaseCommand):
    help = "Name the Finance Lead's current team members as demo Finance reviewers in the psl-demo tenant."

    def handle(self, *args, **options):
        finance_reviewer(lambda text: self.stdout.write(text))

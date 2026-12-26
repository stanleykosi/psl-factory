from django.core.management.base import BaseCommand, CommandError


class RolloutCommand(BaseCommand):
    def report(self, text):
        encoding = getattr(self.stdout, 'encoding', None)
        if encoding:
            text = text.encode(encoding, errors='backslashreplace').decode(encoding)
        self.stdout.write(text)

    def check_refusals(self, refused):
        if refused:
            raise CommandError(f'Rollout incomplete. Projects refused: {refused}. See the project results above.')

"""Demo projects send nothing to a PSL user posing as the client: the PM records every client send (psl-demo only).

Synthetic demo data (D-216), a demo value and never PSL policy. A demo seeded earlier named a PSL user as the client recipient,
so minutes, weekly reports, escalations and SOW sends were "delivered" inside PSL. This publishes a new version of the project's
recipient grants without the client-audience rows (internal rows stay), through the policy service: the old version is superseded
and kept, with the actor, the reason and the audit event. Where no valid version is left, the component is retired for the project.
Repeatable: a project with no client-audience recipient is left alone. Development or demo environments only.

--project names one project outside the synthetic demo tenant (e.g. Lendora on the local live copy, whose values are demo
values entered by the team). It needs --reason, and the actor is the user who set up the current recipient version unless
--actor names one. Approved by the design engineer for Lendora on 10 Dec 2026.
"""
import os
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.policy.models import RegisteredReference
from apps.policy.services import resolve, save_draft, transition

from ._psl_demo_complete import admin, demo_projects

COMPONENT = 'D11.recipient_grant_refs'
REASON = ('Synthetic demo data (D-216): the project manager records every client send; no PSL user stands in as the client '
          'recipient (design engineer, 10 Dec 2026).')


def refs_of(value):
    """The (ref, version) pairs of a recipient value: a list of refs, one ref or one artifact reference."""
    if isinstance(value, dict):
        return [(value['artifact_ref'], value['artifact_version'])]
    return [(ref, 1) for ref in ([value] if isinstance(value, str) else value)]


class Command(BaseCommand):
    help = 'Demo only: remove the client-audience recipient so the PM records every client send.'

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument('--case', help='one demo project, by id')
        group.add_argument('--all-demo', action='store_true', help='every demo project')
        group.add_argument('--project', help='one project outside the demo tenant, by id (needs --reason)')
        parser.add_argument('--reason', help='why, recorded on the policy decision (required with --project)')
        parser.add_argument('--actor', help='username recorded as the actor (with --project; default: who set up the current version)')

    def handle(self, *args, case=None, all_demo=False, project=None, reason=None, actor=None, **options):
        environment = os.getenv('PSL_ENV', 'development')
        if environment not in ('development', 'demo'):
            raise CommandError(f'Refusing to run: PSL_ENV is {environment!r}; this is for development or demo only.')
        if project:
            if not (reason or '').strip():
                raise CommandError('--project needs --reason.')
            target = Case.objects.filter(pk=project, kind='project').first()
            if target is None:
                raise CommandError('No project has that id.')
            user = get_user_model().objects.get(username=actor) if actor else None
            self.stdout.write(f'{target.title}: {self.fix(target, actor=user, reason=reason.strip(), source="design-engineer:demo-value")}')
            return
        cases = demo_projects() if all_demo else demo_projects().filter(pk=case)
        if not all_demo and not cases:
            raise CommandError('No demo project has that id.')
        for project in cases:
            self.stdout.write(f'{project.title}: {self.fix(project)}')

    def fix(self, case, actor=None, reason=REASON, source='synthetic:psl-demo'):
        current = resolve(COMPONENT, case)
        if current.status != 'ACTIVE':
            return f'unchanged (recipient grants are {current.status.lower()})'
        old = current.configuration
        kept, dropped = [], []
        for ref, version in refs_of(old.envelope['value']):
            content = RegisteredReference.objects.get(case=case, ref=ref, version=version).content
            (dropped if content.get('audience') == 'client' else kept).append((ref, version, content))
        if not dropped:
            return 'unchanged (no client-audience recipient)'
        actor = actor or (old.created_by if source != 'synthetic:psl-demo' else admin())
        decision = add_evidence(actor, case.pk, 'policy_decision', reason, source)
        envelope = dict(old.envelope, human_decision_ref=f'evidence:{decision.pk}',
                        evidence_refs=[f'evidence:{decision.pk}'],
                        effective_from=(timezone.now() - timedelta(minutes=1)).isoformat(),
                        value=[ref for ref, _, _ in kept])
        try:
            config = save_draft(actor, case.pk, envelope)
            transition(actor, config.pk, 'validated')
            transition(actor, config.pk, 'active')
            outcome = f'revision {config.revision} replaces {old.revision}, keeping {len(kept)} internal row(s)'
        except ValidationError as error:
            # Not a valid version without a client row: retire the component so sending is not set up.
            transition(actor, old.pk, 'revoked')
            outcome = f'retired revision {old.revision} ({"; ".join(error.messages)[:120]})'
        return f'removed {len(dropped)} client-audience recipient(s): {outcome}'

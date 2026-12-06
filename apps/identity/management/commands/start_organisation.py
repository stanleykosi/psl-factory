"""Start a new, empty PSL organisation and invite its first administrator (3 Dec 2026).

The one step that cannot happen on a screen, because nobody can sign in yet. It records, with the product's own services:

1. a technical set-up account and the organisation's technical authority (create workspaces, manage access, invite
   staff), recorded by a technical superuser that is deactivated again at the end;
2. the organisation's home workspace, its Administration team, and the home as the place for organisation-wide rules
   and templates (the set-up account copies them into each new project, apps/policy/organisation_rules.py); PSL's
   permanent office address is recorded there too;
3. an invitation for the first administrator, as lead of that team, and prints the link to accept it.

No password is created: both technical accounts have unusable passwords, and the administrator sets their own when they
accept. After they accept, run it again with ``--confirm-admin <username>`` to give them the organisation's staff
administration authority and the right to write and switch on organisation rules on the home workspace, so they
invite everyone else, create teams, set roles and set the rules on screens. Nothing here invents a
business rule, a role appointment on a project or a person other than the one named.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case
from apps.identity import intake, staff, teams
from apps.identity.actions import ACTIONS
from apps.policy import organisation_rules

ROOT = '{tenant}-root'
SETUP = '{tenant}-setup'
HOME = '{tenant_upper}-HOME'
VALID_DAYS = 365


def authority(classification, *, create_cases):
    return {
        'format': 'psl.tenant-access/v3', 'create_cases': create_cases, 'manage_access': True, 'kinds': ['project'],
        'allowed_actions': sorted(set(ACTIONS)), 'initial_actions': sorted(set(ACTIONS)) if create_cases else ['case.read'],
        'classification': classification,
        'staff_lifecycle': {'invite_minutes': 60 * 24 * 7, 'allow_invite': True, 'allow_deactivation': True,
                            'allow_profile_edit': True, 'allow_roster': True},
    }


class Command(BaseCommand):
    help = 'Start a new, empty organisation and invite its first administrator; then confirm them after they accept.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--home', default='', help='Home workspace title, e.g. "PSL · organisation"')
        parser.add_argument('--admin-username', help='The first administrator\'s sign-in name (their email is fine)')
        parser.add_argument('--admin-name', help='Their full name')
        parser.add_argument('--admin-email', help='Their email address')
        parser.add_argument('--confirm-admin', metavar='USERNAME',
                            help='After they accepted: give this administrator the organisation\'s staff administration')
        parser.add_argument('--allow-bids', metavar='USERNAME',
                            help='Let this joined PMO Lead log received bids (each opens a new project workspace)')
        parser.add_argument('--synthetic', action='store_true', help='Mark the organisation as test data')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        try:
            if o['allow_bids']:
                self.allow_bids(tenant, o['allow_bids'].strip().lower(), o['synthetic'])
            elif o['confirm_admin']:
                self.confirm(tenant, o['confirm_admin'].strip().lower(), o['synthetic'])
            else:
                for key in ('admin_username', 'admin_name', 'admin_email'):
                    if not o[key]:
                        raise CommandError(f'--{key.replace("_", "-")} is required to start an organisation')
                self.start(tenant, o['home'] or f'{tenant.upper()} · organisation', o['admin_username'],
                           o['admin_name'], o['admin_email'], o['synthetic'])
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None

    def root(self, tenant):
        users = get_user_model().objects
        root = users.filter(username=ROOT.format(tenant=tenant)).first()
        if root is None:
            root = users.create_superuser(ROOT.format(tenant=tenant))
            root.set_unusable_password()
        root.is_active = True
        root.save()
        return root

    @transaction.atomic
    def start(self, tenant, home_title, username, name, email, synthetic):
        users = get_user_model().objects
        if Case.objects.filter(tenant=tenant).exists():
            raise CommandError(f'Organisation "{tenant}" already has workspaces; nothing was changed.')
        classification = 'synthetic' if synthetic else 'operational'
        root = self.root(tenant)
        setup = users.create_user(SETUP.format(tenant=tenant), first_name='Organisation set-up')
        setup.set_unusable_password()
        setup.save()
        until = timezone.now() + timedelta(days=VALID_DAYS)
        intake.provision(root, setup, tenant, authority(classification, create_cases=True), until, True,
                         'Organisation start: technical set-up account; not a business appointment.')
        home = intake.create_case(setup, tenant, HOME.format(tenant_upper=tenant.upper()), home_title, 'project')
        team = teams.create_team(setup, home.pk, 'admin', 'Administration')
        organisation_rules.register(setup, home, setup)
        # 5 Dec 2026: the organisation's permanent office address (PSL's) and PSL's SOW template, which every project copies.
        organisation_rules.record_address(tenant, synthetic)
        home.refresh_from_db(fields=['revision'])
        organisation_rules.load_sow_template(home)
        home.refresh_from_db(fields=['revision'])
        invitation, token = staff.invite_person(setup, home.pk, username, name, email, home.revision, role='admin',
                                                mode='lead', team_id=team.pk)
        root.is_active = False
        root.save()
        self.stdout.write(f'Organisation "{tenant}" started: home workspace "{home.title}", team "{team.name}".')
        self.stdout.write(f'Invitation for {name} <{email}> as lead of Administration (valid 7 days).')
        self.stdout.write(f'Send them this link (no email is sent): /staff/join#{token}')
        self.stdout.write(f'After they accept, run: manage.py start_organisation --tenant {tenant} '
                          f'--confirm-admin {invitation.username}' + (' --synthetic' if synthetic else ''))

    @transaction.atomic
    def allow_bids(self, tenant, username, synthetic):
        """4 Dec 2026: a joined PMO Lead logs received bids. Logging one opens the bid's own project workspace, so they
        need the organisation's permission to open project workspaces, and only that: no staff administration, and on
        the new workspace only the bid's own actions (rfp_fresh_intake.GRANTS)."""
        from apps.identity.team_models import StaffMembership
        from apps.pmo.rfp_fresh_intake import GRANTS

        person = get_user_model().objects.filter(username=username, is_active=True).first()
        if person is None:
            raise CommandError(f'No active account "{username}" yet: they need to accept their invitation first.')
        if not StaffMembership.objects.filter(user=person, active=True, role='pmo-lead', mode='lead',
                                              case__tenant=tenant).exists():
            raise CommandError(f'{username} is not a PMO Lead in "{tenant}"; only a PMO Lead logs received bids.')
        actions = sorted(GRANTS)
        value = {'format': 'psl.tenant-access/v1', 'create_cases': True, 'manage_access': False, 'kinds': ['project'],
                 'classification': 'synthetic' if synthetic else 'operational', 'allowed_actions': actions,
                 'initial_actions': actions}
        root = self.root(tenant)
        intake.provision(root, person, tenant, value, timezone.now() + timedelta(days=VALID_DAYS), True,
                         'PMO Lead logs received bids for the organisation; not a business appointment.')
        root.is_active = False
        root.save()
        self.stdout.write(f'{username} can now log received bids for "{tenant}" (Start work, Log a received bid).')

    @transaction.atomic
    def confirm(self, tenant, username, synthetic):
        users = get_user_model().objects
        admin = users.filter(username=username, is_active=True).first()
        if admin is None:
            raise CommandError(f'No active account "{username}" yet: they need to accept the invitation first.')
        root = self.root(tenant)
        intake.provision(root, admin, tenant, authority('synthetic' if synthetic else 'operational', create_cases=True),
                         timezone.now() + timedelta(days=VALID_DAYS), True,
                         'Organisation administrator confirmed after accepting their invitation.')
        root.is_active = False
        root.save()
        self.stdout.write(f'{username} now administers organisation "{tenant}": they can invite people, create teams and '
                          'set roles in Setup.')

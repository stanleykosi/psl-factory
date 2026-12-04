"""4 Dec 2026: invitations sent by the organisation's Administration lead can be accepted.

The staff membership guard admitted a person only when the inviter held a stored `case.read` grant on the workspace.
An organisation started with `start_organisation` has an administrator who works through their staff role (the
Administration team lead on the home workspace) and holds no stored grants there, so every invitation they sent failed
on acceptance. The guard now also accepts an inviter who is the active, active-account lead of the `admin` team on that
same workspace. Every other condition (the exact invitation, the inviter's own current authority with manage_access and
allow_invite/allow_profile_edit, classification, expiry, no broad grants for the new member, the team's role) is
unchanged. The same applies to a team lead inviting their own members: the authority behind that lead may belong to
the Administration lead (psl_staff_team_inviter). Built on the guard as migration 0019 left it.
"""
from importlib import import_module

from django.db import migrations

# The membership guard as 0019 left it (team leads may invite their own members), not the older 0016 text.
CURRENT = import_module('apps.identity.migrations.0019_team_invitation_authority')
FUNCTION = CURRENT.MEMBERSHIP
INVITER = CURRENT.LEAD_AUTHORITY.split('CREATE FUNCTION psl_staff_team_invitation_guard()', 1)[0]
GRANT_ONLY = """AND EXISTS (SELECT 1 FROM identity_grant g JOIN auth_user u ON u.id=g.user_id
            WHERE g.case_id=c.id AND g.user_id=i.actor_id AND u.is_active AND g.action='case.read' AND g.active)"""
GRANT_OR_ADMIN_LEAD = """AND (EXISTS (SELECT 1 FROM identity_grant g JOIN auth_user u ON u.id=g.user_id
            WHERE g.case_id=c.id AND g.user_id=i.actor_id AND u.is_active AND g.action='case.read' AND g.active)
          OR EXISTS (SELECT 1 FROM identity_staffmembership lead JOIN auth_user lu ON lu.id=lead.user_id
            WHERE lead.case_id=c.id AND lead.user_id=i.actor_id AND lu.is_active AND lead.active
              AND lead.role='admin' AND lead.mode='lead'))"""
# A team lead's invitation is backed by the authority of whoever admitted that lead: accept the Administration lead too.
INVITER_GRANT = """AND EXISTS(SELECT 1 FROM identity_grant g JOIN auth_user admin ON admin.id=g.user_id
        WHERE g.case_id=cid AND g.user_id=cfg.user_id AND admin.is_active AND g.active AND g.action='case.read')"""
INVITER_GRANT_OR_ADMIN_LEAD = """AND (EXISTS(SELECT 1 FROM identity_grant g JOIN auth_user admin ON admin.id=g.user_id
        WHERE g.case_id=cid AND g.user_id=cfg.user_id AND admin.is_active AND g.active AND g.action='case.read')
      OR EXISTS(SELECT 1 FROM identity_staffmembership lead JOIN auth_user lu ON lu.id=lead.user_id
        WHERE lead.case_id=cid AND lead.user_id=cfg.user_id AND lu.is_active AND lead.active
          AND lead.role='admin' AND lead.mode='lead'))"""
assert FUNCTION.count(GRANT_ONLY) == 1, 'the invitation branch of the membership guard changed'
assert INVITER.count(INVITER_GRANT) == 1, 'the team inviter check changed'
INVITER_BEFORE = INVITER.replace('CREATE FUNCTION psl_staff_team_inviter', 'CREATE OR REPLACE FUNCTION psl_staff_team_inviter', 1)
FORWARD = FUNCTION.replace(GRANT_ONLY, GRANT_OR_ADMIN_LEAD, 1) + INVITER_BEFORE.replace(INVITER_GRANT, INVITER_GRANT_OR_ADMIN_LEAD, 1)
BACKWARD = FUNCTION + INVITER_BEFORE


class Migration(migrations.Migration):

    dependencies = [
        ('identity', '0021_current_pmo_direct_planning'),
    ]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]

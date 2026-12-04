"""4 Dec 2026: invitations sent by the organisation's Administration lead can be accepted.

The staff membership guard admitted a person only when the inviter held a stored `case.read` grant on the workspace.
An organisation started with `start_organisation` has an administrator who works through their staff role (the
Administration team lead on the home workspace) and holds no stored grants there, so every invitation they sent failed
on acceptance. The guard now also accepts an inviter who is the active, active-account lead of the `admin` team on that
same workspace. Every other condition (the exact invitation, the inviter's own current authority with manage_access and
allow_invite/allow_profile_edit, classification, expiry, no broad grants for the new member, the team's role) is
unchanged.
"""
from importlib import import_module

from django.db import migrations

CURRENT = import_module('apps.identity.migrations.0016_reviewed_staff_scope_move')
FUNCTION = CURRENT.MEMBERSHIP.replace(' IF NOT NEW.active OR EXISTS', CURRENT.MOVE + ' IF NOT NEW.active OR EXISTS', 1)
GRANT_ONLY = """AND EXISTS (SELECT 1 FROM identity_grant g JOIN auth_user u ON u.id=g.user_id
            WHERE g.case_id=c.id AND g.user_id=i.actor_id AND u.is_active AND g.action='case.read' AND g.active)"""
GRANT_OR_ADMIN_LEAD = """AND (EXISTS (SELECT 1 FROM identity_grant g JOIN auth_user u ON u.id=g.user_id
            WHERE g.case_id=c.id AND g.user_id=i.actor_id AND u.is_active AND g.action='case.read' AND g.active)
          OR EXISTS (SELECT 1 FROM identity_staffmembership lead JOIN auth_user lu ON lu.id=lead.user_id
            WHERE lead.case_id=c.id AND lead.user_id=i.actor_id AND lu.is_active AND lead.active
              AND lead.role='admin' AND lead.mode='lead'))"""
assert FUNCTION.count(GRANT_ONLY) == 1, 'the invitation branch of the membership guard changed'
FORWARD = FUNCTION.replace(GRANT_ONLY, GRANT_OR_ADMIN_LEAD, 1)


class Migration(migrations.Migration):

    dependencies = [
        ('identity', '0021_current_pmo_direct_planning'),
    ]

    operations = [migrations.RunSQL(FORWARD, FUNCTION)]

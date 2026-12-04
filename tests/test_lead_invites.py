"""5 Dec 2026: a team lead invites their own team's members; the admin does not have to.

Real services and PostgreSQL, through the same endpoints the new screen calls.
"""
import re

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.models import Case
from apps.identity import staff, teams
from apps.identity.team_models import StaffMembership, StaffTeam
from tests.test_start_organisation import run

PASS = 'a-throwaway-test-passphrase-91'


class LeadInviteTests(TestCase):
    def setUp(self):
        out = run('--tenant', 'acme', '--admin-username', 'ada@acme.example', '--admin-name', 'Ada Admin',
                  '--admin-email', 'ada@acme.example')
        staff.accept(re.search(r'/staff/join#(\S+)', out).group(1), PASS)
        run('--tenant', 'acme', '--confirm-admin', 'ada@acme.example')
        self.users = get_user_model().objects
        self.ada = self.users.get(username='ada@acme.example')
        self.home = Case.objects.get(tenant='acme')
        self.pmo = teams.create_team(self.ada, self.home.pk, 'pmo-lead', 'Project management')
        self.fin = teams.create_team(self.ada, self.home.pk, 'finance-lead', 'Finance team')
        self.kemi = self.admit('kemi', 'pmo-lead', 'lead', self.pmo)
        self.fola = self.admit('fola', 'finance-lead', 'lead', self.fin)

    def admit(self, name, role, mode, team):
        self.home.refresh_from_db(fields=['revision'])
        _, token = staff.invite_person(self.ada, self.home.pk, f'{name}@acme.example', name.title(), f'{name}@acme.example',
                                       self.home.revision, role=role, mode=mode, team_id=team.pk)
        staff.accept(token, PASS)
        return self.users.get(username=f'{name}@acme.example')

    def invite(self, user, **over):
        # A person who is refused still sends the lead's real authority and membership: the server must refuse on its own check.
        self.client.force_login(self.kemi)
        info = self.client.get(f'/api/v1/setup/{self.home.pk}/invitations?team_id={self.pmo.pk}').json()
        self.client.force_login(user)
        body = {'revision': info['revision'], 'name': 'Pele PM', 'username': 'pele@acme.example', 'email': 'pele@acme.example',
                'authority_id': info['authority_id'], 'membership_id': info['membership_id'], 'role': 'pmo-lead',
                'mode': 'member', 'team_id': self.pmo.pk, 'preceding_id': None, **over}
        return self.client.post(f'/api/v1/setup/{self.home.pk}/invitations', body, content_type='application/json')

    def test_a_lead_invites_a_member_who_joins_the_lead_team_and_can_get_a_new_link(self):
        response = self.invite(self.kemi)
        self.assertEqual(response.status_code, 201, response.content)
        first = response.json()
        self.assertEqual((first['invitation']['mode'], first['invitation']['team_id']), ('member', self.pmo.pk))
        listed = self.client.get(f'/api/v1/setup/{self.home.pk}/invitations?team_id={self.pmo.pk}').json()
        self.assertEqual([(r['username'], r['status']) for r in listed['invitations']], [('pele@acme.example', 'pending')])
        # "Get a new link": the same person, role and team, replacing the earlier invitation.
        again = self.invite(self.kemi, preceding_id=first['invitation']['id'])
        self.assertEqual(again.status_code, 201, again.content)
        token = again.json()['join_url'].split('#')[1]
        listed = self.client.get(f'/api/v1/setup/{self.home.pk}/invitations?team_id={self.pmo.pk}').json()
        self.assertEqual(sorted(r['status'] for r in listed['invitations']), ['pending', 'superseded'])
        staff.accept(token, PASS)
        pele = self.users.get(username='pele@acme.example')
        self.assertTrue(StaffMembership.objects.filter(user=pele, case=self.home, role='pmo-lead', mode='member',
                                                       team=self.pmo, active=True).exists())
        mine = self.client.get('/api/v1/setup/my-teams').json()['teams']
        self.assertEqual([(t['team_id'], t['can_invite']) for t in mine], [(self.pmo.pk, True)])
        self.assertEqual(sorted(m['mode'] for m in mine[0]['members']), ['lead', 'member'])

    def test_a_member_cannot_invite_and_a_lead_cannot_invite_into_another_team_or_role(self):
        first = self.invite(self.kemi).json()
        staff.accept(first['join_url'].split('#')[1], PASS)
        pele = self.users.get(username='pele@acme.example')
        self.assertEqual(self.invite(pele, username='x@acme.example', email='x@acme.example').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/setup/my-teams').json()['teams'], [])
        self.assertEqual(self.invite(self.kemi, team_id=self.fin.pk, role='finance-lead').status_code, 404)
        self.assertGreaterEqual(self.invite(self.kemi, role='finance-lead', username='z@acme.example',
                                            email='z@acme.example').status_code, 400)
        self.assertGreaterEqual(self.invite(self.kemi, mode='lead', username='y@acme.example',
                                            email='y@acme.example').status_code, 400)

    def test_my_teams_shows_only_the_signed_in_leads_own_teams(self):
        self.client.force_login(self.fola)
        mine = self.client.get('/api/v1/setup/my-teams').json()['teams']
        self.assertEqual([(t['team'], t['can_invite']) for t in mine], [('Finance team', True)])
        self.assertNotIn('Project management', str(mine))
        self.client.force_login(self.users.create_user('nobody'))
        self.assertEqual(self.client.get('/api/v1/setup/my-teams').json()['teams'], [])
        me = self.client.get('/api/v1/me').json()
        self.assertFalse(next(d for d in me['destinations'] if d['key'] == 'setup')['available'])
        self.client.force_login(self.kemi)
        me = self.client.get('/api/v1/me').json()
        self.assertTrue(next(d for d in me['destinations'] if d['key'] == 'setup')['available'])

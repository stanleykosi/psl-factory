import hashlib
import json
import os
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.utils import timezone
from apps.core.models import Case
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.models import RegisteredReference
from apps.policy.registry import components
from apps.policy.services import save_draft, transition
from apps.core.management.commands.seed_demo import ACTIONS


def use_environment(test, values):
    """Set environment values for one test, and afterwards undo only those.

    patch.dict puts the whole environment back as it found it. Used as a cleanup in a test whose class is decorated with patch.dict, it
    runs after the decorator is undone and brings the decorator's values back for every later test in the same worker."""
    before = {key: os.environ.get(key) for key in values}

    def restore():
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    test.addCleanup(restore)
    os.environ.update(values)


def setup_case(kind='project', synthetic=True, username='human',case_id=None):
    actor = get_user_model().objects.create_user(username=username, password='test-only-password')
    case = Case.objects.create(**({'id':case_id} if case_id else {}),tenant='test-tenant',title='Test engagement',kind=kind,synthetic=synthetic)
    Grant.objects.bulk_create([Grant(user=actor, case=case, action=action) for action in ACTIONS])
    return actor,case


def grant_fixture_actions(case, user):
    """Fill missing fixture grants without replacing any existing disabled grants."""
    existing = set(Grant.objects.filter(case=case, user=user).values_list('action', flat=True))
    Grant.objects.bulk_create([Grant(case=case, user=user, action=action)
                               for action in dict.fromkeys(ACTIONS) if action not in existing])


def admit_department(owner, case, role, *, member=False):
    from apps.identity import intake, staff, teams

    root = get_user_model().objects.create_superuser(f'synthetic-{role}-admission-root')
    intake.provision(root, owner, case.tenant, {
        'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True,
        'kinds': ['project'], 'allowed_actions': ['case.read'], 'initial_actions': ['case.read'],
        'classification': 'synthetic', 'staff_lifecycle': {'invite_minutes': 30, 'allow_invite': True,
            'allow_deactivation': True, 'allow_profile_edit': True, 'allow_roster': True},
    }, timezone.now() + timedelta(hours=1), True, 'Synthetic department access for write checks')
    team = teams.create_team(owner, case.pk, role, f'Sample {role}')

    def invite(actor, mode):
        username = f'synthetic-{role}-{mode}'
        _, token = staff.invite_person(actor, case.pk, username, username, f'{username}@example.invalid',
                                      rev(case), role=role, mode=mode, team_id=team.pk)
        return staff.accept(token, 'synthetic-department-password')

    lead = invite(owner, 'lead')
    return lead, invite(lead, 'member') if member else None


def worker_test_environment(connection):
    database = connection.settings_dict['NAME']
    if connection.vendor != 'postgresql' or not database.startswith('test_'):
        raise RuntimeError('A subprocess test requires an isolated PostgreSQL test database.')
    # A worker connects to the database that its parent already prepared.
    return {**os.environ, 'PGDATABASE': database, 'DJANGO_SETTINGS_MODULE': 'config.settings'}


def check_investigation_progress(test, actor, work, label):
    from apps.agents.factory_catalogue import SyntheticFactoryCoordinator
    from apps.workflows import factory

    client = test.client
    client.force_login(actor)
    api = f'/api/v1/work/{work.pk}'

    class ObserveInvestigation(SyntheticFactoryCoordinator):
        def choose(self, context):
            test.assertEqual(context['eligible'], ['ACT04'])
            response = client.get(api)
            test.assertEqual(response.status_code, 200, response.content)
            test.assertIn('no-store', response['Cache-Control'])
            active = response.json()
            test.assertEqual(active['state'], 'processing')
            test.assertEqual(active['current_activity'], {'label': label, 'watching': True})
            return super().choose(context)

    test.assertNotIn('current_activity', client.get(api).json())
    test.assertTrue(factory.run_once(work.pk, provider=ObserveInvestigation()))
    test.assertNotIn('current_activity', client.get(api).json())


def envelope(case, component, value, evidence):
    return {'slot_id': components()[component]['parent_decision_id'], 'component_id':component,
        'component_schema_ref':components()[component]['schema_ref'], 'schema_version':'1',
        'subject_scope':{'kind':'project' if case.kind=='project' else 'service','ref':str(case.pk)},
        'policy_revision':1,'lifecycle':'draft','effective_from':(timezone.now()-timedelta(days=1)).isoformat(),
        'effective_until':None,'evidence_refs':[f'evidence:{evidence.pk}'],'human_decision_ref':f'evidence:{evidence.pk}',
        'implementation_id':'psl.reference-validation','implementation_version':'1',
        'reviewed_implementation_ref':'code:apps/policy/services.py#reference-validation-v1',
        'value':value,'fixture_scope':'synthetic_test' if case.synthetic else 'operational'}


def activate(actor,case,component,value,evidence):
    config=save_draft(actor,case.pk,envelope(case,component,value,evidence))
    transition(actor,config.pk,'validated'); transition(actor,config.pk,'active')
    return config


def roles(actor,case,evidence):
    refs=[]
    for i,role in enumerate(['PM','Head of PMO','CEO','PMO Lead','Finance']):
        content={'role':role,'user_id':actor.pk}
        ref=f'role:{i}'
        RegisteredReference.objects.create(case=case,ref=ref,schema_ref='schema:psl/role-assignment/v1',
            content=content,sha256=hashlib.sha256(json.dumps(content,sort_keys=True,separators=(',',':')).encode()).hexdigest(),evidence=evidence)
        refs.append(ref)
    return activate(actor,case,'D05.role_principal_assignments',refs,evidence)


def project_evidence(actor,case):
    return {k:add_evidence(actor,case.pk,k,f'Example {k} content','synthetic:test') for k in
        ['requirements','engineering_estimate','security_estimate','plan','costing','sow','signature','completion','policy_decision']}


def rev(case):
    case.refresh_from_db(); return case.revision


def prepared(actor,case):
    from apps.pmo.services import prepare_baseline
    e=project_evidence(actor,case)
    roles(actor,case,e['policy_decision'])
    prepare_baseline(actor,case.pk,e['plan'].pk,e['costing'].pk,e['sow'].pk,rev(case))
    return e


def signed(actor,case):
    from apps.pmo.services import decide, sign_baseline
    e=prepared(actor,case)
    for role in ['PM','Head of PMO','CEO','PMO Lead']:
        decide(actor,case.pk,role,rev(case))
    from .signature_helpers import packet_for
    packet_for(actor,case,e)
    sign_baseline(actor,case.pk,e['signature'].pk,rev(case))
    return e

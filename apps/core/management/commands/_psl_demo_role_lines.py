"""D-217 demo top-up: what lets the demo's CEO and Finance Lead start the lines their roles now offer (psl-demo only).

Repeatable; `_psl_demo_complete.complete` calls `role_lines` last. Synthetic demo data (D-216), never PSL policy or real
approvers:

* Folake (CEO) logs received bids: the same narrowed create-cases authority the PMO Lead holds for it.
* "PSL Finance · business unit totals, December": a BU project whose event-source rule names Ada (Finance Lead) and
  Folake (CEO) as readers, with one supplied event source each, captured and not yet reviewed. Either can start BU totals
  from it; the work then waits on the source review by the existing synthetic BU reviewer (bu-reviewer), who is not them.

2 Dec 2026 (the design engineer's decisions), same labels:

* "PSL HR · payroll run, January": a payroll project whose access rule (F16) names Ngozi, Amaka and Folake (CEO) as
  readers, with its request and inputs ready and no work started, so Folake can start payroll. A new project rather than
  a new rule version on the November or December run: their captured inputs are pinned to the rule they were read under.
* Tunde and Chinedu, the project managers, join the PMO as members (pmo-lead, member), so Start work offers them the
  PMO member lines. Their role is placed in "PSL PMO · project managers", a workspace with nothing else in it: placing a
  role in a workspace revokes the person's grants there, and their own projects keep theirs. On the projects whose role
  assignment names them PM, their grants keep counting for PMO work (apps/identity/pm_projects.py).
"""
import json
from datetime import timedelta
from functools import partial
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

TENANT = 'psl-demo'
LABEL = 'Synthetic demo data (D-216)'
BU_SLUG = 'bu-second'
BU_TITLE = 'PSL Finance · business unit totals, December'
# The synthetic reviewer of the first BU project; it is the independent reviewer here too.
BU_REVIEWER = 'bu-reviewer-bu-totals@psl-demo.test'


PAYROLL_SLUG = 'payroll-ceo'
PAYROLL_TITLE = 'PSL HR · payroll run, January'
PMO_SLUG = 'pmo-members'
PMO_TITLE = 'PSL PMO · project managers'
PMO_MEMBERS = ('tunde', 'chinedu')


def role_lines(log):
    ceo_received_bid(log)
    bu_readers(log)
    ceo_payroll(log)
    pmo_members(log)


def ceo_payroll(log):
    from ._psl_demo_lines import PEOPLE, named, new_case, payroll, person
    who = {key: person(key) for key in PEOPLE}
    with transaction.atomic(), named(PAYROLL_SLUG) as helpers:
        case = new_case(PAYROLL_SLUG, PAYROLL_TITLE)
        if case is None:
            return
        helpers.only(case)
        payroll(case, who, start=False, readers=('ngozi', 'amaka', 'folake'))
    log(f'payroll readers: {PAYROLL_TITLE} names Ngozi, Amaka and Folake ({LABEL})')


def pmo_members(log):
    from uuid import NAMESPACE_URL, uuid4, uuid5

    from apps.core.models import Case
    from apps.identity import scope_moves, teams
    from apps.identity.team_models import StaffMembership, StaffTeam
    from ._psl_demo_lines import grant, new_case, operate, person
    admin = get_user_model().objects.get(username='psl-demo-setup')
    with transaction.atomic():
        case = new_case(PMO_SLUG, PMO_TITLE) or Case.objects.get(pk=uuid5(NAMESPACE_URL, f'psl-demo/lines/{PMO_SLUG}'))
        operate(case, admin)
        team = (StaffTeam.objects.filter(case=case, role='pmo-lead').first()
                or teams.create_team(admin, case.pk, 'pmo-lead', 'Project management'))
        placed = []
        for key in PMO_MEMBERS:
            user = person(key)
            if StaffMembership.objects.filter(user=user, active=True, role='pmo-lead').exists():
                continue
            grant(case, user, ['case.read'])
            case.refresh_from_db()
            preview = scope_moves.prepare(admin, case, user.pk, 'pmo-lead', 'member', team.pk)
            scope_moves.apply(admin, case.pk, user.pk, 'pmo-lead', 'member', team.pk, preview['fingerprint'],
                              str(uuid4()), f'{user.get_full_name()} joins the PMO as a member ({LABEL})')
            placed.append(key)
    log(f'PMO members: {", ".join(placed) or "already placed"} in {PMO_TITLE}')


def ceo_received_bid(log):
    from apps.identity import intake
    from apps.pmo import rfp_fresh_intake
    from ._psl_demo_lines import person
    folake = person('folake')
    if rfp_fresh_intake.available(folake).exists():
        return
    users = get_user_model().objects
    root = users.get(username='psl-demo-root')
    was_active = root.is_active
    root.is_active = True
    root.save()
    try:
        intake.provision(root, folake, TENANT, {
            'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': False, 'kinds': ['project'],
            'allowed_actions': sorted(rfp_fresh_intake.GRANTS), 'initial_actions': sorted(rfp_fresh_intake.GRANTS),
            'classification': 'synthetic',
        }, timezone.now() + timedelta(days=180), True, f'{LABEL}: the CEO logs received bids.')
    finally:
        root.is_active = was_active
        root.save()
    log('received bid: the CEO may log a bid')


def bu_readers(log):
    from apps.policy.bu_validators import SOURCE
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    from tests import bu_helpers, payroll_helpers
    from ._psl_demo_lines import named, new_case, operate, person
    users = get_user_model().objects
    reviewer = users.filter(username=BU_REVIEWER).first()
    if reviewer is None:
        log(f'BU readers: {BU_REVIEWER} is missing; run seed_demo_lines for bu-totals first')
        return
    readers = [person('ada'), person('folake')]
    with transaction.atomic(), named(BU_SLUG) as helpers:
        case = new_case(BU_SLUG, BU_TITLE)
        if case is None:
            return
        helpers.only(case)
        owner = users.create_user('bu-source-owner', first_name=f'BU source owner ({LABEL})')
        operate(case, owner)

        def principal(role):
            if role == 'reviewer':
                return reviewer
            return users.create_user(f'bu-{role}', first_name=f'BU totals {role} ({LABEL})')

        original = bu_helpers.policy

        def policy(f, key, value):
            if key == SOURCE:
                value = dict(value, reader_ids=sorted({*value['reader_ids'], *(user.pk for user in readers)}))
            return original(f, key, value)

        with (patch.object(bu_helpers, 'policy', policy),
              patch.object(bu_helpers, 'payroll_fixture', side_effect=partial(
                  payroll_helpers.fixture, context=(owner, case), principal=principal))):
            data = bu_helpers.fixture()
        profile = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-bu.json').read_text())
        profile.pop('classification')
        config = draft_operator_policy(data['preparer'], case.pk, 'OPS.factory_bu_execution', profile,
                                       data['e']['policy_decision'].pk, timezone.now())
        transition(data['preparer'], config.pk, 'validated')
        transition(data['preparer'], config.pk, 'active')
        for reader in readers:
            bu_helpers.source(data, key=f'events-{reader.pk}', reference=f'december-events-{reader.pk}')
    log(f'BU readers: {BU_TITLE} names Ada and Folake; the review waits on {BU_REVIEWER}')

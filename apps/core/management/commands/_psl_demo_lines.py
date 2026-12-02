"""One synthetic work item for every production line, for the PSL demo (psl-demo tenant only).

Each line gets its own small synthetic project so the demo shows no empty screen. Every record is made through the real
services, by the same sample builders the design acceptance runs use (tests/railway_*_seed.py, tests/test_*.py), pointed at
the demo cast. Nothing here is PSL policy: amounts, rules and the people behind the placeholder roles are synthetic, the
costing rule stays the template (D-214) and any engineering lead is a placeholder until go-live.

A line's project is built once: if its project already exists it is left alone, so the seed is repeatable.
"""
import json
from datetime import timedelta
from functools import partial
from pathlib import Path
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.identity.actions import ACTIONS
from apps.identity.models import Grant
from apps.workflows import factory
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryWork

TENANT = 'psl-demo'
DOMAIN = '@psl-demo.test'
PEOPLE = {'tunde': 'tunde.bello', 'chinedu': 'chinedu.okeke', 'kemi': 'kemi.adebayo', 'ada': 'ada.okafor',
          'folake': 'folake.bello', 'ngozi': 'ngozi.adeyemi', 'amaka': 'amaka.obi'}


def person(key):
    return get_user_model().objects.get(username=PEOPLE[key] + DOMAIN)


def grant(case, user, actions):
    for action in dict.fromkeys(actions):
        Grant.objects.get_or_create(case=case, user=user, action=action, defaults={'active': True})


def see(case, user, definition, extra=()):
    """What a person needs to find this line's work on their own list."""
    grant(case, user, ['case.read', 'factory.read', DEFINITIONS[definition]['read'], *extra])


def new_case(slug, title):
    """The line's project, or None when it was already made."""
    case, created = Case.objects.get_or_create(pk=uuid5(NAMESPACE_URL, f'psl-demo/lines/{slug}'), defaults={
        'tenant': TENANT, 'title': title, 'kind': 'project', 'synthetic': True})
    if (case.tenant, case.title, case.kind, case.synthetic) != (TENANT, title, 'project', True):
        raise RuntimeError(f'The project for "{title}" is taken by another record')
    return case if created else None


def operate(case, user):
    grant(case, user, ACTIONS)


def maker(case, label):
    """The synthetic preparer behind a finance or leadership item: a no-sign-in account holding the project's actions.

    The demo's leads and members hold staff scopes, which narrow what a per-project grant gives them, so they find and
    review this work through their scope instead of preparing it.
    """
    user = get_user_model().objects.create_user('preparer', first_name=label)
    operate(case, user)
    return user


class named:
    """Every synthetic helper account made inside the block gets a psl-demo sign-in name and no usable password."""

    def __init__(self, slug):
        self.slug, self.users = slug, get_user_model().objects

    def __enter__(self):
        create = self.users.create_user

        def create_user(*args, **values):
            name = values.pop('username', None) or args[0]
            user = create(f'{name}-{self.slug}{DOMAIN}', **values)
            if user.has_usable_password():
                user.set_unusable_password()
                user.save()
            return user

        self.patch = patch.object(self.users, 'create_user', side_effect=create_user)
        self.patch.start()
        self.workers = []
        return self

    def only(self, case):
        """Keep the sample builders' background worker to this project: it must not run the demo's other work."""
        from apps.workflows import services
        from tests import test_delivery
        for module in (services, test_delivery):
            patcher = patch.object(module, 'run_once', partial(services.run_once, case_id=case.pk))
            patcher.start()
            self.workers.append(patcher)

    def __exit__(self, *exc):
        for patcher in self.workers:
            patcher.stop()
        self.patch.stop()


def newest(case, definition):
    return FactoryWork.objects.filter(case=case, definition=definition).order_by('-pk').first()


# -- delivery lines ----------------------------------------------------------------------------------------------

def go_live(case, who):
    from tests.railway_go_live_signature_walkthrough_seed import create_sample
    create_sample(case, who['tunde'], who['kemi'], {})
    see(case, who['tunde'], 'delivery-go-live/v1')
    return 'delivery-go-live/v1'


def hypercare(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_stability
    operate(case, who['tunde'])
    prepare_stability(who['tunde'], case)
    return 'delivery-hypercare/v1'


def archive(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_archive
    operate(case, who['tunde'])
    prepare_archive(who['tunde'], case)
    return 'delivery-archive/v1'


def handover(case, who):
    from tests import test_delivery, test_factory_handover
    operate(case, who['chinedu'])
    with patch.object(test_delivery, 'setup_case', return_value=(who['chinedu'], case)):
        entry = test_factory_handover.setup()
    test_factory_handover.ready(entry)
    factory.run_until_wait(entry.work.pk)
    return 'delivery-handover/v1'


def closure(case, who):
    from tests.railway_closure_walkthrough_seed import create_sample
    create_sample(case, who['kemi'], who['folake'], {})
    see(case, who['folake'], 'delivery-closure/v1')
    return 'delivery-closure/v1'


# -- PMO lines ---------------------------------------------------------------------------------------------------

def change(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_normal_change_refusal
    operate(case, who['chinedu'])
    prepare_normal_change_refusal(who['chinedu'], case)
    return 'pmo-change/v1'


def emergency(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_emergency
    operate(case, who['tunde'])
    prepare_emergency(who['tunde'], case, verified_sources=True)
    return 'pmo-emergency/v1'


def name_pmo_lead(case, who, work):
    """Kemi is the PMO Lead: she is named for the PMO Lead and Head of PMO roles and holds the escalation decision."""
    from apps.identity import role_factory_decisions
    from apps.identity.team_models import StaffMembership
    from apps.policy.role_assignments import COMPONENT, draft
    from apps.policy.services import active_component, reference_values, transition
    from tests.helpers import rev
    admin = get_user_model().objects.get(username='psl-demo-setup')
    operate(case, admin)
    proof = case.evidence.filter(kind='policy_decision').order_by('pk').first()
    current = reference_values(active_component(COMPONENT, case))
    roles = [dict(row, user_id=who['kemi'].pk) if row['role'] in ('PMO Lead', 'Head of PMO') else row
             for row in current]
    if roles != current:
        config = draft(admin, case.pk, roles, proof.pk, timezone.now())
        transition(admin, config.pk, 'validated')
        transition(admin, config.pk, 'active')
    member = StaffMembership.objects.filter(case=case, user=who['kemi'], active=True, role='pmo-lead').first()
    if member is None:
        # Kemi's staff role is placed in one workspace; a work assignment needs her placed in this one too.
        from uuid import uuid4
        from apps.identity import scope_moves, teams
        from apps.identity.team_models import StaffTeam
        grant(case, who['kemi'], ['case.read'])
        team = (StaffTeam.objects.filter(case=case, role='pmo-lead').first()
                or teams.create_team(admin, case.pk, 'pmo-lead', 'Project management'))
        case.refresh_from_db()
        preview = scope_moves.prepare(admin, case, who['kemi'].pk, 'pmo-lead', 'lead', team.pk)
        scope_moves.apply(admin, case.pk, who['kemi'].pk, 'pmo-lead', 'lead', team.pk, preview['fingerprint'],
                          str(uuid4()), 'Kemi Adebayo holds the PMO Lead decisions on this project in the PSL demo')
        member = StaffMembership.objects.get(case=case, user=who['kemi'], active=True, role='pmo-lead')
    role_factory_decisions.assign(admin, case.pk, member.pk, work.pk, 'escalation', None, None, rev(case))


def escalation(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_escalation
    operate(case, who['tunde'])
    work = prepare_escalation(who['tunde'], case)
    name_pmo_lead(case, who, work)
    return 'pmo-escalation/v1'


def leadership(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_leadership
    m = maker(case, 'Leadership report preparer (automated)')
    prepare_leadership(m, case)
    return 'pmo-leadership-report/v1'


def leadership_tuesday(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_leadership
    m = maker(case, 'Leadership report preparer (automated)')
    prepare_leadership(m, case, tuesday=True)
    return 'pmo-leadership-report/v1'


def minutes(case, who):
    from tests import document_helpers, test_factory_minutes
    operate(case, who['tunde'])
    with patch.object(document_helpers, 'setup_case', return_value=(who['tunde'], case)):
        sample = test_factory_minutes.FactoryMinutesTests()
        sample.setUp()
    work = sample.start(outward=True)
    sample.advance()
    return 'pmo-minutes/v1'


# -- finance lines -----------------------------------------------------------------------------------------------

def invoice(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_invoice_release
    m = maker(case, 'Invoice preparer (automated)')
    work = prepare_invoice_release(m, case)
    return 'pmo-finance/v1'


def accounts(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_accounts
    m = maker(case, 'Accounts preparer (automated)')
    prepare_accounts(m, case)
    return 'finance-accounts/v1'


def assets(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_assets
    m = maker(case, 'Asset schedule preparer (automated)')
    prepare_assets(m, case)
    return 'finance-ppe/v1'


def schedules(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_schedules
    m = maker(case, 'Income schedule preparer (automated)')
    prepare_schedules(m, case)
    return 'finance-schedules/v1'


def forecast(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_forecast
    m = maker(case, 'Cash forecast preparer (automated)')
    prepare_forecast(m, case)
    return 'finance-forecast/v1'


def ledger(case, who):
    from tests import ledger_helpers, test_factory_ledger
    m = maker(case, 'Ledger preparer (automated)')
    sample = test_factory_ledger.FactoryLedgerTests()
    with patch.object(ledger_helpers, 'setup_case', return_value=(m, case)):
        sample.fixture_factory = lambda: ledger_helpers.fixture(reviewer_username='ledger-independent-reviewer')
        sample.setUp()
    work = sample.start()
    factory.run_until_wait(work.pk)
    return 'finance-ledger/v1'


def bu_totals(case, who):
    from tests import bu_helpers, payroll_helpers
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    from apps.workflows import factory_bu
    from tests.helpers import rev
    users = get_user_model().objects
    owner = users.create_user('bu-source-owner')
    operate(case, owner)

    def principal(role):
        return users.create_user(f'bu-{role}', first_name=f'BU totals {role} (automated)')

    with patch.object(bu_helpers, 'payroll_fixture', side_effect=partial(
            payroll_helpers.fixture, context=(owner, case), principal=principal)):
        data = bu_helpers.fixture()
    preparer = data['preparer']
    profile = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-bu.json').read_text())
    profile.pop('classification')
    config = draft_operator_policy(preparer, case.pk, 'OPS.factory_bu_execution', profile,
                                   data['e']['policy_decision'].pk, timezone.now())
    transition(preparer, config.pk, 'validated')
    transition(preparer, config.pk, 'active')
    original = bu_helpers.rule(data)
    bu_helpers.review(data, original)
    inputs = {'mode': 'staff', 'payroll_id': data['match'].pk, 'source_id': None,
              'rule_ids': [original.pk], 'comparison': None}
    work = factory_bu.start(preparer, case.pk, 'PSL-DEMO-BU-TOTALS', inputs, case.title, rev(case))
    factory.run_until_wait(work.pk)
    return 'finance-bu/v1'


def payroll(case, who, start=True, readers=('ngozi', 'amaka')):
    """A payroll run whose access rule (F16) names Ngozi and Amaka (or the `readers` given) as its restricted readers.

    They are HR staff, so the nomination is the only thing that opens this project's payroll to them: the same policy
    path the rest of the demo uses (access rule, HR disclosure and authority, role assignment), then the HR receipt each
    of them records as a named recipient. Nobody else gains access.
    """
    from apps.finance import hrfinance
    from apps.policy.hrfinance_validators import AUTHORITY as HR_AUTH, DISCLOSURE as HR_DATA
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.payroll_validators import ACCESS
    from apps.policy.services import register_reference, transition
    from apps.workflows import factory_payroll
    from tests import payroll_helpers
    from tests.helpers import rev
    operator, users = maker(case, 'Payroll preparer (automated)'), get_user_model().objects
    # Fresh objects: a person's payroll-reader answer is kept on the object, and a project made earlier in this run
    # (the second payroll project) must not be answered from that.
    readers = [get_user_model().objects.get(pk=who[key].pk) for key in readers]
    ids = [reader.pk for reader in readers]

    def principal(role):
        return operator if role == 'preparer' else users.create_user(f'payroll-{role}', first_name=f'Payroll {role} (automated)')

    columns = {'row_ref': 'Ref', 'employee_id': 'Staff ID', 'component': 'Pay code', 'amount': 'Total'}
    originals = payroll_helpers.policy, payroll_helpers.hr_policy, payroll_helpers.activate, hrfinance.need

    def policy(f, key, value):
        if key == ACCESS:
            value = dict(value, reader_ids=[*value['reader_ids'], *ids])
        return originals[0](f, key, value)

    def hr_policy(owner, c, key, value, evidence):
        if key == HR_AUTH:
            value = dict(value, assignments=[*value['assignments'], *({'user_id': pk, 'role': 'Finance', 'purpose': 'receive'}
                                                                      for pk in ids)])
        if key == HR_DATA:
            value = dict(value, recipient_ids=[*value['recipient_ids'], *ids])
        return originals[1](owner, c, key, value, evidence)

    def activate(owner, c, component, refs, evidence):
        if component == 'D05.role_principal_assignments':
            refs = [*refs, *(register_reference(owner, c.pk, f'payroll-role:{pk}:Finance', 'schema:psl/role-assignment/v1',
                                                {'user_id': pk, 'role': 'Finance'}, evidence.pk).ref for pk in ids)]
        return originals[2](owner, c, component, refs, evidence)

    def need(actor, case_id, reference, payload, *rest):
        return originals[3](actor, case_id, reference, dict(payload, recipient_ids=[*payload['recipient_ids'], *ids]), *rest)

    with (patch.object(payroll_helpers, 'policy', policy), patch.object(payroll_helpers, 'hr_policy', hr_policy),
          patch.object(payroll_helpers, 'activate', activate), patch.object(hrfinance, 'need', need)):
        sample = payroll_helpers.fixture(
            employee_ids=['DEMO-STAFF-001', 'DEMO-STAFF-002'], context=(operator, case), principal=principal,
            payroll_layouts=[{'format': 'csv', 'delimiter': ',', 'columns': columns},
                             {'format': 'xlsx', 'sheet': 'Payroll', 'columns': columns}])
    for reader in readers:
        hrfinance.receive(reader, case.pk, sample['hr'].pk, f'hr-receipt:{reader.pk}',
                          sample['e']['hr_disclosure_decision'].pk, rev(case))
    value = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-payroll.json').read_text())
    value.pop('classification')
    config = draft_operator_policy(operator, case.pk, 'OPS.factory_payroll_execution', value,
                                   sample['e']['policy_decision'].pk, timezone.now())
    transition(operator, config.pk, 'validated')
    transition(operator, config.pk, 'active')
    if not start:
        return None
    selection = {'input_ids': [row.pk for row in sample['inputs']], 'hr_snapshot_id': sample['hr'].pk}
    factory_payroll.start(operator, case.pk, 'PSL-DEMO-PAYROLL', sample['request'].pk, selection,
                          'Payroll run for the demo staff (synthetic)', rev(case))
    return 'finance-payroll/v1'


def payroll_second(case, who):
    """A second payroll run for the same readers, with its request and inputs ready and no work started."""
    return payroll(case, who, start=False)


def planning_second(case, who):
    """A project with a planning packet and its department rules, and no planning work started."""
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    from tests import planning_helpers
    operate(case, who['tunde'])
    sample = planning_helpers.fixture(configured=True, username='planning-human', context=(who['tunde'], case))
    value = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-planning.json').read_text())
    value.pop('classification')
    config = draft_operator_policy(who['tunde'], case.pk, 'OPS.factory_planning_execution', value,
                                   sample['e']['policy_decision'].pk, timezone.now())
    transition(who['tunde'], config.pk, 'validated')
    transition(who['tunde'], config.pk, 'active')
    return None


def payments(case, who):
    """An issued invoice with a short payment: what the payments screen and the reminders read. Not a work item."""
    from apps.finance import invoice_delivery, invoices
    from tests import settlement_helpers as settlement
    from tests.helpers import rev
    from tests.obligation_helpers import approve_identified
    ada = maker(case, 'Payments preparer (automated)')
    with patch.object(settlement, 'setup_case', return_value=(ada, case)):
        _, _, coverage, prep, evidence = settlement.fixture()
    invoice = settlement.draft(ada, case, prep, reference='DEMO-SHORT-PAYMENT')
    approve_identified(ada, case, invoice, evidence)
    job = invoices.reserve(ada, case.pk, invoice.pk, 'issue', 'Finance', rev(case))
    invoice_delivery.run_once(case_id=case.pk, job_id=job.pk)
    receipt, lot = settlement.receipt(ada, case, amount='2.00', ref='demo-short-payment')
    settlement.assign(ada, case, receipt, coverage, evidence)
    from apps.finance.models import InvoiceIssue
    settlement.allocate(ada, case, lot, InvoiceIssue.objects.get(invoice=invoice), '2.00', evidence, key='demo-short-payment')
    return None


# -- second sources ------------------------------------------------------------------------------------------------
# The first project of a line holds work that a no-sign-in preparer started, so a demo person who opens the same source
# is told to correct that work. These projects hold the same kind of source and no work: the person whose role does the
# work starts it. Nothing on them is PSL policy.

def ledger_second(case, who):
    from tests import ledger_helpers, test_factory_ledger
    m = maker(case, 'Ledger preparer (automated)')
    sample = test_factory_ledger.FactoryLedgerTests()
    with patch.object(ledger_helpers, 'setup_case', return_value=(m, case)):
        sample.fixture_factory = lambda: ledger_helpers.fixture(reviewer_username='ledger-independent-reviewer')
        sample.setUp()
    return None


def assets_second(case, who):
    from tests import finance_analysis_helpers, test_factory_ppe
    m = maker(case, 'Asset schedule preparer (automated)')
    with patch.object(finance_analysis_helpers, 'setup_case', return_value=(m, case)):
        test_factory_ppe.FactoryPPETests().setUp()
    return None


def forecast_second(case, who):
    from tests import forecast_helpers, test_factory_forecast
    m = maker(case, 'Cash forecast preparer (automated)')
    with patch.object(forecast_helpers, 'setup_case', return_value=(m, case)):
        test_factory_forecast.ForecastFactoryTests().setUp()
    return None


def accounts_second(case, who):
    from apps.workflows import factory_accounting
    from tests import factory_accounting_helpers, finance_analysis_helpers as source
    m = maker(case, 'Accounts preparer (automated)')
    with patch.object(source, 'setup_case', return_value=(m, case)):
        _, _, evidence, _, _, ledger, template, _ = source.fixture()
    with patch.object(factory_accounting, 'start', return_value=None):
        factory_accounting_helpers.configured(m, case, evidence, ledger, template, source.METRICS)
    return None


def emergency_second(case, who):
    from tests import test_commercial_changes, test_emergencies, test_factory_emergency
    operate(case, who['tunde'])
    with patch.object(test_emergencies, 'fixture', side_effect=lambda *, existing:
                      test_commercial_changes.fixture(existing=existing, context=(who['tunde'], case))):
        entry = test_factory_emergency.FactoryEmergencyTests()
        entry.setUp()
    entry.policies()
    entry.clocks()
    entry.glpi()
    return None


def closure_second(case, who):
    """The closure report and retrospective of a second project, with no closure work started."""
    from apps.policy.role_assignments import COMPONENT, draft
    from apps.policy.services import active_component, reference_values, transition
    from tests import test_delivery, test_factory_closure
    from tests.document_helpers import artifact
    from tests.helpers import rev
    from tests.railway_closure_walkthrough_seed import HEAD_ACTIONS, QUALITY_ACTIONS
    from tests.signature_helpers import reaffirm_for
    quality, head, pm = who['kemi'], who['folake'], who['tunde']
    sponsor = get_user_model().objects.create_user(f'closure-report-builder-{case.pk.hex[:8]}',
                                                   first_name='Closure report builder (automated)')
    grant(case, sponsor, ACTIONS)
    grant(case, quality, QUALITY_ACTIONS)
    grant(case, head, HEAD_ACTIONS)
    operate(case, pm)
    entry = test_delivery.DeliveryFixture()
    entry.setup_delivery(context=(sponsor, case))
    proof = entry.evidence('policy_decision', 'Synthetic appointments for this closure sample.')
    roles = [row for row in reference_values(active_component(COMPONENT, case)) if row['role'] != 'Head of PMO']
    roles += [{'role': 'Head of PMO', 'user_id': head.pk}, {'role': 'PMO Lead', 'user_id': quality.pk}]
    assignments = draft(sponsor, case.pk, roles, proof.pk, timezone.now())
    transition(sponsor, assignments.pk, 'validated')
    transition(sponsor, assignments.pk, 'active')
    reaffirm_for(sponsor, case)
    artifact(sponsor, case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
             {'rules': [{'role': 'Head of PMO', 'actions': ['return']}]}, proof)
    entry.closure_selected = entry.closing()
    test_factory_closure.setup(base=entry, review=True, capture=False)
    return None


def engagement_second(case, who):
    """A project with the route C source and the PMO Lead's engagement rules, and no engagement work started."""
    from apps.policy.change_drafts import draft_standard_policy
    from apps.policy.engagement_validators import ASSIGN, REGISTER
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    from .seed_psl_demo import Command
    users = get_user_model().objects
    admin = users.get(username='psl-demo-setup')
    operate(case, admin)
    operate(case, who['tunde'])
    owner = add_evidence(admin, case.pk, 'policy_decision', 'Synthetic engagement rules for the demo (not PSL policy).',
                         'synthetic:psl-demo')
    add_evidence(admin, case.pk, 'product_input', 'Product paper for the Ajah Water metering app (demo record).',
                 'synthetic:psl-demo')
    seed = Command()
    seed.admin = admin
    seed.users = {**who, 'placeholder_eng': users.get(username='psl-demo-placeholder-engineering-lead'),
                  'placeholder_po': users.get(username='psl-demo-placeholder-product-owner')}
    seed.roles(case, owner, 'tunde')
    matrix = json.loads(Path(settings.BASE_DIR, 'fixtures/rfp.json').read_text())['decision_matrix']
    matrix['rfp']['assignment_roles'] = ['PMO Lead']
    config = draft_standard_policy(admin, case.pk, 'D05.decision_action_matrix', matrix, owner.pk,
                                   timezone.now() - timedelta(minutes=1))
    transition(admin, config.pk, 'validated')
    transition(admin, config.pk, 'active')
    value = json.loads(Path(settings.BASE_DIR, 'fixtures/engagement-intake.json').read_text())
    for component, rules in ((ASSIGN, value['assignment']), (REGISTER, value['registration'])):
        config = draft_operator_policy(admin, case.pk, component, rules, owner.pk, timezone.now() - timedelta(minutes=1))
        transition(admin, config.pk, 'validated')
        transition(admin, config.pk, 'active')
    profile = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-engagement.json').read_text())
    profile.pop('classification')
    config = draft_operator_policy(admin, case.pk, 'OPS.factory_engagement_execution', profile, owner.pk,
                                   timezone.now() - timedelta(minutes=1))
    transition(admin, config.pk, 'validated')
    transition(admin, config.pk, 'active')
    return None


# (slug, project title, builder). Titles follow the demo's "Client · product" style; the finance projects are PSL's own.
LINES = [
    ('go-live', 'Ikeja Clinics · booking portal', go_live),
    ('hypercare', 'Surulere Pay · wallet app', hypercare),
    ('archive', 'Lekki Retail · loyalty app', archive),
    ('handover', 'Yaba Learning · classroom app', handover),
    ('closure', 'Apapa Freight · customs portal', closure),
    ('change', 'Epe Agro · field-sales app', change),
    ('emergency', 'Badagry Telecom · billing portal', emergency),
    ('escalation', 'Oshodi Transit · ticketing app', escalation),
    ('minutes', 'Gbagada Foods · supplier portal', minutes),
    ('leadership', 'PSL leadership · monthly report', leadership),
    ('leadership-tuesday', 'PSL leadership · Tuesday report', leadership_tuesday),
    ('invoice', 'PSL Finance · invoice awaiting release', invoice),
    ('accounts', 'PSL Finance · management accounts, October', accounts),
    ('assets', 'PSL Finance · fixed asset schedule', assets),
    ('schedules', 'PSL Finance · income schedule', schedules),
    ('forecast', 'PSL Finance · cash forecast', forecast),
    ('ledger', 'PSL Finance · ledger source check', ledger),
    ('bu-totals', 'PSL Finance · business unit totals', bu_totals),
    ('payroll-readers', 'PSL HR · payroll run, November', payroll),
    ('payments', 'PSL Finance · client payments', payments),
    ('payroll-second', 'PSL HR · payroll run, December', payroll_second),
    ('planning-second', 'Agege Bank · loyalty app', planning_second),
    ('ledger-second', 'PSL Finance · ledger source check, November', ledger_second),
    ('assets-second', 'PSL Finance · fixed asset schedule, November', assets_second),
    ('forecast-second', 'PSL Finance · cash forecast, November', forecast_second),
    ('accounts-second', 'PSL Finance · management accounts, November', accounts_second),
    ('emergency-second', 'Ikorodu Gas · meter app', emergency_second),
    ('closure-second', 'Mushin Bank · mobile app', closure_second),
    ('engagement-second', 'Ajah Water · metering app', engagement_second),
]


def issue_followup(who):
    """A new issue on Delta, followed up with its owner (the PM): the owner acknowledges and the work waits for progress.

    It is a separate issue so that Lagoon's ISS-0233 keeps the state its placeholder escalation (D-216) was raised on.
    """
    from apps.core.models import Evidence
    from apps.pmo.issues import log_issue
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    from apps.workflows import factory_issues
    from tests.helpers import rev
    case = Case.objects.get(tenant=TENANT, synthetic=True, title='Delta Foods · ordering app')
    if FactoryWork.objects.filter(case=case, definition='pmo-issues/v1').exists():
        return None
    admin, pm = get_user_model().objects.get(username='psl-demo-setup'), who['chinedu']
    owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
    incident = add_evidence(admin, case.pk, 'incident', 'Order confirmations arrive twice for some customers (demo record).',
                            'synthetic:psl-demo')
    state = log_issue(pm, case.pk, 'ISS-0234', 'Order confirmations arrive twice', 'Defect', pm.pk,
                      'Find which orders were confirmed twice', incident.pk, 'Raised by the client during testing',
                      rev(case), 'Medium')
    profile = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-issues.json').read_text())
    profile.pop('classification')
    config = draft_operator_policy(admin, case.pk, 'OPS.factory_issue_execution', profile, owner.pk,
                                   timezone.now() - timedelta(minutes=1))
    transition(admin, config.pk, 'validated')
    transition(admin, config.pk, 'active')
    grant(case, pm, ['issue.read', 'issue.work', 'issue.manage', 'factory.start', 'factory.read', 'agent.issues'])
    work = factory_issues.start(pm, case.pk, 'PSL-DEMO-ISSUE-ISS-0234', state.issue_id, rev(case))
    factory.run_until_wait(work.pk)
    work.refresh_from_db()
    task = factory_issues.tasks(work).get(status='open')
    factory_issues.respond(pm, work.pk, work.revision, rev(case), task.pk, task.revision, 'acknowledge', incident.pk,
                           'The owner acknowledges the double confirmations', 'Check the order log for repeats')
    factory.run_until_wait(work.pk)
    return work


def seed_lines(log, only=None):
    """Build each missing line; returns (built, kept, failed)."""
    who = {key: person(key) for key in PEOPLE}
    built, kept, failed = [], [], []
    for slug, title, builder in LINES:
        if only and slug not in only:
            continue
        try:
            with transaction.atomic(), named(slug) as helpers:
                case = new_case(slug, title)
                if case is None:
                    kept.append(slug)
                    continue
                helpers.only(case)
                definition = builder(case, who)
                work = newest(case, definition) if definition else None
                if definition and work is None:
                    raise RuntimeError(f'no {definition} work item was made')
                log(f'{slug}: ' + (f'{definition} work {work.pk} is {work.status}' if work else 'records made'))
                built.append(slug)
        except Exception as exc:
            log(f'{slug}: FAILED {type(exc).__name__}: {str(exc)[:300]}')
            failed.append(slug)
    if not only or 'issues' in only:
        try:
            with transaction.atomic():
                work = issue_followup(who)
            (built if work else kept).append('issues')
            if work:
                log(f'issues: pmo-issues/v1 work {work.pk} is {work.status}')
        except Exception as exc:
            log(f'issues: FAILED {type(exc).__name__}: {str(exc)[:300]}')
            failed.append('issues')
    return built, kept, failed

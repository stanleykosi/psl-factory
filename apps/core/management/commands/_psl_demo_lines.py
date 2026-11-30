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


def escalation(case, who):
    from tests.railway_batch_walkthrough_seed import prepare_escalation
    operate(case, who['tunde'])
    prepare_escalation(who['tunde'], case)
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


def payroll(case, who):
    """A payroll run whose access rule (F16) names Ngozi and Amaka as its restricted readers.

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
    readers = [who['ngozi'], who['amaka']]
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
    selection = {'input_ids': [row.pk for row in sample['inputs']], 'hr_snapshot_id': sample['hr'].pk}
    factory_payroll.start(operator, case.pk, 'PSL-DEMO-PAYROLL', sample['request'].pk, selection,
                          'Payroll run for the demo staff (synthetic)', rev(case))
    return 'finance-payroll/v1'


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

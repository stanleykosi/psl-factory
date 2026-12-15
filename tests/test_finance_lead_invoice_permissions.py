"""14 Dec 2026: the project's Finance Lead runs the invoice line by role, from "Prepare an invoice" to Paid.

Real services and PostgreSQL. The Finance Lead is placed into her staff role through a reviewed scope move, and role sync
names her Finance in each project's Who does what (D05), as on production; nobody gives her a project grant by hand. PSL's
invoice rules are put in force with `apply_rules` (#368). Then, on a client-signed project: she starts "Prepare an invoice"
for the stage billed on signing → the line runs past its agent step (ACT03, "agent work on billing") to a draft → she
approves it → it is issued as PSL-INV-<year>-0001 → she records it sent by hand → part payment → the rest → Paid. She
gets nothing on a project whose Who does what does not name her, losing her Finance role takes it all away, and a PMO
member or a Finance member still cannot record a payment. The migration gives current Finance Leads the actions and wakes
only the work that stopped for one of them (production: "Prepare an invoice" stopped at ACT03); the woken work runs on to
0001, and a correction she asks for and approves herself voids it and its replacement 0002 names it. Providers are the
existing synthetic test ones.
"""
from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase
from django.utils import timezone

from apps.core.models import Audit, Case
from apps.finance import invoice_replacements, invoice_sends, invoice_state, payment_records, psl_invoice_rules
from apps.finance.invoice_numbers import of_invoice
from apps.finance.models import InvoiceNumber
from apps.identity import intake, teams
from apps.identity.actions import ACTIONS
from apps.identity.factory_access import project_actions
from apps.identity.finance_projects import FINANCE_PROJECT_ACTIONS
from apps.identity.models import Grant
from apps.identity.services import can
from apps.identity.team_models import StaffMembership
from apps.workflows.models import FactoryActivity, FactoryProgress, FactoryWork
from tests.billing_helpers import evidence
from tests.helpers import rev
from tests import test_invoicing_flow, test_psl_invoice_rules
from tests.test_invoicing_flow import SignedSow
from tests.test_lines_by_role import place
from tests.test_pm_projects import name_roles

# Independently listed from PSL's invoice rules (#368) and the line's run path, not read from FINANCE_PROJECT_ACTIONS.
INVOICE_LINE = {'agent.billing', 'finance.invoice.review', 'finance.invoice.issue', 'finance.invoice.deliver',
                'finance.cash.record', 'finance.cash.verify', 'finance.cash.assign', 'finance.cash.allocate',
                'finance.invoice.correction.draft', 'finance.correction.review', 'finance.invoice.correct'}
MIGRATION = 'apps.identity.migrations.0025_finance_lead_invoice_grants'


def fresh(user):
    """A new object for the same person: the Finance Lead's projects are kept per object, as a request loads them afresh."""
    return get_user_model().objects.get(pk=user.pk)


def governed_investigation(act):
    """Production runs the line with the governed coordinator, whose investigation step (ACT04) is the native billing
    agent ("agent work on billing", apps/agents/billing.py). The synthetic planner these tests use would read the source
    with the generic extractor instead, so that one step runs as on production; planning stays synthetic."""
    def run(work, choice, value, *args):
        if work.definition == 'pmo-finance/v1' and choice['activity'] == 'ACT04':
            value = dict(value, provider='governed_factory_v1')
        return act(work, choice, value, *args)
    return run


class FinanceLeadInvoiceLine(SignedSow):
    # Module attributes, not imported names, so their own tests are not collected here again.
    adopt = test_invoicing_flow.InvoicingFlowTests.adopt
    ready = test_psl_invoice_rules.PslInvoiceRulesTests.ready
    one_finance_lead = test_psl_invoice_rules.PslInvoiceRulesTests.one_finance_lead
    organisation = test_psl_invoice_rules.PslInvoiceRulesTests.organisation
    approve = test_psl_invoice_rules.PslInvoiceRulesTests.approve

    def setUp(self):
        from apps.workflows import factory

        super().setUp()
        patch = mock.patch.object(factory, 'act', governed_investigation(factory.act))
        patch.start()
        self.addCleanup(patch.stop)

    def production(self):
        """A client-signed project with PSL's invoice rules in force, and the Finance Lead, a PMO member and a Finance member
        placed in their staff roles, so role sync names the Finance Lead Finance in Who does what (test data).

        The fixture's PM also held Finance; as on production, the one Finance is the Finance Lead, so the PM's is taken
        out as an exception in Who does what (Setup's own path; the costing price-check tester who held it too has left,
        `one_finance_lead`). The invoice line's setting names her to issue and deliver, as production resolves it by role
        (apply_execution_settings: executor Finance). Who does what changes after the signed baseline here, so a later
        milestone would need the PM's signature attestation again (apps/pmo/signatures.py); the invoices billed on signing
        need none."""
        today = timezone.localdate()
        f, coverage = self.ready(today + timedelta(days=7 - today.weekday()))
        a, c = f['actor'], f['case']
        self.home, self.setup = self.organisation(c.tenant)
        psl_invoice_rules.apply_rules(c.tenant, c.synthetic)
        self.team = teams.create_team(self.setup, self.home.pk, 'finance-lead', 'Finance')
        users = get_user_model().objects
        lead = users.create_user('finance-lead-1', first_name='Finance', last_name='Lead')
        self.pmo = users.create_user('pmo-member-1')
        self.finance_member = users.create_user('finance-member-1')
        place(self.setup, self.home, lead, 'finance-lead', 'lead', self.team)
        place(self.setup, self.home, self.pmo, 'pmo-lead', 'member',
              teams.create_team(self.setup, self.home.pk, 'pmo-lead', 'Project management'))
        place(self.setup, self.home, self.finance_member, 'finance-lead', 'member', self.team)
        self.finance_exception(f)
        self.executor(f, lead)
        return f, coverage, fresh(lead)

    def finance_exception(self, f):
        from apps.policy import role_sync
        from apps.policy.role_assignments import COMPONENT, draft
        from apps.policy.services import reference_values, resolve, transition

        a, c = f['actor'], f['case']
        values = reference_values(resolve(COMPONENT, c).configuration)
        automatic = set(role_sync.automatic(c))
        rows = [v for v in values if (v['role'], v['user_id']) not in automatic and (v['role'], v['user_id']) != ('Finance', a.pk)]
        proof = evidence(a, c, 'policy_decision', 'The PM is not Finance on this project (test data)')
        config = draft(a, c.pk, role_sync.with_staff_rows(c, rows), proof.pk, timezone.now() - timedelta(seconds=1))
        transition(a, config.pk, 'validated')
        transition(a, config.pk, 'active')

    def executor(self, f, lead):
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import active_component, reference_values, transition

        a, c = f['actor'], f['case']
        value = dict(reference_values(active_component('OPS.factory_execution', c))[0], executor_id=lead.pk)
        setting = draft_operator_policy(a, c.pk, 'OPS.factory_execution', value,
                                        evidence(a, c, 'policy_decision', 'Finance issues and delivers (test data)').pk,
                                        timezone.now() - timedelta(seconds=1))
        transition(a, setting.pk, 'validated')
        transition(a, setting.pk, 'active')

    def start(self, lead, f, coverage, handoff, reference):
        from apps.workflows import factory

        c = f['case']
        return factory.start(lead, c.pk, reference, coverage.pk, handoff.pk if handoff else None, reference, rev(c))

    def drafted(self, work):
        from apps.workflows import factory

        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.finding, 'Awaiting Finance review')
        self.assertTrue(FactoryActivity.objects.filter(work=work, kind='ACT03', status='succeeded').exists())
        self.assertIsNone(of_invoice(work.invoice))                         # a draft has no number
        return work


class FinanceLeadInvoiceLineTests(FinanceLeadInvoiceLine, TransactionTestCase):
    def test_the_finance_lead_runs_the_invoice_line_by_role_from_prepare_to_paid(self):
        f, coverage, lead = self.production()
        a, c = f['actor'], f['case']
        today, year = timezone.localdate(), timezone.localdate().year

        # Her permissions on the project come only from her role: the grants Who does what gave her, nothing by hand.
        self.assertEqual(FINANCE_PROJECT_ACTIONS, INVOICE_LINE)
        mine = set(Grant.objects.filter(case=c, user=lead, active=True).values_list('action', flat=True))
        self.assertEqual(mine, INVOICE_LINE)
        given = Audit.objects.filter(case=c, actor=lead, action='identity.finance_access_completed')
        self.assertEqual(set(given.get().data['actions']), INVOICE_LINE)
        self.assertLessEqual(INVOICE_LINE, project_actions(lead, c))          # the Money tab offers her actions

        # Prepare an invoice, from Signing: past the agent step to a draft; she approves it; it is issued with its number.
        work = self.drafted(self.start(lead, f, coverage, None, 'INV-SIGNING'))
        self.assertEqual((work.actor, work.invoice.actor, work.invoice.amount), (lead, lead, Decimal('6237000.00')))
        issue = self.approve(lead, work)
        first = of_invoice(issue.invoice)
        self.assertEqual(first, f'PSL-INV-{year}-0001')

        # Sent by hand and recorded; then a part payment with proof, the rest, and it is Paid.
        by_hand = invoice_sends.record_sent(lead, c.pk, issue.pk, 'by_hand', 'Client finance office', today)
        self.assertEqual((by_hand.status, by_hand.kind), ('sent', 'recorded'))
        self.assertEqual(invoice_state.of_invoice(issue.invoice)['code'], 'sent')

        # An invoice that is not a signed-SOW stage invoice is refused with that reason, not with "choose the issued invoice".
        with mock.patch.object(payment_records.signed_billing, 'KIND', 'not_a_signed_sow_stage'):
            with self.assertRaisesMessage(ValidationError, 'not for a signed SOW'):
                payment_records.record(lead, c.pk, issue.pk, '1000.00', today, 'Bank transfer', 'GTB-0')
        with self.assertRaisesMessage(ValidationError, 'Choose the issued invoice'):
            payment_records.record(lead, c.pk, 0, '1000.00', today, 'Bank transfer', 'GTB-0')
        with mock.patch('adapters.case_uploads.put'):                      # the private file store (provider)
            part = payment_records.record(lead, c.pk, issue.pk, '2000000.00', today, 'Bank transfer', 'GTB-1',
                                          proof=SimpleUploadedFile('remittance.pdf', b'%PDF-1.4 remittance advice'))
        self.assertEqual((part['paid'], part['owed']), (Decimal('2000000.00'), Decimal('4237000.00')))
        self.assertEqual(invoice_state.of_invoice(issue.invoice)['code'], 'part_paid')
        rest = payment_records.record(lead, c.pk, issue.pk, '4237000.00', today, 'Bank transfer', 'GTB-2')
        self.assertEqual(rest['owed'], Decimal('0'))
        self.assertEqual(invoice_state.of_invoice(issue.invoice)['code'], 'paid')

        # A PMO member cannot record a payment, even holding a stored grant for it; nor can a Finance team member.
        for person in (self.pmo, self.finance_member):
            Grant.objects.bulk_create([Grant(case=c, user=person, action=action) for action in ACTIONS])
            with self.assertRaises(PermissionDenied):
                payment_records.record(fresh(person), c.pk, issue.pk, '1000.00', today, 'Bank transfer', 'GTB-3')
            self.assertFalse([action for action in INVOICE_LINE if can(fresh(person), c, action)])

        # Not her project: Who does what names someone else Finance there. Grants stored there earlier do not count, and
        # nothing is stored for her when its Who does what changes.
        other = Case.objects.create(tenant=c.tenant, title='Finance named otherwise', kind='project', synthetic=True)
        Grant.objects.bulk_create([Grant(case=other, user=lead, action=action) for action in INVOICE_LINE | {'case.read'}])
        Grant.objects.create(case=other, user=a, action='policy.configure')
        Grant.objects.create(case=other, user=a, action='policy.activate')
        Grant.objects.create(case=other, user=a, action='evidence.add')
        name_roles(a, other, [{'role': 'Finance', 'user_id': a.pk}])
        self.assertFalse([action for action in INVOICE_LINE if can(fresh(lead), other, action)])
        self.assertFalse(Audit.objects.filter(case=other, action='identity.finance_access_completed').exists())
        self.assertEqual(project_actions(fresh(lead), other) & INVOICE_LINE, set())

        # A project created later: role sync names her Finance there, and the actions follow on that project.
        later = intake.create_case(self.setup, c.tenant, 'LATER', 'A later project', 'project')
        self.assertEqual(set(Grant.objects.filter(case=later, user=lead, active=True).values_list('action', flat=True)),
                         INVOICE_LINE)
        self.assertTrue(can(fresh(lead), later, 'finance.cash.record'))

        # Losing her Finance role takes them away on every project, and she can no longer record a payment.
        teams.revoke(self.setup, self.home.pk, StaffMembership.objects.get(user=lead, active=True).pk, 'Left Finance (test data)')
        gone = fresh(lead)
        for case in (c, later):
            self.assertFalse([action for action in INVOICE_LINE if can(gone, case, action)], case.title)
        with self.assertRaises(PermissionDenied):
            payment_records.record(gone, c.pk, issue.pk, '1000.00', today, 'Bank transfer', 'GTB-4')


class FinanceLeadMigrationTests(FinanceLeadInvoiceLine, TransactionTestCase):
    def test_the_migration_gives_current_finance_leads_the_actions_and_wakes_only_work_stopped_for_one(self):
        from apps.workflows import factory, factory_progress

        # Production before this change: the Finance Lead is Finance in Who does what but holds none of the actions.
        with mock.patch('apps.identity.finance_projects.store_named'):
            f, coverage, lead = self.production()
        a, c = f['actor'], f['case']
        self.assertFalse(Grant.objects.filter(case=c, user=lead).exists())

        # She starts "Prepare an invoice" (Signing), with background progress, and it stops at once at the agent step.
        work = self.start(lead, f, coverage, None, 'INV-SIGNING')
        factory_progress.set_progress(lead, work.pk, work.revision, True)
        self.background(work)
        self.assertEqual((work.status, factory.permission_gap(work)), ('blocked', 'agent.billing'))
        self.assertEqual(work.finding, 'Stopped: Finance Lead does not hold the permission "agent work on billing" on this '
                                       'project. Ask the project access managers or your lead to give it; the work '
                                       'continues the next time it runs after that.')
        self.assertTrue(FactoryActivity.objects.filter(work=work, kind='ACT03').exists())
        self.assertEqual(FactoryProgress.objects.get(work=work).status, 'held')

        # Not woken: the same stop for an action outside the invoice line, the same stop of someone who is not the
        # Finance Lead (the PM, who holds the action), and a stop for another reason.
        outside = self.stopped(work, 'INV-OTHER', 'finance.publish')
        not_hers = self.stopped(work, 'INV-PM', 'agent.billing', actor=a)
        other_reason = self.stopped(work, 'INV-ELSE', None)

        migrate = import_module(MIGRATION)
        stored, woken = migrate.give(django_apps())
        self.assertEqual(stored[lead.pk][c.pk], sorted(INVOICE_LINE))
        self.assertEqual(set(stored), {lead.pk})
        self.assertEqual(woken, [work.pk])
        self.assertEqual(set(Grant.objects.filter(case=c, user=lead, active=True).values_list('action', flat=True)),
                         INVOICE_LINE)
        work.refresh_from_db()
        self.assertEqual((work.status, work.finding), ('ready', ''))
        self.assertEqual(FactoryProgress.objects.get(work=work).status, 'waiting')
        restored = Audit.objects.get(case=c, action='factory.permission_restored', data__work=work.pk)
        self.assertEqual((restored.actor, restored.data['permission']), (lead, 'agent.billing'))
        for kept in (outside, not_hers, other_reason):
            kept.refresh_from_db()
            self.assertEqual(kept.status, 'blocked')
        # A second run stores and wakes nothing.
        self.assertEqual(migrate.give(django_apps()), ({}, []))

        # The background worker carries the woken work on to the draft and its Finance review; she approves it.
        self.background(work)
        self.assertEqual(work.finding, 'Awaiting Finance review')
        issue = self.approve(lead, work)
        year = timezone.localdate().year
        self.assertEqual(of_invoice(issue.invoice), f'PSL-INV-{year}-0001')

        # Rule 3, a correction she asks for and approves herself: 0001 is voided and its replacement 0002 names it.
        from apps.finance import financial_reviews, invoices
        correction = invoice_replacements.request_void(lead, c.pk, issue.pk, 'The wrong client office', rev(c))
        financial_reviews.review(lead, c.pk, 'invoice', correction.pk, 'Finance', 'approve',
                                 evidence(lead, c, 'financial_correction_review', 'Own void').pk, 'Own void approved', rev(c))
        invoice_replacements.void(lead, c.pk, correction.pk, rev(c))
        self.assertEqual(invoice_state.of_invoice(issue.invoice)['code'], 'voided')
        redo = invoice_replacements.prepare_replacement(lead, c.pk, issue.pk, 'INV-SIGNING-R1', rev(c))
        invoices.review(lead, c.pk, redo.pk, 'Finance', 'approve', evidence(lead, c, 'invoice_review', 'Checked').pk,
                        'Checked my own replacement', rev(c))
        second = InvoiceNumber.objects.get(issue=invoice_replacements.issue(lead, c.pk, redo.pk))
        self.assertEqual((second.number, second.replaces.number), (f'PSL-INV-{year}-0002', f'PSL-INV-{year}-0001'))

    def background(self, work):
        """The background worker (factory_progress) runs the work until it waits or stops."""
        from apps.workflows import factory_progress

        for _ in range(50):
            if not factory_progress.run_once(work_id=work.pk) or FactoryProgress.objects.get(work=work).status != 'queued':
                break
        work.refresh_from_db()

    def stopped(self, work, key, permission, actor=None):
        """Another blocked work (test data): a permission stop like the production one, or a stop for another reason."""
        copy = FactoryWork.objects.get(pk=work.pk)
        copy.pk = None
        copy.key = copy.business_key = key
        copy.actor = actor or work.actor
        copy.finding = work.finding if permission else 'Stopped: the record check refused this step.'
        copy.save()
        if permission:
            Audit.objects.create(case=work.case, actor=copy.actor, action='factory.permission_missing',
                                 data={'work': copy.pk, 'permission': permission, 'revision': copy.revision})
        return copy


def django_apps():
    from django.apps import apps

    return apps

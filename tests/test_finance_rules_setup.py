"""Setup › Finance rules: the rules Chidi's records of the QuickBooks month read need (18 Dec 2026).

Real services, PostgreSQL, the real policy lifecycle and the real hub. QuickBooks is never called: the month's read is stored as the report
preparation stores it (tests/test_finance_month_books.py).
"""
import json
import re

from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from adapters.ledger import SuppliedQuickBooksReadAdapter
from apps.core.models import Audit, Case, Evidence
from apps.finance import books_rules, intuit_connection as oauth, ledger as ledger_line, ledger_check_facts, month_books, month_hub, report_ledger
from apps.finance.report_models import ReportLedgerReading
from apps.policy.ledger_drafts import draft_ledger_policy
from apps.policy.models import Configuration, RegisteredReference
from apps.policy.services import reference_values, resolve, transition
from apps.workflows import factory, factory_ledger
from apps.workflows.models import FactoryWork

from . import test_intuit_connection as grants
from . import test_finance_month_books as month_tests
from .test_finance_month_books import LATER, PERIOD, account, books, item


def chart():
    """A month's read with accounts whose type or name gives a clear basis, and some that do not."""
    data = books()
    data['accounts'] += [account('6', 'saas', 'Income', '-50.00'), account('7', 'salaries', 'Expense', '80.00'),
                         account('8', 'cogs-staff', 'Cost of Goods Sold', '10.00'), account('9', 'odd', 'Suspense', '0.00')]
    named = {'6': 'SaaS subscriptions', '7': 'Salaries and wages', '8': 'Contract staff on delivery', '9': 'Clearing'}
    for row in data['accounts']:
        row['name'] = named.get(row['id'], row['name'])
    return data


def later_books():
    """The next month's read of the same company."""
    data = books()
    data.update(period=LATER, start='2026-11-01', through='2026-11-30')
    return data


def wide_chart(count=141):
    """A read with PSL's whole chart of accounts: every account an expense, so Chidi places each one."""
    data = books(sales=False)
    data['accounts'] = [account(f'a{n}', f'acct-{n}', 'Expense', '1.00') for n in range(count)]
    return data


def shown_text(value):
    """Every piece of text the hub draws (titles, sentences, labels, people), not its keys, urls or dates."""
    if isinstance(value, dict):
        return [t for key, v in value.items() if key not in ('key', 'url', 'kind', 'ref', 'tone', 'state', 'status', 'accept', 'at', 'setting')
                for t in shown_text(v)]
    if isinstance(value, list):
        return [t for v in value for t in shown_text(v)]
    return [value] if isinstance(value, str) else []


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class FinanceRulesSetupTests(TestCase):
    """The Finance rules page and its effect on the hub, on the same organisation, connection and read as the books' own tests."""

    base = month_tests.MonthBooksTests
    setUp, read, url, hub, post = base.setUp, base.read, base.url, base.hub, base.post

    @property
    def api(self):
        return f'/api/v1/setup/{self.case.pk}/finance-rules'

    def page(self, user=None):
        self.client.force_login(user or self.lead)
        response = self.client.get(self.api)
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()

    def save(self, who=None, **body):
        self.client.force_login(who or self.lead)
        return self.client.post(self.api, body, content_type='application/json')

    def set_ledger(self, who=None, **extra):
        body = dict(rule='ledger', version=None, treatment=None,
                    treatment_text='Finance checks each QuickBooks posting against the signed invoice before it is reported.', max_age_seconds=86400)
        return self.save(who, **{**body, **extra})

    def draft(self, period=PERIOD):
        self.client.force_login(self.lead)
        response = self.client.get(f'{self.api}/maps-draft?period={period}')
        self.assertEqual(response.status_code, 200, response.content[:400])
        return {row['account']: row for row in response.json()['rows']}

    def map_rows(self, rows, unit='SaaS'):
        """The rows as Finance saves them: Chidi's line, and the business unit Finance picks where Chidi left it unset."""
        out = []
        for row in rows.values():
            chosen = row['line'] is not None
            out.append({'account': row['account'], 'line': row['line'], 'treatment': row['treatment'] or ('direct' if chosen else None),
                        'unit': row['unit'] or (unit if chosen else None)})
        return out

    def read_later(self):
        data = later_books()
        return ReportLedgerReading.objects.create(case=self.case, actor=self.lead, period=LATER, lane='company', grant=self.tag, payload=data,
                                                  fingerprint=report_ledger.fingerprint(self.case, LATER, 'company', self.tag, data))

    def ledger_refs(self, refs):
        """A ledger rules version made outside Setup, naming these references."""
        f = self.f
        value = {'entity': 'quickbooks-123', 'realm': '123', 'provider': 'quickbooks', 'mode': 'supplied_read_only', 'max_age_seconds': 3600,
                 'evidence_kind': 'quickbooks_verification', 'treatment_evidence_ids': [f['e']['policy_decision'].pk], 'incumbent_user_references': refs}
        p = draft_ledger_policy(f['actor'], self.case.pk, books_rules.LEDGER, value, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], p.pk, 'validated')
        transition(f['actor'], p.pk, 'active')

    def set_maps(self, period=PERIOD):
        self.read(chart())
        version = self.page()['maps']['version']
        rows = self.draft(period)
        rows.pop('travel')   # Finance leaves one account unmapped
        saved = self.save(rule='maps', version=version, period=period, rows=self.map_rows(rows))
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        return saved.json()

    # --- ledger sources ----------------------------------------------------------------------------------------------------------------

    def test_setting_the_ledger_rules_makes_the_ledger_preparable(self):
        self.read()
        held = item(self.hub(), 'ledger')
        self.assertEqual(held['needs']['items'][0]['title'], 'The ledger check rules')
        self.assertEqual(held['needs']['items'][0]['url'], '/setup/rules/finance#ledger-sources')
        self.assertEqual((held['action']['kind'], held['action']['url']), ('where', '/setup/rules/finance#ledger-sources'))
        self.assertIsNone(held['needs']['upload'])   # no structured file for Finance
        page = self.page()
        ledger = page['ledger']
        # the company is filled in from the live connection and never shown; the treatment is never prefilled
        self.assertEqual(page['connection'], {'provider': 'QuickBooks'})
        self.assertEqual((ledger['status'], ledger['posted_by'], ledger['treatment'], ledger['max_age_seconds']), ('not_set', None, None, None))
        self.assertTrue(page['can_set'])
        saved = self.set_ledger()   # no QuickBooks user: only Finance posts, so all postings are checked
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        rule = resolve(books_rules.LEDGER, self.case)
        self.assertEqual(rule.status, 'ACTIVE')
        value = reference_values(rule.configuration)[0]
        self.assertEqual((value['provider'], value['realm'], value['entity'], value['incumbent_user_references']),
                         ('quickbooks', '123', 'quickbooks-123', [month_books.ALL_POSTINGS]))
        treatment = Evidence.objects.get(pk=value['treatment_evidence_ids'][0])
        self.assertEqual((treatment.kind, treatment.created_by_id), (books_rules.TREATMENT, self.lead.pk))
        decision = Evidence.objects.get(pk=int(rule.configuration.envelope['human_decision_ref'].split(':')[1]))
        self.assertIn(self.lead.get_full_name() or self.lead.username, decision.body)
        ledger = saved.json()['ledger']
        self.assertEqual((ledger['status'], ledger['version'], ledger['set_by'], ledger['posted_by']),
                         ('set', rule.configuration.revision, self.lead.get_full_name() or self.lead.username, 'All postings in PSL’s QuickBooks'))
        self.assertEqual(ledger['treatment']['id'], treatment.pk)
        # the hub's ledger item turns from held to preparable; starting it makes the ledger reading, which the ledger line accepts
        ready = item(self.hub(), 'ledger')
        self.assertEqual((ready['action']['kind'], ready['needs']), ('start', None))
        started = self.post('ledger/start')
        self.assertEqual(started.status_code, 200, started.content[:400])
        source, = Evidence.objects.filter(case=self.case, kind='ledger_source', source__startswith=month_books.ORIGIN)
        body = SuppliedQuickBooksReadAdapter().source(source, ledger_line.SOURCE)
        self.assertEqual((body['incumbent_user_reference'], body['treatment_evidence_id']), (month_books.ALL_POSTINGS, treatment.pk))
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        factory.run_until_wait(work.pk)
        lineage = factory_ledger.lineage(work)
        self.assertIsNotNone(lineage, FactoryWork.objects.get(pk=work.pk).finding)
        ledger_line.context(lineage)   # the configured user and treatment scope the ledger line checks
        self.assertEqual(ledger_check_facts._words('incumbent_user_reference', body['incumbent_user_reference']), 'All postings in PSL’s QuickBooks')
        # an edit made on an older copy is refused, and a second save of the same choice picks the existing record
        self.assertEqual(self.set_ledger().status_code, 409)
        again = self.set_ledger(version=ledger['version'], treatment=treatment.pk, treatment_text=None, max_age_seconds=3600)
        self.assertEqual(again.status_code, 201, again.content[:400])
        self.assertEqual(again.json()['ledger']['version'], ledger['version'] + 1)

    def test_the_ledger_rules_refuse_a_guess_shaped_value(self):
        for extra in (dict(treatment_text=None), dict(treatment=999999, treatment_text=None)):
            refused = self.set_ledger(**extra)
            self.assertEqual(refused.status_code, 422, extra)
            self.assertIn('Finance treatment', refused.json()['message'])
        self.assertEqual(self.set_ledger(max_age_seconds=5).status_code, 422)
        self.assertEqual(self.set_ledger(user='psl-finance-qbo').status_code, 422)   # there is no user to name
        self.assertEqual(resolve(books_rules.LEDGER, self.case).status, 'MISSING')

    def test_a_rules_version_with_several_references_uses_the_all_postings_one(self):
        cfg = {'realm': '123'}
        self.ledger_refs(['psl-finance-qbo', month_books.ALL_POSTINGS])
        self.assertEqual(month_books.posted_by(month_books.ledger_settings(self.case, cfg)), month_books.ALL_POSTINGS)
        self.ledger_refs(['psl-finance-qbo'])   # one user named earlier: as before
        self.assertEqual(month_books.posted_by(month_books.ledger_settings(self.case, cfg)), 'psl-finance-qbo')
        self.ledger_refs(['psl-a', 'psl-b'])   # several and none of them all postings: PSL says which
        with self.assertRaises(month_books.Held) as held:
            month_books.ledger_settings(self.case, cfg)
        self.assertEqual(held.exception.items[0][0], 'Whose postings are checked')
        self.assertEqual(self.page()['ledger']['status'], 'confirm')

    def test_the_treatment_is_chosen_once_and_used_for_every_later_month(self):
        self.read()
        first = self.set_ledger()
        self.assertEqual(first.status_code, 201, first.content[:400])
        treatment = first.json()['ledger']['treatment']['id']
        # saving the rules again without naming one keeps the treatment in force
        again = self.set_ledger(version=first.json()['ledger']['version'], treatment_text=None, max_age_seconds=3600)
        self.assertEqual(again.status_code, 201, again.content[:400])
        self.assertEqual(again.json()['ledger']['treatment']['id'], treatment)
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=books_rules.TREATMENT).count(), 1)
        # the maps used for the next month: November's ledger reading uses the same treatment with nothing entered again
        saved = self.set_maps()
        carried = self.save(rule='carry', version=saved['maps']['version'], period=LATER)
        self.assertEqual(carried.status_code, 201, carried.content[:400])
        self.assertEqual(carried.json()['ledger']['treatment']['id'], treatment)
        self.read_later()
        body = json.loads(month_books.prepare(self.lead, self.case, LATER, 'ledger')['ledger_source'].body)
        self.assertEqual((body['accounting_period'], body['treatment_evidence_id'], body['incumbent_user_reference']),
                         (LATER, treatment, month_books.ALL_POSTINGS))

    # --- management accounts --------------------------------------------------------------------------------------------------------

    def test_chidi_drafts_the_maps_from_the_read_and_finance_saves_and_carries_them(self):
        self.read(chart())
        before = (Evidence.objects.count(), Configuration.objects.count())
        rows = self.draft()
        self.assertEqual((Evidence.objects.count(), Configuration.objects.count()), before)   # drafting saves nothing
        # a clear QuickBooks type (or type and name) places the account, with the reason on the row
        self.assertEqual((rows['travel']['line'], rows['bank']['line'], rows['salaries']['line']), ('opex', 'asset', 'staff_cost'))
        self.assertIn('QuickBooks type “Expense” and the name says “Salaries”', rows['salaries']['why'])
        # a unit only where the name names one: Finance chooses the rest
        self.assertEqual((rows['saas']['treatment'], rows['saas']['unit']), ('direct', 'SaaS'))
        self.assertEqual((rows['travel']['treatment'], rows['travel']['unit']), (None, None))
        self.assertIn('Finance to choose', rows['travel']['why'])
        # unclear: the two bases disagree, or QuickBooks gives a type that says nothing about the line
        for key in ('cogs-staff', 'odd'):
            self.assertEqual((rows[key]['line'], rows[key]['treatment']), (None, None), key)
        self.assertIn('Finance’s choice', rows['cogs-staff']['why'])
        self.assertIn('Finance to choose', rows['odd']['why'])
        # Finance saves: a new version of the maps, the month's convention and the source schema through the policy lifecycle
        saved = self.set_maps()
        maps = resolve(books_rules.MAPS, self.case).configuration
        values = {m['account']: m for m in reference_values(maps)}
        self.assertNotIn('travel', values)
        self.assertNotIn('odd', values)
        self.assertEqual((values['salaries']['report_line'], values['salaries']['metric'], values['salaries']['bu']), ('staff_cost', 'staff_cost', 'saas'))
        self.assertEqual({m['entity'] for m in values.values()}, {'quickbooks-123'})
        convention = reference_values(resolve(books_rules.CONVENTION, self.case).configuration)[0]
        self.assertEqual((convention['period'], convention['currency'], convention['unit'], convention['sign_convention']),
                         (PERIOD, 'NGN', 'major_currency', 'debit_positive'))
        self.assertEqual(reference_values(resolve(books_rules.SCHEMA, self.case).configuration)[0], books_rules.COLUMNS)
        self.assertEqual((saved['maps']['status'], saved['maps']['period'], saved['maps']['version']), ('set', PERIOD, maps.revision))
        self.assertEqual(month_books.mapping_settings(self.case, PERIOD)[0], 'quickbooks-123')
        # the convention names one month: Use these maps for the next month makes a version for that month from the confirmed maps
        self.assertIn(LATER, saved['maps']['carry_to'])
        carried = self.save(rule='carry', version=maps.revision, period=LATER)
        self.assertEqual(carried.status_code, 201, carried.content[:400])
        later = {m['account']: m for m in reference_values(resolve(books_rules.MAPS, self.case).configuration)}
        self.assertEqual(set(later), set(values))
        self.assertEqual((later['salaries']['from_period'], later['salaries']['to_period']), (PERIOD, LATER))
        self.assertEqual(reference_values(resolve(books_rules.CONVENTION, self.case).configuration)[0]['period'], LATER)
        self.assertEqual(month_books.mapping_settings(self.case, LATER)[0], 'quickbooks-123')
        with self.assertRaises(month_books.Held) as held:
            month_books.mapping_settings(self.case, PERIOD)
        self.assertEqual(held.exception.where, '/setup/rules/finance#management-accounts')
        self.assertIn('Use them for October 2026', held.exception.items[0][1])

    def test_all_141_accounts_map_in_one_version(self):
        self.read(wide_chart())
        rows = self.draft()
        self.assertEqual(len(rows), 141)
        self.assertEqual({row['line'] for row in rows.values()}, {'opex'})   # Chidi places every account the type makes clear
        saved = self.save(rule='maps', version=self.page()['maps']['version'], period=PERIOD,
                          rows=[dict(row, treatment='company', unit=None) for row in self.map_rows(rows)])
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        self.assertEqual(len(reference_values(resolve(books_rules.MAPS, self.case).configuration)), 141)
        self.assertEqual((len(saved.json()['maps']['rows']), saved.json()['maps']['max']), (141, 500))
        self.assertEqual(len(month_books.mapping_settings(self.case, PERIOD)[1]), 141)
        rows = [{'account': f'acct-{n}', 'line': 'opex', 'treatment': 'company', 'unit': None} for n in range(501)]
        refused = self.save(rule='maps', version=saved.json()['maps']['version'], period=PERIOD, rows=rows)
        self.assertEqual(refused.status_code, 422)
        self.assertIn('at most 500 accounts', refused.json()['message'])

    # --- income schedules ------------------------------------------------------------------------------------------------------------

    def test_the_income_rules_and_the_maps_let_chidi_make_the_income_detail(self):
        # without a confirmed convention the month's one is the reviewed v1 shape: no report tolerance is invented (PSL to confirm)
        convention = resolve(books_rules.CONVENTION, self.case).configuration
        transition(self.f['actor'], convention.pk, 'revoked')
        self.set_maps()
        made = resolve(books_rules.CONVENTION, self.case).configuration
        self.assertEqual(RegisteredReference.objects.get(case=self.case, ref=made.envelope['value']['artifact_ref']).schema_ref,
                         'schema:psl/source-conventions/v1')
        held = item(self.hub(), 'schedules')
        self.assertEqual(held['needs']['items'][0]['url'], '/setup/rules/finance#income-schedules')
        page = self.page()
        self.assertEqual([line['key'] for line in page['income']['lines']], ['asset', 'direct_cost', 'revenue', 'staff_cost'])
        saved = self.save(rule='income', version=page['income']['version'], report_line='revenue')
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        income = saved.json()['income']
        self.assertEqual((income['status'], income['period'], income['report_line'], income['line_label']), ('set', PERIOD, 'revenue', 'Revenue'))
        rule = reference_values(resolve(books_rules.INCOME, self.case).configuration)[0]
        self.assertEqual((rule['entity'], rule['currency'], rule['source_unit'], rule['target_unit'], rule['factor']),
                         ('quickbooks-123', 'NGN', 'major_currency', 'major_currency', '1'))
        self.assertEqual(item(self.hub(), 'schedules')['action']['kind'], 'prepare')
        made = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        detail = json.loads(made['income_detail'].body)
        self.assertEqual((detail['entity'], detail['report_line']), ('quickbooks-123', 'revenue'))
        self.assertEqual([r['amount'] for r in detail['rows']], ['-600.00', '-400.00'])
        # carrying the maps to the next month carries the income rules with them
        self.save(rule='carry', version=self.page()['maps']['version'], period=LATER)
        self.assertEqual(reference_values(resolve(books_rules.INCOME, self.case).configuration)[0]['period'], LATER)

    # --- who may set them --------------------------------------------------------------------------------------------------------------

    def test_only_the_finance_lead_or_an_administrator_sets_them(self):
        from apps.identity import staff, teams
        from .helpers import rev
        team = teams.create_team(self.f['actor'], self.case.pk, 'pmo-lead', 'Rules check pmo')
        _, token = staff.invite_person(self.f['actor'], self.case.pk, 'rules-pmo-lead', 'rules-pmo-lead', 'rules-pmo-lead@example.invalid',
                                      rev(self.case), role='pmo-lead', mode='lead', team_id=team.pk)
        pmo_lead = staff.accept(token, 'synthetic-department-password')
        _, token = staff.invite_person(pmo_lead, self.case.pk, 'rules-pmo', 'rules-pmo', 'rules-pmo@example.invalid', rev(self.case),
                                      role='pmo-lead', mode='member', team_id=team.pk)
        pmo = staff.accept(token, 'synthetic-department-password')
        self.read(chart())
        before = (Evidence.objects.count(), Configuration.objects.count())
        # a PMO Lead reads the organisation's rules (policy.read) and sees them read only
        reader = self.page(pmo_lead)
        self.assertEqual((reader['can_set'], reader['ledger']['treatments'], reader['maps']['carry_to'], reader['maps']['can_draft']),
                         (False, [], [], False))
        self.assertIn('Only the Finance Lead or an administrator', reader['set_note'])
        for who in (self.member, pmo, pmo_lead):
            self.assertIn(self.set_ledger(who).status_code, (403, 404))
            self.assertIn(self.save(who, rule='income', version=None, report_line='revenue').status_code, (403, 404))
            self.assertIn(self.save(who, rule='carry', version=None, period=LATER).status_code, (403, 404))
            self.client.force_login(who)
            self.assertIn(self.client.get(f'{self.api}/maps-draft?period={PERIOD}').status_code, (403, 404))
        self.assertEqual(self.set_ledger(pmo_lead).status_code, 403)
        self.assertEqual((Evidence.objects.count(), Configuration.objects.count()), before)
        # an administrator sets them as themselves (the policy actions their role holds); the record names them
        admin = self.set_ledger(self.f['actor'])
        self.assertEqual(admin.status_code, 201, admin.content[:400])
        config = resolve(books_rules.LEDGER, self.case).configuration
        self.assertEqual(config.created_by_id, self.f['actor'].pk)
        self.assertTrue(Audit.objects.filter(action=books_rules.SET, actor=self.f['actor'], data__configuration=config.pk).exists())

    def test_the_rules_are_set_on_the_organisation_workspace_only(self):
        project = Case.objects.create(kind='project', title='Another project', tenant=self.case.tenant, synthetic=True)
        from apps.identity.models import Grant
        Grant.objects.create(case=project, user=self.f['actor'], action='policy.read')
        Grant.objects.create(case=project, user=self.f['actor'], action='case.read')
        self.client.force_login(self.f['actor'])
        refused = self.client.get(f'/api/v1/setup/{project.pk}/finance-rules')
        self.assertEqual(refused.status_code, 422, refused.content[:300])
        self.assertIn('organisation’s own workspace', refused.json()['message'])
        homes = self.client.get('/api/v1/setup/scopes').json()['organisation_homes']
        self.assertEqual(homes, [{'organisation': self.case.tenant, 'case_id': str(self.case.pk)}])

    # --- the hub's words ----------------------------------------------------------------------------------------------------------------

    def test_the_hub_offers_no_structured_file_to_finance_and_reads_plainly(self):
        self.read()
        hub = self.hub()
        for key in ('ledger', 'schedules'):
            shown = item(hub, key)
            self.assertIsNone((shown['needs'] or {}).get('upload'), key)
            self.assertNotEqual(shown['action']['kind'], 'upload', key)
        self.client.force_login(self.lead)
        sent = self.client.post(f'{self.url()}/hub/ledger/source', {'file': SimpleUploadedFile('reading.json', b'{}')})
        self.assertEqual(sent.status_code, 403, sent.content[:300])
        words = ' '.join(shown_text(hub))
        self.assertNotRegex(words, r'(?i)\bthe the\b')
        self.assertNotRegex(words, r'\b(BU|PPE)\b')
        self.assertNotRegex(words, r'the (ledger verifier|ledger reviewer|Finance preparer|BU reviewer|PPE reviewer|schedules reviewer|factory)\b')
        ppe = item(hub, 'ppe')
        self.assertIsNotNone(ppe)
        # "What happens next" names people: here the one other Finance person reviews
        stations = item(hub, 'ledger')['needs']['stations']
        other = self.member.get_full_name() or self.member.username
        self.assertIn(f'{other} (not you)', [s['role'] for s in stations])
        # an administrator keeps the structured file
        self.assertTrue(month_hub.structured(self.f['actor'], self.case, 'ledger'))
        self.assertFalse(month_hub.structured(self.lead, self.case, 'ledger'))
        self.assertTrue(month_hub.structured(self.lead, self.case, 'ppe'))
        self.assertFalse(re.search(r'\bthe the\b', ' '.join(shown_text(self.hub(self.member)))))

    def test_the_hub_and_setup_never_show_the_company_or_a_raw_user_reference(self):
        oauth.IntuitConnection.objects.filter(home=self.case).update(company_name='PSL Group Ltd')
        self.read()
        hidden = ('PSL Group Ltd', 'quickbooks-123', month_books.ALL_POSTINGS, 'QuickBooks company', 'QuickBooks user')
        def check(*values):
            for value in values:
                words = shown_text(value)
                for text in hidden:
                    self.assertFalse([w for w in words if text in w], text)
                self.assertNotIn('123', words)
        check(self.hub(), self.page())   # nothing set yet: held with the words to set
        self.assertEqual(self.set_ledger().status_code, 201)
        self.set_maps()
        check(self.hub(), self.page())
        self.assertNotIn('realm', self.page()['connection'] or {})
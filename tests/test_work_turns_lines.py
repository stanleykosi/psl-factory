"""Whose turn it is, with each line's own page answering (no page stood in): the lines whose page offers its actions from its own
read or permission, on the real services."""
import os
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.core import alerts, work_turns
from apps.core.alert_models import WorkTurn, WorkTurnCheck
from apps.documents.controlled import review_version
from apps.identity.models import Grant
from apps.policy.services import active_component, reference_values
from apps.workflows import factory, factory_reporting as reporting
from apps.workflows.models import FactoryWork

from . import factory_rfp_helpers, test_delivery, test_factory_change, test_factory_closure, test_factory_delivery
from . import test_escalation_line, test_factory_leadership, test_factory_planning, test_factory_reporting
from . import test_issue_line_end_to_end, test_psl_sow
from .document_helpers import artifact
from .helpers import activate, rev
from .test_work_turns import name_people


def only_the_tests_of(cls, source):
    """Reuse a line's own test setup without running its tests a second time."""
    for name in dir(source):
        if name.startswith('test_') and name not in cls.__dict__:
            setattr(cls, name, None)
    return cls


class Turns:
    def told(self, work):
        """(station, sentence) of each open turn on this work, after bringing it up to date in the state it is in."""
        work_turns.update_turns(work.pk)
        work.refresh_from_db()
        return {(t.station, t.sentence) for t in WorkTurn.objects.filter(work=work, cleared_at=None)}


class Change(Turns, test_factory_change.FactoryChangeTests):
    def test_the_change_page_says_who_is_told_at_each_step_while_the_work_waits(self):
        from apps.core.services import add_evidence
        from apps.documents.models import PublicationReceipt
        from apps.pmo.models import ChangeAuthorization

        from . import test_commercial_changes as native_tests
        from .change_signature_helpers import declaration_for

        roles = {row['role'] for row in reference_values(active_component('D05.role_principal_assignments', self.case))}
        self.assertTrue({'PM', 'PMO Lead'} <= roles, roles)
        self.start()
        self.client.force_login(self.actor)
        url = f'/api/v1/work/{self.work.pk}/change'

        def send(action, **fields):
            page = self.client.get(url).json()
            body = {key: page[key] for key in ('expected_revision', 'case_revision', 'change_version_id')}
            response = self.client.post(url, dict(body, action=action, **fields), content_type='application/json')
            self.assertEqual(response.status_code, 201, response.content)
            return response.json()['record_id']

        def at(station, sentence, status='waiting'):
            self.assertEqual(self.told(self.work), {(station, sentence)})
            self.assertEqual(self.work.status, status)

        self.advance()
        at('impact', 'Record each team’s impact of a change.')
        for team in ('Engineering', 'QA', 'Infra', 'Security'):
            send('assess', contributor=team, cost_impact=False, timeline_impact=False, client_facing=False,
                 evidence=self.source.pk, note='Recorded synthetic owner impact.', proof_upload=None,
                 effort_person_days=None, **native_tests.impact_fixture(team))
        at('decide', 'A change is waiting for your decision.')
        for role in ('Product', 'Engineering'):
            send('decide', role=role, verdict='approve', evidence=self.source.pk, note='Reviewed the exact impact.')
        at('authorize', 'A decided change is waiting for your authorisation.')
        auth_id = send('authorize', commercial=None)
        at('select', 'Choose the recorded authorisation of a change so the work goes on.')
        page = self.client.get(url).json()
        changed = self.client.post(f'/api/v1/work/{self.work.pk}/corrections', {
            'expected_revision': page['expected_revision'], 'case_revision': page['case_revision'],
            'line': test_factory_change.change.DEFINITION, 'reason': 'Select the recorded authorisation.',
            'source': {'version_id': self.cv.pk, 'inputs': {**self.inputs, 'authorization_id': auth_id}}},
            content_type='application/json')
        self.assertEqual(changed.status_code, 200, changed.content)
        self.advance()
        at('notice', 'A change notice is ready for your review.')
        notice, = self.client.get(url).json()['documents']
        send('document_review', version_id=notice['id'], verdict='approve', note='Exact notice reviewed.')
        self.advance()
        at('execution', 'Record a change being carried out.')
        for kind, source_kind in [('plan_updated', 'plan'), ('implemented', 'change_implementation'),
                                  ('testing_validated', 'change_validation'), ('documentation_updated', 'document')]:
            proof = add_evidence(self.actor, self.case.pk, source_kind, 'Synthetic ' + kind, 'synthetic:turns')
            send('execution', kind=kind, evidence=proof.pk, note='Recorded exact execution proof.',
                 scope_items=['CR-001/item-1'] if kind == 'implemented' else None, dossier_id=None, candidate_id=None)
        self.advance()
        at('go_live', 'A change’s go-live note is ready for your review.')
        go_live = next(item for item in self.client.get(url).json()['documents'] if item['purpose'] == 'go_live')
        send('document_review', version_id=go_live['id'], verdict='approve', note='Exact go-live note reviewed.')
        self.advance()
        at('close', 'Record the signatures that close a change.')
        pm = add_evidence(self.actor, self.case.pk, 'signature', 'Synthetic PM proof', 'synthetic:PM')
        client = add_evidence(self.actor, self.case.pk, 'signature', 'Synthetic client proof', 'synthetic:client')
        receipt = PublicationReceipt.objects.get(publication__version_id=go_live['id'])
        declaration = declaration_for(self.actor, ChangeAuthorization.objects.get(pk=auth_id), receipt, pm, client)
        signatures = {key: {field: item for field, item in value.items() if field not in ('evidence', 'purpose')}
                      for key, value in declaration['signatures'].items()}
        send('close', receipt_id=receipt.pk, pm_signature_id=pm.pk, client_signature_id=client.pk,
             pm_signature=signatures['PM'], client_signature=signatures['Client'], mode='signed', operation_key=None,
             note='PM attests the supplied signatures on this delivered version')
        self.advance()
        self.assertEqual(self.told(self.work), set())


class Costing(Turns, test_psl_sow.PslLineTests):
    def test_the_costing_page_says_who_is_told_while_the_work_waits(self):
        f = self.make()
        work = f['work']

        def at(station, sentence):
            self.run_line(f)
            self.assertEqual(work.status, 'waiting', work.finding)
            self.assertIn((station, sentence), self.told(work))

        at('scope', 'Confirm the scope of a costing.')
        self.scope(f)
        at('estimates', 'Confirm the estimates of a costing.')
        row = self.estimates(f)
        draft, _ = self.tola(f, 'milestones', test_psl_sow.MILESTONES_REPLY)
        self.estimates(f, draft['milestones'], predecessor=row.pk)
        at('split', 'Propose the billing split of a costing.')
        revision = self.proposal(f)
        test_psl_sow.stations.record_split(f['actor'], f['case'].pk, revision.pk, {'billing_stages': test_psl_sow.STAGES},
                                           self.key(), rev(f['case']))
        self.approve_all(f)
        at('sow', 'Prepare a SOW.')

    def test_what_the_pm_saves_does_not_come_back_to_them_as_new(self):
        f = self.make()
        work = f['work']

        def still_the_same(station):
            self.run_line(f)
            self.assertIn(station, {at for at, _ in self.told(work)})
            [row] = [row for row in alerts.items(f['actor']) if row['target_kind'] == 'work_turn']
            self.assertFalse(row['unread'], station)

        self.run_line(f)
        self.told(work)
        alerts.mark_opened(f['actor'], work.pk)
        self.scope(f)
        still_the_same('estimates')   # the PM's own step before
        row = self.estimates(f)
        still_the_same('estimates')   # saved, no milestones yet
        draft, _ = self.tola(f, 'milestones', test_psl_sow.MILESTONES_REPLY)
        more = dict(test_psl_sow.DAYS)
        more[next(iter(more))] += 1
        row = self.estimates(f, draft['milestones'], predecessor=row.pk, days=more)
        still_the_same('split')
        self.estimates(f, draft['milestones'], predecessor=row.pk)
        still_the_same('split')   # the days changed while the split is theirs

    def test_the_pm_is_told_to_send_the_bid(self):
        f = self.make(rfp=True)
        self.through_approvals(f)
        self.run_line(f)
        self.assertIn(('bid', 'Send the bid to the client, then record their decision: won or lost.'), self.told(f['work']))

    def test_nothing_while_the_client_has_the_bid(self):
        f = self.make(rfp=True)
        self.rfp_through_bid(f)
        self.run_line(f)
        self.assertEqual(self.told(f['work']), set())


class IssueClose(Turns, test_issue_line_end_to_end.OwnerReportsAfterAcknowledging):
    def test_the_pm_is_told_to_close_a_resolved_issue(self):
        from apps.core.services import add_evidence
        from apps.pmo import issues as native
        from apps.pmo.models import Issue, IssueFollowUp
        from apps.workflows import factory_issues as domain

        decided = add_evidence(self.actor, self.case.pk, 'policy_decision', 'Synthetic role assignments', 'synthetic:roles')
        name_people(self.case, decided, ('PM', self.actor))
        self.client.force_login(self.actor)
        response = self.client.post(f'{test_issue_line_end_to_end.BASE}/projects/{self.case.pk}/issues',
                                    self.body(owner_id=self.owner.pk, severity='High'), content_type='application/json')
        issue = Issue.objects.get(pk=response.json()['issue_id'])
        work = self.run_worker(FactoryWork.objects.get(pk=IssueFollowUp.objects.get(issue=issue).work_id))
        self.told(work)
        alerts.mark_opened(self.owner, work.pk)
        task = domain.tasks(work).get(status='open')
        domain.respond(self.owner, work.pk, work.revision, rev(self.case), task.pk, task.revision, 'acknowledge',
                       self.evidence['requirements'].pk, 'Seen it', 'Look into the cause')
        self.told(work)   # the owner's own answer is not news to them, before or after the worker has run
        self.assertFalse(any(row['unread'] for row in alerts.items(self.owner) if row['target_kind'] == 'work_turn'))
        work = self.run_worker(FactoryWork.objects.get(pk=work.pk))
        self.told(work)
        self.assertFalse(any(row['unread'] for row in alerts.items(self.owner) if row['target_kind'] == 'work_turn'))
        fix = add_evidence(self.owner, self.case.pk, 'resolution', 'The fix', 'synthetic:Engineering')
        domain.respond(self.owner, work.pk, work.revision, rev(self.case), None, None, 'resolve', fix.pk, 'Fixed',
                       'PM to confirm', fix_id=fix.pk)
        work = self.run_worker(FactoryWork.objects.get(pk=work.pk))
        self.assertEqual(self.told(work), {('close', 'Check a resolved issue, then log its closure.')})
        self.assertEqual(WorkTurn.objects.get(work=work, cleared_at=None).actor_id, self.actor.pk)
        resolved = Issue.objects.get(pk=issue.pk).current
        native.close_issue_log(self.actor, self.case.pk, issue.pk, resolved.pk, 'PM', fix.pk, 'Checked the fix', rev(self.case))
        self.assertEqual(self.told(work), set())


class ClosureFinance(Turns, test_factory_closure.FactoryClosureTests):
    def test_finance_is_told_to_confirm_the_records(self):
        from apps.workflows import factory

        f = test_factory_closure.setup(base=self.base, capture=False)
        # A milestone finished after Finance confirmed: the records have to be confirmed again.
        test_delivery.complete_milestone(f.actor, f.case.pk, 'A later delivery', f.e['completion'].pk, rev(f.case))
        self.assertTrue(test_delivery.run_once())
        f.work = test_factory_closure.closure.start(f.actor, f.case.pk, 'CLOSURE-1', f.d.pk, f.inputs, 'Project closure', rev(f.case))
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        people = {'Finance'} & {row['role'] for row in reference_values(active_component('D05.role_principal_assignments', f.case))}
        if not people:
            name_people(f.case, f.e['policy_decision'], ('Finance', f.actor), ('PM', f.actor))
        self.assertEqual(self.told(f.work), {('finance', 'Confirm the financial records of a project that is closing.')})


class Reports(Turns, test_factory_reporting.FactoryReportingTests):
    def setUp(self):
        super().setUp()
        name_people(self.case, self.owner, ('PM', self.actor), ('PMO Lead', self.actor))

    def test_a_returned_report_tells_the_pm_and_the_new_version_is_new_again(self):
        from .test_factory_reporting import artifact

        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        name_people(self.case, self.owner, ('PM', self.actor), ('PMO Lead', self.actor))
        self.start_work()
        self.advance()
        self.assertEqual(self.told(self.work), {('review', 'A weekly report is ready for your review.')})
        self.review('return')
        self.advance()
        self.assertEqual(self.told(self.work), {('returned', 'A weekly report was returned. Correct it and ask for review again.')})
        self.assertFalse(WorkTurn.objects.get(work=self.work, cleared_at=None).quiet)
        alerts.mark_opened(self.actor, self.work.pk)
        self.correct()
        self.advance()
        self.assertEqual(self.told(self.work), {('review', 'A weekly report is ready for your review.')})
        self.assertFalse(WorkTurn.objects.get(work=self.work, cleared_at=None).quiet)

    def test_nothing_while_tola_writes_a_returned_report_again_and_a_failed_request_tells_the_pm(self):
        from .test_factory_reporting import artifact

        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        name_people(self.case, self.owner, ('PM', self.actor), ('PMO Lead', self.actor))
        self.start_work()
        self.advance()
        self.told(self.work)
        with patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic', 'OPENROUTER_API_KEY': 'synthetic'}):
            self.review('return')
        for status in ('queued', 'writing'):
            self.work.weekly_writing.update(status=status)
            self.assertEqual(self.told(self.work), set(), status)
        WorkTurnCheck.objects.update(checked_at=timezone.now() + work_turns.MARGIN * 2)
        self.assertEqual(work_turns.due(timezone.now()), [])
        self.work.weekly_writing.update(status='failed', finished_at=timezone.now() + work_turns.MARGIN * 3)
        self.assertEqual([work for work, _ in work_turns.due(timezone.now())], [self.work.pk])
        WorkTurnCheck.objects.update(checked_at=timezone.now())
        returned = {('returned', 'A weekly report was returned. Correct it and ask for review again.')}
        self.assertEqual(self.told(self.work), returned)
        alerts.mark_opened(self.actor, self.work.pk)
        self.work.weekly_writing.update(status='queued', finished_at=None)   # the PM asks Tola by hand, and she fails again
        self.assertEqual(self.told(self.work), set())
        self.work.weekly_writing.update(status='failed', finished_at=timezone.now())
        self.assertEqual(self.told(self.work), returned)
        self.assertFalse(WorkTurn.objects.get(work=self.work, cleared_at=None).quiet)

    def test_a_report_returned_again_before_any_check_saw_the_correction_is_new(self):
        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': role, 'actions': ['return']} for role in ('PMO Lead', 'Head of PMO')]}, self.owner)
        lead = get_user_model().objects.create_user('turns-weekly-lead')
        held = set(Grant.objects.filter(user=self.actor, case=self.case, active=True).values_list('action', flat=True))
        Grant.objects.bulk_create([Grant(case=self.case, user=lead, action=action) for action in held - {'factory.manage'}])
        name_people(self.case, self.owner, ('PM', self.actor), ('PMO Lead', lead), ('Head of PMO', lead))

        def send_back():
            self.work.refresh_from_db()
            reporting.review(lead, self.work.pk, self.work.revision, rev(self.case), reporting.document(self.work).pk, 'return',
                             'Please correct the timeline', source_check=None)
            self.advance()

        self.start_work()
        self.advance()
        send_back()
        self.told(self.work)
        alerts.mark_opened(self.actor, self.work.pk)
        self.correct()
        self.advance()
        send_back()
        self.assertEqual({station for station, _ in self.told(self.work)}, {'returned'})
        turn = WorkTurn.objects.get(work=self.work, cleared_at=None)
        self.assertEqual((turn.actor_id, turn.round, turn.quiet), (self.actor.pk, 2, False))
        self.assertEqual(tuple(work_turns.update_turns(self.work.pk)), (0, 1, 0))

    def test_a_report_corrected_while_its_review_waits_is_new_again(self):
        self.start_work()
        self.advance()
        self.told(self.work)
        alerts.mark_opened(self.actor, self.work.pk)
        self.correct()
        self.advance()
        self.told(self.work)
        turn = WorkTurn.objects.get(work=self.work, cleared_at=None)
        self.assertEqual((turn.station, turn.round, turn.quiet), ('review', 2, False))
        row = next(row for row in alerts.items(self.actor) if row['target_kind'] == 'work_turn')
        self.assertTrue(row['unread'])


class Plan(Turns, TestCase):
    def test_the_pm_is_told_to_record_a_departments_decision(self):
        """On the real steps a plan waits for, not a stand-in: the page's short list of them carries no status."""
        f = test_factory_planning.setup()
        work, pm = f['work'], f['a']
        name_people(f['c'], f['e']['policy_decision'], ('PM', pm))
        factory.run_until_wait(work.pk)
        self.assertEqual(self.told(work), {('plan', 'Record a department’s decision on a plan.')})
        [row] = [row for row in alerts.items(pm) if row['target_kind'] == 'work_turn']
        self.assertTrue(row['unread'])


class EscalationReturned(Turns, test_escalation_line.EscalationLineTests):
    def test_a_returned_note_tells_the_pm_until_tola_is_asked_again(self):
        from apps.workflows import factory_escalation as native

        artifact(self.a, self.c, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': role, 'actions': ['return']} for role in ('PMO Lead', 'Head of PMO')]}, self.owner)
        lead = get_user_model().objects.create_user('turns-escalation-lead')
        held = set(Grant.objects.filter(user=self.a, case=self.c, active=True).values_list('action', flat=True))
        Grant.objects.bulk_create([Grant(case=self.c, user=lead, action=action) for action in held - {'factory.manage'}])
        name_people(self.c, self.owner, ('PM', self.a), ('PMO Lead', lead), ('Head of PMO', lead))

        def act(step, actor, *values):
            self.w.refresh_from_db()
            step(actor, self.w.pk, self.w.revision, rev(self.c), *values)
            self.advance()

        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            self.raise_it()
            self.advance()
            act(native.decide, lead, self.r.pk, 'Head of PMO', 'approve', '')
            self.told(self.w)
            alerts.mark_opened(self.a, self.w.pk)
            act(native.request_communication_review, self.a, native.document(self.w).pk)
            self.assertEqual({station for station, _ in self.told(self.w)}, {'review'})
            act(native.review, lead, native.document(self.w).pk, 'return', 'Name the missed date')
            self.assertEqual(self.told(self.w), {('returned', 'An escalation was returned. Change the wording, then ask Tola to write it again.')})
            turn = WorkTurn.objects.get(work=self.w, cleared_at=None)
            self.assertEqual((turn.actor_id, turn.quiet), (self.a.pk, False))
            self.client.force_login(self.a)
            page = self.client.get(f'/api/v1/work/{self.w.pk}').json()
            self.assertTrue(page['next_step'].startswith('The PMO Lead sent the note back: Name the missed date.'), page['next_step'])
            line = self.client.get(f'/api/v1/work/{self.w.pk}/tracking').json()['line']
            self.assertTrue(line['next_step']['for_you'])
            self.assertTrue(line['next_step']['text'].startswith('The note was sent back.'), line['next_step'])
            self.w.refresh_from_db()
            native.request_redraft(self.a, self.w.pk, self.w.revision, rev(self.c), 'Lead with the missed 4 December date.')
            self.assertEqual(self.told(self.w), set())   # Tola is writing it again
            self.advance()
            self.assertEqual(self.told(self.w), {('draft', 'Check Tola’s draft escalation, then send it for review.')})
            self.assertFalse(WorkTurn.objects.get(work=self.w, cleared_at=None).quiet)


class ReturnedAndCorrected(Turns, TestCase):
    """What a person sent back and now has to look at again is New for them, although they opened it the first time."""

    def again(self, work, actor, station):
        """(round, quiet) of the person's turn at this station, and whether the list shows it as New."""
        self.told(work)
        turn = WorkTurn.objects.get(work=work, actor=actor, cleared_at=None)
        [row] = [row for row in alerts.items(actor) if row['target_kind'] == 'work_turn']
        self.assertEqual((turn.station, turn.round, turn.quiet, row['unread']), (station, 2, False, True))

    def opened(self, work, actor, station):
        self.assertIn(station, {at for at, _ in self.told(work)})
        alerts.mark_opened(actor, work.pk)

    def test_a_release_sent_back_and_fixed_by_someone_else(self):
        from apps.identity.models import Grant
        from apps.pmo import delivery
        from apps.pmo.issues import log_issue, update_issue
        from apps.workflows import factory

        from .document_helpers import artifact

        f = test_factory_delivery.setup()
        for kind in delivery.PLANNING:
            f.source(kind, {'requires_ui': False, 'client_signoff_required': False} if kind == 'ui_applicability' else {})
        artifact(f.actor, f.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return', 'reject']}]}, f.e['policy_decision'])
        owner = get_user_model().objects.create_user('turns-issue-owner')
        Grant.objects.bulk_create([Grant(case=f.case, user=owner, action=action) for action in (
            'case.read', 'issue.own', 'issue.work', 'issue.read', 'issue.respond', 'issue.log', 'issue.update', 'evidence.add',
            'factory.read', 'delivery.read')])
        state = log_issue(f.actor, f.case.pk, 'SYNTHETIC-RELEASE-BLOCKER', 'Sample login issue', 'Test defect', owner.pk,
                          'Repair the login retry behavior', f.e['requirements'].pk, 'Synthetic issue evidence', rev(f.case),
                          severity='Medium')
        fix = f.evidence('resolution', 'Synthetic QA observation of the corrected login retry behavior')
        factory.run_until_wait(f.work.pk)
        work = FactoryWork.objects.get(pk=f.work.pk)
        self.opened(work, f.actor, 'decision')
        self.client.force_login(f.actor)
        url = f'/api/v1/work/{work.pk}/planning-exit'
        panel = self.client.get(url).json()
        response = self.client.post(url, {**{key: panel[key] for key in ('expected_revision', 'case_revision', 'packet')},
            'verdict': 'return', 'evidence_id': f.e['plan'].pk, 'note': 'Review this exact issue fix first',
            'issue_id': state.issue_id}, content_type='application/json')
        self.assertLess(response.status_code, 300, response.content)
        self.told(work)
        seen = update_issue(owner, f.case.pk, state.issue_id, state.pk, 'acknowledge', f.e['requirements'].pk, 'Owner confirmed',
                            rev(f.case))
        update_issue(owner, f.case.pk, state.issue_id, seen.pk, 'resolve', f.e['requirements'].pk, 'Owner recorded the fix',
                     rev(f.case), fix_id=fix.pk)
        factory.run_until_wait(work.pk)
        self.again(work, f.actor, 'decision')

    def test_a_bid_response_sent_back_and_prepared_again(self):
        from apps.workflows import factory, factory_rfp

        f = factory_rfp_helpers.configured()
        work = factory_rfp_helpers.start(f)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.opened(work, f['actor'], 'review')
        old = factory_rfp.response_for(work)
        self.client.force_login(f['actor'])
        response = self.client.post(f'/api/v1/work/{work.pk}/reviews', {
            'kind': 'bid', 'subject': 'response', 'role': 'Engineering Lead', 'evidence_id': f['evidence']['policy_decision'].pk,
            'target_id': old.pk, 'verdict': 'return', 'note': 'Clarify the quoted requirement coverage',
            'expected_revision': work.revision, 'case_revision': rev(f['case'])}, content_type='application/json')
        self.assertLess(response.status_code, 300, response.content)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.told(work)
        payload = deepcopy(f['payload'])
        payload['matrix'][0]['response'] = 'Revised cited coverage after actual review'
        factory_rfp.correct(f['actor'], work.pk, work.revision, rev(f['case']), payload, 'Address returned wording')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertNotEqual(factory_rfp.response_for(work).pk, old.pk)
        self.again(work, f['actor'], 'review')

    def test_a_closure_report_sent_back_and_corrected(self):
        from apps.identity.models import Grant
        from apps.workflows import factory, factory_closure as closure

        from .document_helpers import artifact

        f = test_factory_closure.setup(review=True)
        artifact(f.actor, f.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': role, 'actions': ['return', 'reject']} for role in ('PMO Lead', 'Head of PMO')]},
                 f.e['policy_decision'])

        # The PM corrects what the PMO Lead sent back; a PMO Lead does not hold factory.manage while they decide.
        pm = get_user_model().objects.create_user('turns-closure-pm')
        Grant.objects.bulk_create([Grant(case=f.case, user=pm, action=action) for action in sorted(set(
            Grant.objects.filter(user=f.actor, case=f.case, active=True).values_list('action', flat=True))
            - {'delivery.closure_decide'})])

        def as_lead(on):
            Grant.objects.filter(user=f.actor, case=f.case, action='factory.manage').update(active=not on)

        def run():
            factory.run_until_wait(f.work.pk)
            f.work.refresh_from_db()

        run()
        first = closure.document(f.work)
        as_lead(True)
        self.opened(f.work, f.actor, 'decision')
        closure.review(f.actor, f.work.pk, f.work.revision, rev(f.case), first.pk, 'return', 'Please correct the report evidence')
        f.work.refresh_from_db()
        self.told(f.work)
        as_lead(False)
        run()
        report = f.evidence('closure_report', 'Synthetic report corrected after return')
        closure.correct(pm, f.work.pk, f.work.revision, rev(f.case), dict(f.inputs, report_evidence_id=report.pk),
                        'Corrected after the return')
        run()
        self.assertNotEqual(closure.document(f.work).pk, first.pk)
        self.again(f.work, f.actor, 'decision')


class Leadership(Turns, test_factory_leadership.FactoryLeadershipTests):
    RETURNED = ('returned', 'A leadership report was returned. Correct it and ask for review again.')

    def returned(self, *people):
        from .document_helpers import artifact

        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        name_people(self.case, self.owner, *people)
        self.start_work()
        self.advance()
        self.review('return')
        self.advance()
        self.assertEqual(self.told(self.work), {self.RETURNED})
        self.assertEqual(WorkTurn.objects.get(work=self.work, cleared_at=None).actor_id, self.actor.pk)

    def test_a_returned_report_tells_the_pmo_lead_when_no_pm_is_named(self):
        self.returned(('PMO Lead', self.actor))

    def test_a_returned_report_tells_the_pmo_lead_when_the_pm_cannot_correct_it(self):
        from apps.identity.models import Grant

        pm = get_user_model().objects.create_user('turns-reading-pm')
        Grant.objects.bulk_create([Grant(case=self.case, user=pm, action=action)
                                   for action in ('case.read', 'factory.read', 'report.read', 'meeting.read')])
        self.returned(('PM', pm), ('PMO Lead', self.actor))
        page = work_turns.page_for(pm, self.work.pk)
        self.assertEqual((page.current, page.for_you), ('returned', False))


class HeldRow(TransactionTestCase):
    """A row someone holds and never lets go (a forgotten database session) must not hold up the pass."""
    setUp_base = test_factory_reporting.FactoryReportingTests.setUp
    configure = test_factory_reporting.FactoryReportingTests.configure
    start_work = test_factory_reporting.FactoryReportingTests.start_work
    advance = test_factory_reporting.FactoryReportingTests.advance

    def test_a_held_work_row_costs_one_short_wait_and_goes_to_the_back(self):
        self.setUp_base()
        name_people(self.case, self.owner, ('PM', self.actor), ('PMO Lead', self.actor))
        self.start_work()
        self.advance()
        other = connections.create_connection('default')
        try:
            other.set_autocommit(False)
            with other.cursor() as cursor:
                cursor.execute('SELECT 1 FROM workflows_factorywork WHERE id = %s FOR UPDATE', [self.work.pk])
            # Twice: the first check of a work writes its row, later ones update it. Neither may wait without end.
            for attempt in range(2):
                WorkTurnCheck.objects.update(checked_at=timezone.now() - work_turns.FULL_EVERY * 2, failed_at=None)
                with patch.object(work_turns, 'LOCK_LIMIT', '1s'), self.assertLogs(work_turns.log):
                    started = timezone.now()
                    done = work_turns.run_pass(30)
                self.assertLess(timezone.now() - started, timedelta(seconds=20))
                self.assertEqual((done.failed, done.raised), (1, 0), attempt)
                self.assertEqual(work_turns.due(timezone.now()), [])   # not first again
        finally:
            other.rollback()
            other.close()
        work_turns.update_turns(self.work.pk)
        self.assertEqual(WorkTurn.objects.filter(cleared_at=None).count(), 1)


for _case, _source in ((Change, test_factory_change.FactoryChangeTests), (Costing, test_psl_sow.PslLineTests),
                       (IssueClose, test_issue_line_end_to_end.OwnerReportsAfterAcknowledging),
                       (ClosureFinance, test_factory_closure.FactoryClosureTests),
                       (EscalationReturned, test_escalation_line.EscalationLineTests),
                       (Reports, test_factory_reporting.FactoryReportingTests),
                       (Leadership, test_factory_leadership.FactoryLeadershipTests)):
    only_the_tests_of(_case, _source)
del _case, _source

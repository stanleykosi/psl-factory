"""Each line's own stations and the reader's next step (6 Dec 2026, apps/workflows/line_stations).

The walks here read each line's presentation row in the shapes its projection builds (fresh, in the middle, done), with stand-ins
for the records the row carries. The lines' own test modules walk the same stations from real records (test_psl_sow,
test_factory_minutes, test_factory_issues, test_factory_escalation)."""
from types import SimpleNamespace

from django.test import TestCase
from django.utils import timezone

from apps.workflows import line_stations as ls


class Found:
    def __init__(self, found):
        self.found = found

    def filter(self, **_):
        return self

    def exists(self):
        return self.found


class Version:
    """A document version whose latest review has `verdict` (None: not reviewed)."""
    def __init__(self, verdict=None):
        self.verdict = verdict
        self.reviews = self

    def order_by(self, *_):
        return self

    def values_list(self, *_, **__):
        return self

    def first(self):
        return self.verdict


def work(definition, status='waiting', investigated=False, **request):
    return SimpleNamespace(definition=definition, status=status, request=request, case=None, created_at=timezone.now(),
                           activities=Found(investigated), pk=1, case_id=None, source_head_id=None)


def walk(w, row):
    rows, current = ls.progress(w, row)
    return current, {r['key']: r['status'] for r in rows}


def steps(w, row, panels=()):
    """The next step for the acting reader (needs_me) and for a reader with nothing to do."""
    _, current = ls.progress(w, {**row, 'needs_me': True})
    return ls.next_step(w, {**row, 'needs_me': True}, current, set(panels)), ls.next_step(w, {**row, 'needs_me': False}, current, set(panels))


class Job(SimpleNamespace):
    lease_until = None


class TheWalk(TestCase):
    def test_every_registered_line_has_board_stations_with_unique_keys_and_plain_words(self):
        for definition, (stations, _) in ls.LINES.items():
            keys = [s.key for s in stations]
            self.assertEqual(len(keys), len(set(keys)), definition)
            self.assertLessEqual(len(keys), 12, definition)
            for s in stations:
                self.assertIn(s.kind, (ls.AGENT, ls.PERSON, ls.AUTO), (definition, s.key))
                self.assertTrue(s.label and s.role and s.act and s.wait, (definition, s.key))
                self.assertFalse(s.panel is None and s.button, (definition, s.key))

    def test_an_unreadable_record_is_never_done_and_a_later_record_never_shows_done_before_an_earlier_station(self):
        w = work('pmo-weekly-report/v1', status='verified')
        current, rows = walk(w, {})                     # the row has no report panel: nothing can be read
        self.assertEqual(current, 'week')
        self.assertNotIn('done', rows.values())
        version = Version('approve')
        row = {'reporting': {'data': {'inputs': {}, 'manifest': None}, 'document': version, 'receipts': [], 'jobs': []}}
        current, rows = walk(work('pmo-weekly-report/v1'), row)
        self.assertEqual(current, 'publish')            # a version exists, so the earlier stations count; the send has not run
        row['reporting']['document'] = None
        current, rows = walk(work('pmo-weekly-report/v1'), row)
        self.assertEqual((current, rows['review']), ('week', 'todo'))

    def test_stopped_changed_and_uncertain_work_say_so_instead_of_a_station_step(self):
        row = {'reporting': {'data': {'inputs': {'content_id': 4}, 'manifest': {'a': 1}}, 'document': None, 'receipts': [], 'jobs': []}}
        w = work('pmo-weekly-report/v1', status='cancelled')
        self.assertEqual(ls.next_step(w, row, 'update', set())['text'], 'This work was stopped. Its history is kept below.')
        w = work('pmo-weekly-report/v1')
        step = ls.next_step(w, {**row, 'readiness_changed': True, 'can_reassess': True}, 'update', set())
        self.assertEqual((step['for_you'], step['text']), (True, 'A record this work relied on has changed. Check the change before the work goes on.'))
        step = ls.next_step(w, {**row, 'can_reconcile': False}, 'update', set())
        self.assertEqual(step['text'], 'Tola is writing the update and assembling the report on the client template. Nothing is needed from you now.')
        w.status = 'waiting_effect'
        step = ls.next_step(w, row, 'publish', set())
        self.assertEqual((step['for_you'], step['text']), (False, 'We don’t know whether the last send arrived. Waiting for it to be checked.'))

    def test_a_target_is_given_only_when_the_page_has_the_stations_panel(self):
        row = {'reporting': {'data': {'inputs': {'content_id': 4}, 'manifest': {'a': 1}}, 'document': Version(), 'receipts': [], 'jobs': []}}
        w = work('pmo-weekly-report/v1')
        mine, _ = steps(w, row, panels=())
        self.assertEqual((mine['for_you'], mine['target'], mine['button']), (True, None, None))
        mine, _ = steps(w, row, panels=('weekly-report',))
        self.assertEqual((mine['target'], mine['button']), ('weekly-report', 'Go to the review'))


class PreSaleLines(TestCase):
    def test_rfp_response(self):
        rfp = {'response': None, 'document': None, 'submission': None, 'outcome': None, 'state': None}
        current, rows = walk(work('rfp-response/v1'), {'rfp': rfp})
        self.assertEqual((current, rows['prepare']), ('investigate', 'todo'))
        current, _ = walk(work('rfp-response/v1', investigated=True), {'rfp': rfp})
        self.assertEqual(current, 'prepare')
        submitted = dict(rfp, response=SimpleNamespace(commercial=None), document=Version(), submission=object(),
                         outcome=SimpleNamespace(result='pending'))
        current, rows = walk(work('rfp-response/v1', investigated=True), {'rfp': submitted})
        self.assertEqual((current, rows['submit']), ('outcome', 'done'))   # a pending outcome is not the client's decision
        mine, other = steps(work('rfp-response/v1', investigated=True), {'rfp': submitted}, panels=('bid-outcomes',))
        self.assertEqual((mine['target'], mine['button']), ('bid-outcomes', 'Go to the outcome'))
        self.assertEqual(other['text'], 'Waiting for the PM to record the client’s decision.')
        won = dict(submitted, outcome=SimpleNamespace(result='won'), disposition=object())
        current, rows = walk(work('rfp-response/v1', status='verified', investigated=True), {'rfp': won})
        self.assertEqual((current, set(rows.values())), (None, {'done'}))

    def test_engagement(self):
        """L04 boards (10 Dec 2026): Project details, Assign the PM (skipped when the PM is already named), Registered."""
        state = {'changed': False, 'planning_packet': None, 'assignment': None, 'planning_work': None, 'registration': None,
                 'details': False, 'assignment_automatic': False, 'acts': []}
        current, rows = walk(work('engagement/v1'), {'engagement': state})
        self.assertEqual((current, list(rows)), ('details', ['details', 'assign', 'registered']))
        # the reader's turn is the station's own: the PMO Lead who can only assign is not told it is their turn on Project details
        pm, other = steps(work('engagement/v1'), {'engagement': dict(state, acts=['details'])})
        self.assertTrue(pm['for_you'])
        self.assertEqual(pm['text'], 'Check Tola’s project details, then confirm them.')
        pm_only_assigns, other = steps(work('engagement/v1'), {'engagement': dict(state, acts=['assign'])})
        self.assertFalse(pm_only_assigns['for_you'])
        self.assertEqual(other['text'], 'Waiting for the project’s PM to confirm the project details.')
        recorded = dict(state, details=True, planning_packet=3)
        current, rows = walk(work('engagement/v1'), {'engagement': recorded})
        self.assertEqual((current, rows['details']), ('assign', 'done'))
        self.assertTrue(steps(work('engagement/v1'), {'engagement': dict(recorded, acts=['assign'])})[0]['for_you'])
        # the PM named from the project's one appointment: Assign the PM is not on this path
        named = dict(recorded, assignment=1, assignment_automatic=True)
        current, rows = walk(work('engagement/v1'), {'engagement': named})
        self.assertEqual((current, rows['assign']), ('registered', 'skipped'))
        done = dict(named, planning_work=2, registration=4)
        self.assertEqual(walk(work('engagement/v1', status='verified'), {'engagement': done})[0], None)
        self.assertEqual(walk(work('engagement/v1'), {'engagement': done})[0], 'registered')
        # registering with its details in one press: the details station is done by the registration itself
        self.assertEqual(walk(work('engagement/v1'), {'engagement': dict(done, details=False)})[1]['details'], 'done')
        self.assertEqual(walk(work('engagement/v1', status='verified'), {'engagement': dict(done, changed=True)})[0], 'details')


class PmoLines(TestCase):
    def report(self, version=None, receipts=(), jobs=(), **inputs):
        return {'data': {'inputs': inputs, 'manifest': {'meetings': []} if inputs else None}, 'document': version,
                'receipts': list(receipts), 'jobs': list(jobs)}

    def test_weekly_report(self):
        self.assertEqual(walk(work('pmo-weekly-report/v1'), {'reporting': self.report()})[0], 'week')
        row = {'reporting': self.report(content_id=None, template_id=3)}
        self.assertEqual(walk(work('pmo-weekly-report/v1'), row)[0], 'update')
        row = {'reporting': self.report(Version(), content_id=4, template_id=3)}
        self.assertEqual(walk(work('pmo-weekly-report/v1'), row)[0], 'review')
        _, other = steps(work('pmo-weekly-report/v1'), row)
        self.assertEqual(other['text'], 'Waiting for the PMO Lead to review the report.')
        row = {'reporting': self.report(Version('return'), content_id=4, template_id=3)}
        self.assertEqual(walk(work('pmo-weekly-report/v1'), row)[0], 'review')        # a returned report is not approved
        unknown = Job(status='unknown')
        current, rows = walk(work('pmo-weekly-report/v1'), {'reporting': self.report(Version('approve'), jobs=[unknown], content_id=4)})
        self.assertEqual((current, rows['publish']), ('publish', 'current'))  # an uncertain send stays current
        self.assertEqual(list(rows), ['week', 'update', 'review', 'publish'])
        sent = {'reporting': self.report(Version('approve'), receipts=[1], jobs=[Job(status='confirmed')], content_id=4)}
        current, rows = walk(work('pmo-weekly-report/v1'), sent)
        self.assertEqual(current, 'publish')
        self.assertIsNone(walk(work('pmo-weekly-report/v1', status='verified'), sent)[0])

    def test_leadership_report_reviews_monthly_reports_only(self):
        row = {'reporting': self.report(Version())}
        self.assertEqual(walk(work('pmo-leadership-report/v1', kind='monthly_executive'), row)[0], 'review')
        current, rows = walk(work('pmo-leadership-report/v1', kind='internal_tuesday'), row)
        self.assertEqual((current, rows['review']), ('publish', 'skipped'))
        self.assertEqual(list(walk(work('pmo-leadership-report/v1'), row)[1]), ['period', 'draft', 'review', 'publish'])   # L11: four stations
        self.assertEqual(walk(work('pmo-leadership-report/v1', kind='monthly_executive'), {'reporting': self.report()})[0], 'period')

    def test_change_request(self):
        def row(stage):
            return {'change': {'status': {'stage': stage}, 'version': None}}
        current, rows = walk(work('pmo-change/v1'), row('impact'))
        self.assertEqual((current, rows['decide']), ('impact', 'todo'))
        _, other = steps(work('pmo-change/v1'), row('impact'))
        self.assertEqual(other['text'], 'Waiting for Engineering, QA, Infra and Security (recorded by the PM) to record their impact.')
        self.assertEqual(walk(work('pmo-change/v1'), row('authorization'))[0], 'decide')   # the decisions cannot be read here: not done
        self.assertEqual(walk(work('pmo-change/v1'), row('execution'))[0], 'execution')
        self.assertEqual(walk(work('pmo-change/v1'), row('signatures'))[0], 'close')
        self.assertEqual(walk(work('pmo-change/v1'), row('complete'))[0], 'close')   # the factory's own check is Close's finish
        self.assertIsNone(walk(work('pmo-change/v1', status='verified'), row('complete'))[0])
        self.assertEqual(walk(work('pmo-change/v1'), row('source'))[0], 'impact')
        # 10 Dec 2026 (L07 boards): the logged change is station 1, always done; the go-live note is part of Execution and evidence
        current, rows = walk(work('pmo-change/v1'), row('go_live'))
        self.assertEqual((current, rows['change'], rows['notice']), ('execution', 'done', 'done'))
        self.assertEqual([r['key'] for r in ls.progress(work('pmo-change/v1'), row('impact'))[0]],
                         ['change', 'impact', 'decide', 'authorize', 'notice', 'execution', 'close'])

    def test_issue_followup_has_the_boards_three_stations(self):
        rows, current = ls.progress(work('pmo-issues/v1'), {'issues': {'investigation': None, 'native': {}}})
        self.assertEqual(([r['label'] for r in rows], current), (['The issue', 'Owner acknowledges and reports', 'Close'], 'investigate'))

    def test_issue_followup_follows_the_issues_own_status(self):
        # 10 Dec 2026 (live 29): Acknowledge, Started and Progress keep the line at station 2; only Resolved reaches Close; only Closed finishes it
        def issue(status):
            return {'issues': {'investigation': None, 'native': {'status': status}, 'issue': SimpleNamespace(current=SimpleNamespace(status=status))}}
        for status in ('Open', 'In Progress'):
            current, rows = walk(work('pmo-issues/v1', investigated=True, status='verified'), issue(status))   # a verified update is not a fixed issue
            self.assertEqual((current, rows['investigate'], rows['owner'], rows['close']), ('owner', 'done', 'current', 'todo'))
        current, rows = walk(work('pmo-issues/v1', investigated=True, status='verified'), issue('Resolved'))
        self.assertEqual((current, rows['owner'], rows['close']), ('close', 'done', 'current'))
        self.assertIsNone(walk(work('pmo-issues/v1', investigated=True), issue('Closed'))[0])       # done by the closure log, not the factory's check
        self.assertEqual(walk(work('pmo-issues/v1', investigated=True), issue('Open'))[0], 'owner')  # not resolved: back with the owner
        mine, _ = steps(work('pmo-issues/v1', investigated=True), issue('Open'))
        self.assertNotIn('Done', mine['text'])

    def test_emergency_change(self):
        def row(stage, document=None):
            return {'emergency': {'status': {'stage': stage, 'outcome': None}, 'document': document}}
        # 10 Dec 2026 (L12 boards): What happened, Preauthorise, Outcome, Retrospective decision, Report
        rows, _ = ls.progress(work('pmo-emergency/v1'), row('preauthorization'))
        self.assertEqual([r['key'] for r in rows], ['happened', 'preauth', 'outcome', 'retro', 'report'])
        self.assertEqual(walk(work('pmo-emergency/v1'), row('preauthorization'))[0], 'happened')
        self.assertEqual(walk(work('pmo-emergency/v1', investigated=True), row('preauthorization'))[0], 'preauth')
        self.assertEqual(walk(work('pmo-emergency/v1', investigated=True), row('refused'))[0], 'preauth')
        _, other = steps(work('pmo-emergency/v1', investigated=True), row('preauthorization'))
        self.assertEqual(other['text'], 'Waiting for the Incident Lead, Engineering Lead or CTO to decide on the emergency change.')
        self.assertEqual(walk(work('pmo-emergency/v1'), row('implementation'))[0], 'outcome')
        self.assertEqual(walk(work('pmo-emergency/v1'), row('retrospective'))[0], 'outcome')     # no recorded review yet: the outcome is not confirmed
        current, rows = walk(work('pmo-emergency/v1'), row('report'))
        self.assertEqual((current, rows['retro']), ('report', 'done'))
        self.assertEqual(walk(work('pmo-emergency/v1'), row('complete', Version()))[0], 'report')   # done only once the work is verified
        self.assertIsNone(walk(work('pmo-emergency/v1', status='verified'), row('complete', Version()))[0])

    def test_planning(self):
        # 10 Dec 2026 (L05 boards): Plan, Baseline agreed, Hand off to delivery
        self.assertEqual(walk(work('planning/v1'), {})[0], 'plan')
        waiting = {'department_requests': [{'status': 'referenced_accepted'}, {'status': 'awaiting_source'}]}
        self.assertEqual(walk(work('planning/v1'), waiting)[0], 'plan')
        confirmed = {'plan': {'confirmed': True, 'baseline': False, 'acts': ['baseline']}}
        current, rows = walk(work('planning/v1'), confirmed)
        self.assertEqual((current, rows['plan']), ('baseline', 'done'))
        mine, _ = steps(work('planning/v1'), confirmed, panels=('planning-owner-requests',))
        self.assertEqual((mine['for_you'], mine['target'], mine['button']), (True, 'planning-owner-requests', 'Go to the baseline'))
        _, other = steps(work('planning/v1'), {'plan': {'confirmed': True, 'acts': []}})
        self.assertEqual((other['for_you'], other['text']), (False, 'Waiting for the project’s PM to agree the baseline.'))
        self.assertEqual(walk(work('planning/v1'), {'plan': {'confirmed': True, 'baseline': True}})[0], 'handoff')
        answered = {'department_requests': [{'status': 'referenced_accepted'}]}
        self.assertEqual(walk(work('planning/v1'), answered)[0], 'baseline')
        mine, _ = steps(work('planning/v1'), {'plan': {'acts': ['plan']}}, panels=('planning-owner-requests',))
        self.assertEqual((mine['for_you'], mine['button']), (True, 'Go to the plan'))
        _, not_yours = steps(work('planning/v1'), {'plan': {'acts': ['baseline']}}, panels=('planning-owner-requests',))
        self.assertEqual(not_yours['text'], 'Waiting for the project’s PM to confirm the plan.')   # acts is the whole answer, not needs_me


class DeliveryLines(TestCase):
    def test_release_gates(self):
        # 10 Dec 2026 (L13 boards): Progress, Readiness decision, Record the release
        def row(decision='held', sources='held', released=False, can_record=False):
            return {'delivery': {'checks': {'planning_decision': {'status': decision}, 'planning_sources': {'status': sources}},
                                 'released': released, 'can_record': can_record}}
        current, rows = walk(work('delivery-release/v1'), row())
        self.assertEqual((current, rows['progress']), ('progress', 'current'))
        self.assertEqual(walk(work('delivery-release/v1'), row(sources='ready'))[0], 'decision')
        mine, other = steps(work('delivery-release/v1'), {**row(sources='ready'), 'needs_me': True}, panels=('release-register',))
        self.assertEqual((mine['target'], mine['button'], other['text']), ('release-register', 'Go to the decision', 'Waiting for the PMO Lead to decide the release readiness.'))
        self.assertEqual(walk(work('delivery-release/v1'), row('ready', 'held'))[0], 'release')
        mine, _ = steps(work('delivery-release/v1'), row('ready', can_record=True), panels=('release-register',))
        _, other = steps(work('delivery-release/v1'), row('ready'), panels=('release-register',))
        self.assertEqual((mine['for_you'], mine['button'], other['for_you'], other['text']), (True, 'Go to the release', False, 'Waiting for the release recorder to record the release.'))
        # recorded, but the work is not verified yet: the last station is the factory's own check
        self.assertEqual(walk(work('delivery-release/v1'), row('ready', released=True))[0], 'release')
        self.assertIsNone(walk(work('delivery-release/v1', status='verified'), row('ready', released=True))[0])
        self.assertEqual(walk(work('delivery-release/v1', status='verified'), row('ready'))[0], 'release')   # verified, but not yet released

    def test_go_live(self):
        def row(version=None, publication=None, delivered=False, acceptance=None, sent_record=None, sending_set_up=True, can_record_sent=False):
            return {'go_live': {'document': version, 'publication': publication, 'delivery_complete': delivered, 'acceptance': acceptance,
                                'sent_record': sent_record, 'sending_set_up': sending_set_up, 'can_record_sent': can_record_sent}}
        current, rows = walk(work('delivery-go-live/v1'), row())
        self.assertEqual((current, list(rows)), ('document', ['document', 'review', 'send', 'signatures']))
        self.assertEqual(walk(work('delivery-go-live/v1'), row(Version()))[0], 'review')
        self.assertEqual(walk(work('delivery-go-live/v1'), row(Version('approve')))[0], 'send')
        mine, other = steps(work('delivery-go-live/v1'), row(Version('approve'), sending_set_up=False, can_record_sent=True), panels=('go-live-signoff',))
        self.assertEqual((mine['for_you'], mine['target'], mine['button']), (True, 'go-live-signoff', 'Go to the record'))
        self.assertEqual(other['text'], 'Record that the go-live document was sent to the client.')
        _, other = steps(work('delivery-go-live/v1'), row(Version('approve'), object(), True))
        self.assertEqual(other['text'], 'Waiting for the PM to record the signatures.')
        self.assertEqual(walk(work('delivery-go-live/v1'), row(Version('approve'), object(), True, object()))[0], 'signatures')
        self.assertIsNone(walk(work('delivery-go-live/v1', status='verified'), row(Version('approve'), object(), True, object()))[0])

    def test_hypercare(self):
        def row(release='held', acceptance='held', stability='held', qualified=None):
            checks = {'release': {'status': release}, 'acceptance': {'status': acceptance}, 'stability': {'status': stability}}
            return {'hypercare': {'checks': checks, 'assessment': None if qualified is None else SimpleNamespace(snapshot={'qualified': qualified})}}
        current, rows = walk(work('delivery-hypercare/v1'), row())
        self.assertEqual((current, list(rows)), ('observations', ['observations', 'evaluate']))
        self.assertEqual(walk(work('delivery-hypercare/v1'), row('ready'))[0], 'observations')
        self.assertEqual(walk(work('delivery-hypercare/v1'), row('ready', 'ready', 'ready', False))[0], 'evaluate')   # not met is not done
        self.assertEqual(walk(work('delivery-hypercare/v1'), row('ready', 'ready', 'ready', True))[0], 'evaluate')
        self.assertIsNone(walk(work('delivery-hypercare/v1', status='verified'), row('ready', 'ready', 'ready', True))[0])

    def test_handover_document_path_and_contract_path(self):
        receipt = lambda status: {'ack': SimpleNamespace(data={'status': status})}
        def row(version=None, publication=None, receipts=(), contract=None):
            return {'handover': {'document': version, 'publication': publication, 'receipts': list(receipts), 'contract_state': contract}}
        current, rows = walk(work('delivery-handover/v1'), row())
        self.assertEqual((current, list(rows)), ('pack', ['pack', 'review', 'send', 'ack']))
        self.assertEqual(walk(work('delivery-handover/v1'), row(Version()))[0], 'review')
        current, _ = walk(work('delivery-handover/v1'), row(Version('approve'), object(), [receipt('gaps')]))
        self.assertEqual(current, 'ack')                                   # Support recorded gaps: not received
        _, other = steps(work('delivery-handover/v1'), row(Version('approve'), object(), [receipt('gaps')]))
        self.assertEqual(other['text'], 'Waiting for Support to acknowledge the handover.')
        self.assertEqual(walk(work('delivery-handover/v1'), row(Version('approve'), object(), [receipt('received')]))[0], 'ack')
        self.assertIsNone(walk(work('delivery-handover/v1', status='verified'), row(Version('approve'), object(), [receipt('received')]))[0])
        current, rows = walk(work('delivery-handover/v1'), row(contract='awaiting_receipt'))
        self.assertEqual((current, rows['review'], rows['send']), ('ack', 'skipped', 'skipped'))

    def test_archive(self):
        def row(storage='held', archived=None):
            return {'archive': {'checks': {'storage': {'status': storage}}, 'assessment': archived}}
        current, rows = walk(work('delivery-archive/v1'), row())
        self.assertEqual((current, list(rows)), ('inventory', ['inventory', 'archive']))
        self.assertEqual(walk(work('delivery-archive/v1', investigated=True), row())[0], 'archive')
        _, other = steps(work('delivery-archive/v1', investigated=True), row())
        self.assertEqual(other['text'], 'Waiting for the project’s PM to archive the project’s artifacts.')
        self.assertEqual(walk(work('delivery-archive/v1', investigated=True), row('ready'))[0], 'archive')
        self.assertIsNone(walk(work('delivery-archive/v1', status='verified'), row('ready', object()))[0])

    def test_closure(self):
        def row(version=None, verdict=None, closed=None, ready=False, correction=False):
            decision = SimpleNamespace(data={'verdict': verdict}) if verdict else None
            return {'closure': {'document': version, 'decision': decision, 'closure': closed, 'report': {'ready_to_prepare': ready},
                                'needs_correction': correction}}
        current, rows = walk(work('delivery-closure/v1'), row())
        self.assertEqual((current, list(rows)), ('report', ['report', 'finance', 'decision', 'closed']))
        self.assertEqual(walk(work('delivery-closure/v1', investigated=True), row())[0], 'finance')
        self.assertEqual(walk(work('delivery-closure/v1'), row(Version(), ready=True))[0], 'decision')
        self.assertEqual(walk(work('delivery-closure/v1'), row(Version(), 'return', ready=True, correction=True))[0], 'decision')
        self.assertEqual(walk(work('delivery-closure/v1'), row(Version(), 'approve', ready=True))[0], 'closed')
        self.assertEqual(walk(work('delivery-closure/v1'), row(Version(), 'approve', object(), True))[0], 'closed')
        self.assertIsNone(walk(work('delivery-closure/v1', status='verified'), row(Version(), 'approve', object(), True))[0])


class FinanceLines(TestCase):
    def test_management_accounts(self):
        def row(tasks=(), reviews=(), mapping=None, formula=None, document=None, saved=()):
            return {'accounting': {'stations': set(saved), 'state': {'tasks': list(tasks), 'reviews': [{'review': {'valid': v}} for v in reviews], 'mapping': mapping,
                                                                     'formula': formula, 'document': document}}}
        line = 'finance-accounts/v1'
        _, rows = walk(work(line), row())
        # FL3: the eight stations of the boards
        self.assertEqual(list(rows), ['lineup', 'adjustments', 'review', 'notes', 'balance', 'budget', 'breakdown', 'verify'])
        self.assertEqual(walk(work(line), row())[0], 'lineup')
        # the accounts are with the person until they are sent for review, even once the factory has opened the review
        self.assertEqual(walk(work(line, investigated=True), row(tasks=[1], reviews=[False]))[0], 'lineup')
        # sent for review: Adjustments next, then the Finance reviewer
        self.assertEqual(walk(work(line, investigated=True), row(tasks=[1], reviews=[False], saved=['lineup']))[0], 'adjustments')
        self.assertEqual(walk(work(line, investigated=True), row(tasks=[1], reviews=[False], saved=['lineup', 'adjustments']))[0], 'review')
        _, other = steps(work(line, investigated=True), row(tasks=[1], reviews=[False], saved=['lineup', 'adjustments']))
        self.assertEqual(other['text'], 'Waiting for the Finance reviewer to review the accounts.')
        # after the review each station is the person's, in the board's order
        reviewed = dict(reviews=[True], mapping=1)
        self.assertEqual(walk(work(line, investigated=True), row(**reviewed, saved=['lineup', 'adjustments']))[0], 'notes')
        self.assertEqual(walk(work(line, investigated=True), row(**reviewed, saved=['lineup', 'adjustments', 'notes']))[0], 'balance')
        self.assertEqual(walk(work(line, investigated=True), row(**reviewed, saved=['lineup', 'adjustments', 'notes', 'balance']))[0], 'budget')
        self.assertEqual(walk(work(line, investigated=True), row(**reviewed, saved=['lineup', 'adjustments', 'notes', 'balance', 'budget']))[0], 'breakdown')
        everything = ['lineup', 'adjustments', 'notes', 'balance', 'budget', 'breakdown']
        self.assertEqual(walk(work(line, investigated=True), row(**reviewed, formula=2, document=3, saved=everything))[0], 'verify')
        self.assertEqual(walk(work(line, investigated=True), row(**reviewed, formula=2, document=3, saved=[*everything, 'publish']))[0], 'verify')   # done only when verified
        self.assertIsNone(walk(work(line, investigated=True, status='verified'), row(**reviewed, formula=2, document=3, saved=[*everything, 'publish']))[0])
        # a work never lined up through the stations has no records: its Adjustments to Income breakdown count as done once the reviews are
        self.assertEqual(walk(work(line, investigated=True), row(**reviewed))[0], 'verify')
        self.assertIsNone(walk(work(line, investigated=True, status='verified'), row(**reviewed, formula=2, document=3))[0])
        self.assertEqual(walk(work(line), {'accounting': {'state': None}})[0], 'lineup')   # unreadable

    def test_income_schedules_keep_their_own_stations(self):
        def row(stage, schedule=None):
            return {'schedules': {'native': {'stage': stage}, 'schedule': schedule}}
        income = dict(kind='income')
        self.assertEqual(walk(work('finance-schedules/v1', **income), row('preparation'))[0], 'investigate')
        self.assertEqual(walk(work('finance-schedules/v1', **income), row('rebuild', object()))[0], 'prepare')
        self.assertEqual(walk(work('finance-schedules/v1', **income), row('output_review', object()))[0], 'review')
        current, rows = walk(work('finance-schedules/v1', status='verified', **income), row('complete', object()))
        self.assertEqual((current, rows['verify'], rows['export']), (None, 'done', 'skipped'))

    def test_schedule_inventory_stations(self):
        """FL5: Inventory, Ask the owners, Waiting for evidence (the person's recordings), then the native review."""
        def row(stage):
            return {'schedules': {'native': {'stage': stage}, 'schedule': None}}
        inventory = dict(kind='inventory')
        current, rows = walk(work('finance-schedules/v1', **inventory), row('preparation'))
        self.assertEqual((current, list(rows)), ('inventory', ['inventory', 'ask', 'wait', 'review', 'verify', 'export']))
        self.assertEqual(rows['export'], 'skipped')
        self.assertEqual(walk(work('finance-schedules/v1', **inventory), row('output_review'))[0], 'inventory')     # the person's recordings come first
        self.assertIsNone(walk(work('finance-schedules/v1', status='verified', **inventory), row('complete'))[0])

    def test_fixed_assets(self):
        """FL4: Register, Review the register, Schedule, Review the schedule, Reviewed."""
        def row(stage, schedule=None):
            return {'ppe': {'native': {'stage': stage}, 'schedule': schedule}}
        current, rows = walk(work('finance-ppe/v1', investigated=True), row('source_review'))
        self.assertEqual((current, list(rows)), ('register', ['register', 'review_register', 'prepare', 'review', 'verify']))
        self.assertEqual(walk(work('finance-ppe/v1'), row('basis_review'))[0], 'register')
        self.assertEqual(walk(work('finance-ppe/v1'), row('returned'))[0], 'register')
        self.assertEqual(walk(work('finance-ppe/v1'), row('calculation'))[0], 'prepare')
        self.assertEqual(walk(work('finance-ppe/v1'), row('output_review', object()))[0], 'review')
        self.assertIsNone(walk(work('finance-ppe/v1', status='verified'), row('complete', object()))[0])

    def test_cash_forecast(self):
        """FL8: Money in and out, Opening cash, Review, Internal and group versions, Record the actuals, Roll forward."""
        def row(stage, audience='internal', document=None, run=None):
            return {'forecast': {'status': {'stage': stage, 'audience': audience}, 'document': document, 'run': run}}
        current, rows = walk(work('finance-forecast/v1'), row('source'))
        self.assertEqual((current, list(rows)), ('inputs', ['inputs', 'opening', 'review', 'versions', 'actuals', 'roll']))
        self.assertEqual(walk(work('finance-forecast/v1'), row('rework'))[0], 'inputs')      # returned to the preparer
        self.assertEqual(walk(work('finance-forecast/v1'), row('review'))[0], 'inputs')      # the person's check is not gated by the factory
        self.assertEqual(walk(work('finance-forecast/v1'), row('publication', document=Version()))[0], 'versions')
        current, rows = walk(work('finance-forecast/v1', status='verified'), row('complete', document=Version()))
        self.assertEqual((current, rows['versions']), ('actuals', 'done'))      # later: Finance records what happened
        _, other = steps(work('finance-forecast/v1', status='verified'), row('complete', document=Version()))
        self.assertEqual(other['text'], 'Waiting for Finance to record and match the actuals.')
        current, rows = walk(work('finance-forecast/v1', status='verified'), row('complete', 'group', Version()))
        self.assertEqual((current, rows['actuals'], rows['roll']), (None, 'skipped', 'skipped'))

    def test_ledger_reference(self):
        def row(stage):
            return {'ledger': {'native': {'stage': stage}}}
        self.assertEqual(list(walk(work('finance-ledger/v1'), row('capture'))[1]), ['observe', 'review', 'trial', 'units', 'unitreview'])   # FL2: the board's five stations
        self.assertEqual(walk(work('finance-ledger/v1'), row('capture'))[0], 'observe')
        mine, other = steps(work('finance-ledger/v1'), row('capture'))
        for step in (mine, other):   # the working state of the first station: Chidi is reading, for everyone
            self.assertEqual(step['text'], 'Chidi is reading the supplied reference. Nothing is needed from you now.')
        self.assertEqual(walk(work('finance-ledger/v1'), row('observation'))[0], 'observe')
        self.assertEqual(walk(work('finance-ledger/v1'), row('review'))[0], 'review')
        self.assertEqual(walk(work('finance-ledger/v1'), row('held'))[0], 'observe')
        # Trial balance, Business units and Review unit totals follow the reference check: the work being verified does not finish them
        def later(**done):
            return {'ledger': {'native': {'stage': 'complete'}}, 'ledger_flow': {'done': done}}
        self.assertEqual(walk(work('finance-ledger/v1', status='verified'), later())[0], 'trial')
        self.assertEqual(walk(work('finance-ledger/v1', status='verified'), later(trial=True))[0], 'units')
        self.assertEqual(walk(work('finance-ledger/v1', status='verified'), later(trial=True, units=True))[0], 'unitreview')
        self.assertIsNone(walk(work('finance-ledger/v1', status='verified'), later(trial=True, units=True, unitreview=True))[0])

    def test_business_unit_report(self):
        """14 Dec 2026 (FL7 boards): eight stations. The native stages carry stations 1 to 3 and 7; year to date, the chart, the report's
        review and the scope change are the Finance Lead's and the reviewer's own saves."""
        row = lambda stage, **saved: {'bu_stage': stage, 'finance_saved': saved}
        self.assertEqual([s.key for s in ls.LINES['finance-bu/v1'][0]], ['revenue', 'costs', 'totals', 'ytd', 'chart', 'review', 'publish', 'scope'])
        self.assertEqual(walk(work('finance-bu/v1'), row('source_review'))[0], 'revenue')
        self.assertEqual(walk(work('finance-bu/v1'), row('calculate'))[0], 'costs')
        self.assertEqual(walk(work('finance-bu/v1'), row('result_review'))[0], 'totals')
        # the totals are approved: the saved stations come before publishing, in the boards' order
        self.assertEqual(walk(work('finance-bu/v1'), row('publish'))[0], 'ytd')
        self.assertEqual(walk(work('finance-bu/v1'), row('publish', ytd=True))[0], 'chart')
        self.assertEqual(walk(work('finance-bu/v1'), row('publish', ytd=True, chart=True))[0], 'review')
        self.assertEqual(walk(work('finance-bu/v1'), row('publish', ytd=True, chart=True, report_review=True))[0], 'publish')
        self.assertEqual(walk(work('finance-bu/v1'), row('receipt', ytd=True, chart=True, report_review=True))[0], 'publish')
        done = row('complete', ytd=True, chart=True, report_review=True)
        self.assertIsNone(walk(work('finance-bu/v1'), done)[0])
        # Scope change is "any time": skipped until a request is saved, then open until it is decided
        self.assertEqual(walk(work('finance-bu/v1'), done)[1]['scope'], 'skipped')
        self.assertEqual(walk(work('finance-bu/v1'), row('complete', ytd=True, chart=True, report_review=True, scope='asked'))[0], 'scope')
        # the reader's turn is theirs on that station only
        mine, other = steps(work('finance-bu/v1'), {**row('result_review'), 'finance_acts': {'totals'}}, panels=('bu-stations',))
        self.assertEqual((mine['for_you'], mine['button'], other['for_you']), (True, 'Go to the review', True))
        _, other = steps(work('finance-bu/v1'), {**row('result_review'), 'finance_acts': set()}, panels=('bu-stations',))
        self.assertEqual((other['for_you'], other['text']), (False, 'Waiting for the BU reviewer to review the totals.'))

    def test_payroll_costs(self):
        """14 Dec 2026 (FL6 boards): seven stations. A reader who cannot open rows still sees the right stations, from the row's own stage."""
        row = lambda stage, **saved: {'payroll_stage': stage, 'finance_saved': saved}
        self.assertEqual(walk(work('finance-payroll/v1'), row('input_review'))[0], 'combine')
        self.assertEqual(walk(work('finance-payroll/v1'), row('combine_review'))[0], 'combine')
        self.assertEqual(walk(work('finance-payroll/v1'), row('match'))[0], 'match')
        # the match is the preparer's until they send it, then the reviewer's
        self.assertEqual(walk(work('finance-payroll/v1'), row('match_review'))[0], 'match')
        self.assertEqual(walk(work('finance-payroll/v1'), row('match_review', match=True))[0], 'match_review')
        self.assertEqual(walk(work('finance-payroll/v1'), row('aggregate_review'))[0], 'totals_review')
        self.assertEqual(walk(work('finance-payroll/v1'), row('publish'))[0], 'publish')
        self.assertEqual(walk(work('finance-payroll/v1'), row('receipt'))[0], 'bu_costs')
        self.assertEqual(walk(work('finance-payroll/v1'), row('complete', bu_costs=True))[0], 'other_costs')
        self.assertEqual(walk(work('finance-payroll/v1'), row('complete', bu_costs=True, other_costs=True))[0], 'other_costs')   # not yet verified
        self.assertIsNone(walk(work('finance-payroll/v1', status='verified'), row('complete', bu_costs=True, other_costs=True))[0])
        # the engine's own stage still reads when the row has no station stage
        self.assertEqual(walk(work('finance-payroll/v1'), {'payroll': {'stage': 'aggregate_review'}})[0], 'totals_review')
        self.assertEqual(walk(work('finance-payroll/v1'), {'payroll': {'recipient_only': True}})[0], 'combine')

    def test_invoice(self):
        """14 Dec 2026 (F01 boards): three stations; the factory's ten steps run behind Prepare (tests/test_invoice_stations walks
        them from real records)."""
        task = lambda kind, status='open': SimpleNamespace(kind=kind, status=status)
        w = work('pmo-finance/v1')
        w.invoice_id = None
        current, rows = walk(w, {'tasks': [], 'jobs': []})
        self.assertEqual((current, rows), ('prepare', {'prepare': 'current', 'send': 'todo', 'paid': 'todo'}))
        self.assertEqual(ls.invoice_step(w, {'tasks': [], 'jobs': []}).key, 'evidence')
        w = work('pmo-finance/v1', investigated=True)
        w.invoice_id = None
        self.assertEqual(ls.invoice_step(w, {'tasks': [task('factory_information')], 'jobs': []}).key, 'supply')
        self.assertEqual(ls.invoice_step(w, {'tasks': [task('factory_information', 'completed')], 'jobs': []}).key, 'match')
        self.assertEqual(ls.invoice_step(w, {'tasks': [], 'jobs': []}).key, 'match')


class MinutesAudience(TestCase):
    """9 Dec 2026: minutes for the client keep their review and publish steps on the path; the audience is the one chosen at the start."""
    panel = {'native': {'stage': 'confirmation'}, 'document': None, 'confirmation': None, 'extraction': object(), 'jobs': []}

    def minutes(self, audience):
        import json
        w = work('pmo-minutes/v1')
        w.source_head = SimpleNamespace(body=json.dumps({'audience': audience}))
        return walk(w, {'minutes': self.panel})

    def test_client_minutes_have_a_review_and_a_publish_step(self):
        current, rows = self.minutes('client')
        self.assertEqual((current, rows['review'], rows['send']), ('actions', 'todo', 'todo'))

    def test_internal_minutes_skip_them(self):
        _, rows = self.minutes('internal')
        self.assertEqual((rows['review'], rows['send']), ('skipped', 'skipped'))

    def test_the_five_stations_are_the_boards(self):
        _, rows = self.minutes('client')
        self.assertEqual(list(rows), ['meeting', 'actions', 'draft', 'review', 'send'])

    def test_the_draft_is_the_pms_station_until_it_is_sent_for_review(self):
        import json
        w = work('pmo-minutes/v1')
        w.source_head = SimpleNamespace(body=json.dumps({'audience': 'client'}))
        panel = {**self.panel, 'native': {'stage': 'publication', 'review_request_needed': True}, 'confirmation': object(), 'can_request_review': True}
        current, rows = walk(w, {'minutes': panel})
        self.assertEqual((current, rows['draft'], rows['review']), ('draft', 'current', 'todo'))
        mine, _ = steps(w, {'minutes': panel}, panels=['minutes'])
        _, other = steps(w, {'minutes': {**panel, 'can_request_review': False}}, panels=['minutes'])
        self.assertEqual((mine['text'], mine['target'], mine['for_you']), ('Send the draft minutes to the PMO Lead for review.', 'minutes', True))
        self.assertEqual(other['text'], 'Waiting for the project’s PM to send the minutes for review.')
        # once it is with the PMO Lead the draft is done and the review is the current station
        sent = {**panel, 'native': {'stage': 'publication', 'review_request_needed': False}}
        self.assertEqual(walk(w, {'minutes': sent})[0], 'review')

    def test_where_sending_is_not_set_up_the_pm_sees_the_record_step(self):
        w = work('pmo-minutes/v1')
        import json
        w.source_head = SimpleNamespace(body=json.dumps({'audience': 'client'}))
        panel = {**self.panel, 'native': {'stage': 'publication'}, 'confirmation': object(), 'record_mode': True, 'can_record_sent': True}
        self.assertEqual(walk(w, {'minutes': panel})[0], 'review')
        approved = Version('approve')
        approved.audience = 'client'
        panel['document'] = SimpleNamespace(version=approved)
        self.assertEqual(walk(w, {'minutes': panel})[0], 'send')
        mine, _ = steps(w, {'minutes': panel}, panels=['minutes'])
        _, other = steps(w, {'minutes': {**panel, 'can_record_sent': False}}, panels=['minutes'])
        self.assertEqual((mine['text'], mine['target']), ('Send the approved minutes, then record who they went to.', 'minutes'))
        self.assertEqual(other['text'], 'Waiting for the project’s PM to record that the minutes were sent.')

"""10 Dec 2026 (L05): Tola's phases from Costing's modules and team days by role, the rule's fallback, and where each billing stage sits."""
import os
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.agents import plan_writer
from apps.pmo import billing_suggestion, plan_split


def role(name, people, each):
    return {'role_key': name.lower().replace(' ', '_'), 'role': name, 'people': people, 'days_each': str(each), 'total_days': str(people * each), 'reason': ''}


ROLES = [role('PM/BA', 1, 30), role('UI/UX', 1, 30), role('Senior Developer', 1, 50), role('Developer', 2, 30), role('QA Tester', 1, 25),
         role('Infrastructure Engineer', 1, 15), role('Security Engineer', 1, 15)]
ESTIMATES = {'roles': ROLES, 'milestones': [{'name': 'Designs approved', 'start_week': 1, 'end_week': 2}, {'name': 'Pilot live', 'start_week': 9, 'end_week': 9}, {'name': 'Rollout', 'start_week': 10, 'end_week': 12}]}
SCOPE = {'modules': [{'title': 'Driver app', 'description': 'Trips and proof of delivery'}, {'title': 'Payment integration', 'description': 'Card gateway'}]}
STAGES = [{'name': 'Contract signed', 'percent': '30', 'trigger': 'SOW signed'}, {'name': 'Pilot live', 'percent': '40', 'trigger': 'Pilot live'},
          {'name': 'Full rollout', 'percent': '30', 'trigger': 'Go-live / Full rollout'}]


def split(estimates=ESTIMATES, scope=SCOPE, stages=STAGES):
    return plan_split.split(estimates, scope, stages, estimates['milestones'])


class SplitTests(SimpleTestCase):
    def test_phases_by_role_with_weeks_from_team_days_and_a_reason_with_the_numbers(self):
        phases = split()
        self.assertEqual([(p['phase'], p['milestone'], p['weeks']) for p in phases], [
            ('Design and setup', 'Designs approved', 2), ('Core build', 'Core build complete', 4), ('Integrations', 'Integrations working', 2),
            ('UAT', 'UAT passed', 2), ('Pilot', 'Pilot live', 1), ('Rollout', 'Full rollout', 1)])
        self.assertEqual(sum(p['weeks'] for p in phases), 12)    # Costing's own length
        self.assertEqual([p['origin'] for p in phases], list(range(6)))
        self.assertIn('Developer and Senior Developer hold 110 of the 225 team days (49%), so Tola gave core build 4 weeks of the 12-week build.', phases[1]['why'])
        self.assertIn('PM/BA and UI/UX hold 60 of the 225 team days', phases[0]['why'])
        self.assertIn('No team days are tied to pilot, so Tola allows 1 week (PSL to confirm).', phases[4]['why'])

    def test_every_phase_has_the_keys_the_plan_stores(self):
        for p in split():
            self.assertEqual(set(p), {'origin', 'phase', 'milestone', 'weeks', 'stage', 'why'})

    def test_each_billing_stage_sits_on_the_phase_that_delivers_its_trigger(self):
        phases = split()
        self.assertEqual([p['stage'] for p in phases], [None, None, None, None, 1, 2])    # Pilot live on Pilot; go-live on the last phase
        self.assertIn('It carries “Pilot live”: Pilot live.', phases[4]['why'])
        stages = [{'name': 'Contract signed', 'percent': '30', 'trigger': 'SOW signed'}, {'name': 'UAT passed', 'percent': '30', 'trigger': 'UAT passed'},
                  {'name': 'Pilot live', 'percent': '20', 'trigger': 'Pilot live'}, {'name': 'Full rollout', 'percent': '20', 'trigger': 'Go-live / Full rollout'}]
        self.assertEqual([p['stage'] for p in split(stages=stages)], [None, None, None, 1, 2, 3])
        self.assertEqual(plan_split.problems(split(stages=stages), stages), [])

    def test_the_initial_payment_is_on_no_phase_and_the_split_matches_the_sow(self):
        self.assertEqual(plan_split.initial_index(STAGES), 0)
        self.assertEqual(plan_split.problems(split(), STAGES), [])

    def test_without_an_integration_module_infrastructure_and_security_join_design_and_setup(self):
        phases = split(scope={'modules': [{'title': 'Driver app', 'description': 'Trips'}]})
        self.assertEqual([p['phase'] for p in phases], ['Design and setup', 'Core build', 'UAT', 'Pilot', 'Rollout'])
        self.assertIn('Infrastructure Engineer', phases[0]['why'])

    def test_without_qa_days_uat_is_a_fixed_week_and_without_a_pilot_there_is_no_pilot_phase(self):
        estimates = {**ESTIMATES, 'roles': [r for r in ROLES if r['role'] != 'QA Tester'], 'milestones': [{'name': 'Done', 'start_week': 1, 'end_week': 10}]}
        stages = [{'name': 'Contract signed', 'percent': '50', 'trigger': 'SOW signed'}, {'name': 'Full rollout', 'percent': '50', 'trigger': 'Go-live'}]
        phases = split(estimates, SCOPE, stages)
        self.assertEqual([p['phase'] for p in phases][-2:], ['UAT', 'Rollout'])
        self.assertNotIn('Pilot', [p['phase'] for p in phases])
        self.assertEqual(phases[-2]['weeks'], 1)
        self.assertIn('No team days are tied to uat', phases[-2]['why'])
        self.assertEqual(phases[-1]['stage'], 1)

    def test_a_longer_build_gives_every_team_phase_at_least_a_week_and_the_total_is_costings(self):
        for end in (7, 20, 40):
            estimates = {**ESTIMATES, 'milestones': [{'name': 'Pilot live', 'start_week': 1, 'end_week': end}]}
            phases = split(estimates)
            self.assertTrue(all(p['weeks'] >= 1 for p in phases))
            self.assertEqual(sum(p['weeks'] for p in phases), end)

    def test_a_very_short_build_still_sizes_phases_by_team_days_and_says_the_share_it_used(self):
        # 10 Dec live test: a 4-week build with developers holding 20 of 30 team days gave every phase 1 week while the reason said otherwise.
        estimates = {'roles': [role('Senior Developer', 1, 10), role('Developer', 1, 10), role('PM/BA', 1, 10)],
                     'milestones': [{'name': 'Go live', 'start_week': 1, 'end_week': 4}]}
        stages = [{'name': 'Contract signed', 'percent': '50', 'trigger': 'SOW signed'}, {'name': 'Full rollout', 'percent': '50', 'trigger': 'Go-live'}]
        phases = split(estimates, SCOPE, stages)
        weeks = {p['phase']: p['weeks'] for p in phases}
        self.assertGreater(weeks['Core build'], weeks['Design and setup'])
        self.assertGreaterEqual(weeks['Core build'], 2)
        self.assertEqual((weeks['UAT'], weeks['Rollout']), (1, 1))    # no team days: PSL to confirm
        build = next(p for p in phases if p['phase'] == 'Core build')
        self.assertIn('hold 20 of the 30 team days (67%), so Tola gave core build', build['why'])
        self.assertIn(f'{build["weeks"]} weeks of the 4-week build', build['why'])

    def test_with_no_costing_milestones_the_length_comes_from_the_longest_role(self):
        estimates = {'roles': [role('Developer', 1, 50)], 'milestones': []}
        phases = split(estimates, None, [])
        self.assertEqual(sum(p['weeks'] for p in phases), 10)    # 50 days at the assumed 5-day week

    def test_no_team_days_is_refused_not_guessed(self):
        with self.assertRaises(ValidationError):
            split({'roles': [], 'milestones': []})


class PlacementTests(SimpleTestCase):
    def plan(self, *stages):
        return [{'origin': i, 'phase': f'P{i}', 'milestone': f'M{i}', 'weeks': 1, 'stage': s, 'why': ''} for i, s in enumerate(stages)]

    def test_every_trigger_family_goes_to_its_phase(self):
        cases = {'UAT passed': 'uat', 'uat sign-off': 'uat', 'User acceptance testing': 'uat', 'Before UAT': 'uat', 'Pilot live': 'pilot', 'At the pilot': 'pilot',
                 'Go-live': 'last', 'go live': 'last', 'Full rollout': 'last', 'Go-live / Full rollout': 'last', 'Project completion': 'last', 'SOW signed': 'initial',
                 'Contract signed': 'initial', 'On signing': 'initial', 'Upfront': 'initial', 'Before commencement': None, '': None, 'Something else': None}
        for trigger, kind in cases.items():
            with self.subTest(trigger):
                self.assertEqual(plan_split.kind_of(trigger), kind)

    def test_a_stage_on_no_milestone_is_refused_naming_the_stage(self):
        found = plan_split.problems(self.plan(None, None, None), STAGES)
        self.assertEqual(len(found), 2)
        self.assertIn('The billing stage “Pilot live” is not on any milestone.', found[0])
        self.assertIn('Go-live / Full rollout', found[1])

    def test_a_stage_on_two_milestones_is_refused(self):
        found = plan_split.problems(self.plan(1, 1, 2), STAGES)
        self.assertEqual(found, ['The billing stage “Pilot live” is on two milestones (M0 and M1). Keep it on one.'])

    def test_the_stage_due_at_signing_cannot_sit_on_a_milestone(self):
        found = plan_split.problems(self.plan(0, 1, 2), STAGES)
        self.assertEqual(found, ['“Contract signed” is due when the SOW is signed; it does not sit on a milestone.'])

    def test_a_stage_that_is_not_one_of_costings_is_refused(self):
        for bad in (3, -1, '1', True, 1.0):
            with self.subTest(repr(bad)):
                self.assertTrue(plan_split.problems(self.plan(bad, 1, 2), STAGES))

    def test_stages_that_do_not_add_up_to_the_sow_are_refused_and_no_stages_cannot_match(self):
        short = [{**s, 'percent': '20'} if s['name'] == 'Full rollout' else s for s in STAGES]
        self.assertIn('Costing’s billing stages add up to 90%, not 100% of the SOW.', plan_split.problems(self.plan(None, 1, 2), short))
        self.assertTrue(plan_split.problems(self.plan(None), []))
        with self.assertRaises(ValidationError):
            plan_split.check(self.plan(None, None, None), STAGES)
        plan_split.check(self.plan(None, 1, 2), STAGES)


class SuggestedStagesTests(SimpleTestCase):
    def suggest(self, estimates, scope=None):
        with mock.patch.object(billing_suggestion.stations, 'current_estimates', return_value=mock.Mock(payload=estimates)), \
                mock.patch.object(billing_suggestion.stations, 'current_scope', return_value=mock.Mock(payload=scope) if scope else None):
            return billing_suggestion.suggest(object())

    def test_a_pilot_project_gets_signing_uat_pilot_and_go_live_with_no_shares(self):
        rows = self.suggest(ESTIMATES, SCOPE)
        self.assertEqual([(r['name'], r['trigger']) for r in rows], [('Contract signed', 'SOW signed'), ('UAT passed', 'UAT passed'), ('Pilot live', 'Pilot live'), ('Full rollout', 'Go-live / Full rollout')])
        self.assertEqual({r['percent'] for r in rows}, {''})    # never an invented share: PSL to confirm

    def test_a_project_without_a_pilot_gets_three_stages_and_none_without_an_estimate(self):
        rows = self.suggest({'roles': [role('Developer', 1, 20)], 'milestones': [{'name': 'Build', 'start_week': 1, 'end_week': 4}]})
        self.assertEqual([r['name'] for r in rows], ['Contract signed', 'UAT passed', 'Full rollout'])
        with mock.patch.object(billing_suggestion.stations, 'current_estimates', return_value=None):
            self.assertEqual(billing_suggestion.suggest(object()), [])

    def test_every_suggested_trigger_is_placed_by_the_planning_rule(self):
        stages = [{**r, 'percent': '25'} for r in self.suggest(ESTIMATES, SCOPE)]
        self.assertEqual([plan_split.kind_of(s['trigger']) for s in stages], ['initial', 'uat', 'pilot', 'last'])
        self.assertEqual(plan_split.problems(split(stages=stages), stages), [])


class ModelDraftTests(SimpleTestCase):
    def test_no_model_configured_means_the_rule_stands(self):
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': ''}):
            self.assertIsNone(plan_writer.propose(object(), split()))

    def test_shaped_keeps_a_usable_split_and_refuses_prices_and_bad_shapes(self):
        good = {'phases': [{'phase': 'Design', 'milestone': 'Designs approved', 'weeks': 3, 'why': 'UI/UX holds 30 of the 225 team days.'}]}
        self.assertEqual(plan_writer.shaped(good), [{'origin': 0, 'phase': 'Design', 'milestone': 'Designs approved', 'weeks': 3, 'stage': None, 'why': 'UI/UX holds 30 of the 225 team days.'}])
        for label, bad in {'a price': {'phases': [{**good['phases'][0], 'why': 'It costs ₦5,000,000.'}]}, 'a percentage': {'phases': [{**good['phases'][0], 'why': '30% of the price'}]},
                           'weeks text': {'phases': [{**good['phases'][0], 'weeks': '3'}]}, 'weeks zero': {'phases': [{**good['phases'][0], 'weeks': 0}]},
                           'no reason': {'phases': [{**good['phases'][0], 'why': ''}]}, 'a year and a day': {'phases': [{**good['phases'][0], 'weeks': 53}]},
                           'not a list': {'phases': 'x'}, 'not an object': ['x'], 'empty': {'phases': []}}.items():
            with self.subTest(label):
                self.assertEqual(plan_writer.shaped(bad), [])

    def test_the_model_split_gets_its_billing_stages_placed_by_the_same_rule(self):
        estimates = mock.Mock(payload=ESTIMATES)
        answer = {'phases': [{'phase': 'Build', 'milestone': 'Build done', 'weeks': 6, 'why': 'Developers hold 110 of 225 team days.'},
                             {'phase': 'Pilot', 'milestone': 'Pilot live', 'weeks': 2, 'why': 'A short pilot.'}, {'phase': 'Rollout', 'milestone': 'Full rollout', 'weeks': 2, 'why': 'Last.'}]}
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), mock.patch.object(plan_writer.stations, 'current_estimates', return_value=estimates), \
                mock.patch.object(plan_writer.stations, 'current_scope', return_value=None), mock.patch('apps.pmo.planning_revision.costing_stages', return_value=STAGES), \
                mock.patch.object(plan_writer.openrouter, 'completion', return_value=answer):
            phases = plan_writer.propose(mock.Mock(title='Fleet'), split())
        self.assertEqual([p['stage'] for p in phases], [None, 1, 2])

    def test_a_model_that_fails_leaves_the_rule(self):
        with mock.patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), mock.patch.object(plan_writer.stations, 'current_estimates', return_value=mock.Mock(payload=ESTIMATES)), \
                mock.patch.object(plan_writer.stations, 'current_scope', return_value=None), mock.patch('apps.pmo.planning_revision.costing_stages', return_value=STAGES), \
                mock.patch.object(plan_writer.openrouter, 'completion', side_effect=OSError('down')):
            self.assertIsNone(plan_writer.propose(mock.Mock(title='Fleet'), split()))

"""Reading a Finance report asks for each rule once (P120: Connected books took over 30 seconds on the live books and never opened)."""
from collections import Counter
from unittest.mock import patch

from apps.core.read_observation import is_observing
from apps.finance import asset_books, report_gaps
from apps.policy import services as policy

from . import test_finance_report_gaps as gaps


class ReadsOnce(gaps.GapCase):
    RULE = 'F01.verification_rules'

    def setUp(self):
        super().setUp()
        self.asked, self.observing = Counter(), []
        real = policy._resolve

        def counted(component, case, *args, **kwargs):
            self.asked[component] += 1
            return real(component, case, *args, **kwargs)
        self.enterContext(patch.object(policy, '_resolve', side_effect=counted))

        def reviewed(case, period):
            """Stands in for checking a finished line again, which asks for the same rule several times."""
            self.observing.append(is_observing())
            for _ in range(3):
                policy.resolve(self.RULE, case)
        self.enterContext(patch.object(asset_books, 'reviewed', side_effect=reviewed))

    def get(self, url):
        self.asked.clear()
        self.observing.clear()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content[:300])
        self.assertTrue(self.observing and all(self.observing))
        self.assertEqual(self.asked[self.RULE], 1)
        return response.json()

    def test_connected_books_and_the_report_ask_once(self):
        self.read_books()
        row = self.draft('accounts')
        self.client.force_login(self.lead)
        self.assertIn('books', self.get(self.url('accounts', self.period)))
        self.assertEqual(self.get(f"{self.base}/edition/{row['id']}")['id'], row['id'])

    def test_the_finished_lines_are_one_read_even_while_a_draft_is_made(self):
        self.read_books()
        self.asked.clear()
        report_gaps.lines_in(self.case, self.period)
        self.assertEqual((self.observing, self.asked[self.RULE]), ([True], 1))
        self.assertFalse(is_observing())   # nothing is remembered after it
        report_gaps.lines_in(self.case, self.period)
        self.assertEqual(self.asked[self.RULE], 2)

"""Finance's internal sentences are said plainly where they leave the server (29 Dec 2026); the stored text stays as it is."""
from django.test import SimpleTestCase

from apps.core.factory_api import plain_words

BANNED = r'(?i)\b(native|exact|configured|digest|evidence|binding|readiness)\b'


class FinancePlainWordsTests(SimpleTestCase):
    def test_every_listed_sentence_is_plain(self):
        said = [*plain_words.SAID.values(), *(said for _, said in plain_words.STARTS), plain_words.UNKNOWN, plain_words.UNKNOWN_STATUS]
        for words in said:
            self.assertNotRegex(words, BANNED)
            self.assertEqual(plain_words.plain('finance-forecast/v1', words), words)

    def test_known_prefixed_and_unknown_sentences(self):
        said = lambda text: plain_words.plain('finance-forecast/v1', text)
        self.assertEqual(said('Required forecast evidence missing or stale: bank_statement'),
                         'Some records the forecast needs are missing or too old, so they have to be read again.')
        self.assertEqual(said('Await native readiness and exact human forecast review: '), 'Waiting for the forecast review.')
        self.assertEqual(said('Await native readiness and exact human forecast review: Configured policy holds this incomplete forecast'),
                         'Waiting for the forecast review. PSL’s rules hold this forecast until what is missing is in.')
        for raw in ('Exact current native source and ready schedule required', 'STALE_VERSION: native PPE sources changed',
                    'Current Finance rule review missing: D06.account_bu_maps', "['Some thing']", 'forecast_review'):
            self.assertEqual(said(raw), plain_words.UNKNOWN, raw)
        self.assertEqual(said('A matched actual was reversed. Undo the match first.'), 'A matched actual was reversed. Undo the match first.')
        self.assertEqual(plain_words.plain('finance-ppe/v1', 'owner_needed', plain_words.UNKNOWN_STATUS), 'Owner needed')
        self.assertEqual(said(''), '')

    def test_the_payroll_step_that_asks_for_the_staff_list_keeps_its_action(self):
        self.assertEqual(plain_words.plain('finance-payroll/v1', 'Select the exact minimal HR snapshot and record your native HR receipt'),
                         'Choose the staff list and confirm you received it.')

    def test_other_lines_are_left_as_they_are(self):
        self.assertEqual(plain_words.plain('pmo-closure/v1', 'Closure evidence needed'), 'Closure evidence needed')

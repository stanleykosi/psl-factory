"""The model's arithmetic tool accepts only bounded decimal expressions."""
from decimal import localcontext
import json

from django.test import SimpleTestCase

from apps.agents.chat_calculator import SCHEMA, calculate


class CalculatorTests(SimpleTestCase):
    def test_contract_and_arithmetic(self):
        self.assertEqual(SCHEMA['type'], 'function')
        self.assertEqual(SCHEMA['function']['name'], 'calculate')
        parameters = SCHEMA['function']['parameters']
        self.assertFalse(parameters['additionalProperties'])
        self.assertEqual(parameters['required'], ['formula'])
        for formula, result in [
                ('(120 - 100) / 100 * 100', '20'), ('0.1 + 0.2', '0.3'),
                ('-(-20 + .5) * 2', '39'), ('6 - 12 / 2 / 3', '4'),
                ('10 - 3 - 2', '5'), ('1 / 3 * 3', '1'), ('5 + -2 * +3', '-1'),
                ('9007199254740993.05 - 9007199254740993', '0.05')]:
            with self.subTest(formula=formula):
                payload = calculate(formula=' ' + formula + ' ')
                self.assertEqual(json.loads(json.dumps(payload)),
                                 {'result': result, 'formula': formula, 'rounded': False})

    def test_rounding_is_explicit_and_independent_of_caller_precision(self):
        with localcontext() as context:
            context.prec = 3
            result = calculate(formula='2 / 3')
            self.assertEqual(result['result'], '0.' + '6' * 49 + '7')
            self.assertIs(result['rounded'], True)
            self.assertEqual(context.prec, 3)

    def test_malformed_or_unsupported_arguments(self):
        for payload in [{}, {'formula': '1', 'currency': 'NGN'}, {'formula': 1}, {'formula': None},
                        {'formula': ['1']}, {'formula': True}, {'expression': '1+1'}]:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                calculate(**payload)
        for bad in ('', ' ', '()', '(1', '1)', '2 +', '--1', '1 2', '1(2)', '1..2', '2 ** 3', '5 // 2',
                    '1/0', '1 / (2 - 2)', '20%', '1,000', '₦5', '1e9', 'NaN', 'Infinity', 'sum(2)',
                    '1;2', '1_000', 'a.b', '[1]', '1\x00', '１+２'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                calculate(formula=bad)

    def test_size_limits(self):
        for bad in (' ' * 512 + '1', '1' * 37, '(' * 13 + '1' + ')' * 13,
                    '+'.join(['1'] * 65), '*'.join(['9' * 36] * 3), '1/' + '/'.join(['9' * 36] * 3)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                calculate(formula=bad)
        self.assertEqual(calculate(formula='+'.join(['1'] * 64))['result'], '64')
        self.assertEqual(calculate(formula='(' * 12 + '1' + ')' * 12)['result'], '1')

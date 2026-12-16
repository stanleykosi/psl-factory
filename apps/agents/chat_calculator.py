"""Evaluate a small, bounded arithmetic grammar. No names, calls or implicit conversions."""
from decimal import Context, Decimal, Inexact, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
import re


SCHEMA = {
    'type': 'function',
    'function': {
        'name': 'calculate',
        'description': (
            'Calculate using verified figures of compatible units. Never substitute zero for missing data. '
            'Use ordinary decimal numbers, + - * / and parentheses. For a percentage use (part / total) * 100. '
            'The result is a decimal string with up to 50 significant digits. This does not post or approve anything.'
        ),
        'parameters': {
            'type': 'object',
            'properties': {
                'formula': {
                    'type': 'string',
                    'description': 'Up to 512 characters. No currency signs, commas, percent signs or exponents.',
                },
            },
            'required': ['formula'],
            'additionalProperties': False,
        },
    },
}

_TOKEN = re.compile(r'[0-9]+(?:\.[0-9]+)?|\.[0-9]+|[-+*/()]|[ \t\r\n]+')


def _tokens(formula):
    offset = 0
    tokens = []
    while offset < len(formula):
        match = _TOKEN.match(formula, offset)
        if not match:
            raise ValueError('Use only decimal numbers, + - * / and parentheses.')
        token = match[0]
        if not token.isspace():
            tokens.append(token)
            if len(tokens) > 127:
                raise ValueError('Split this calculation into shorter expressions.')
        offset = match.end()
    return tokens + ['']


class _Parser:
    def __init__(self, formula):
        self.tokens = iter(_tokens(formula))
        self.token = next(self.tokens)

    def take(self):
        current = self.token
        self.token = next(self.tokens)
        return current

    def atom(self, depth):
        sign = 1
        if self.token in ('+', '-'):
            sign = -1 if self.take() == '-' else 1
        if self.token == '(':
            if depth >= 12:
                raise ValueError('Use at most 12 levels of parentheses.')
            self.take()
            value = self.expression(depth + 1)
            if self.token != ')':
                raise ValueError('Expected a closing parenthesis.')
            self.take()
            return sign * value
        if not self.token or self.token in '+-*/)':
            raise ValueError('Expected a number or a parenthesised expression.')
        literal = self.take()
        if len(literal.replace('.', '')) > 36:
            raise ValueError('Use at most 36 digits in each number.')
        return sign * Fraction(Decimal(literal))

    def product(self, depth):
        value = self.atom(depth)
        while self.token in ('*', '/'):
            operation = self.take()
            operand = self.atom(depth)
            if operation == '/' and not operand:
                raise ValueError('Cannot divide by zero.')
            value = value * operand if operation == '*' else value / operand
        return value

    def expression(self, depth=0):
        value = self.product(depth)
        while self.token in ('+', '-'):
            operation = self.take()
            operand = self.product(depth)
            value = value + operand if operation == '+' else value - operand
        return value


def calculate(*, formula=None, **extra):
    if extra or not isinstance(formula, str) or not 1 <= len(formula) <= 512:
        raise ValueError('Supply one formula of 1 to 512 characters.')
    parser = _Parser(formula)
    exact = parser.expression()
    if parser.token:
        raise ValueError('Unexpected number or symbol after the expression.')
    # Fractions keep intermediate results exact, even for (1 / 3) * 3.
    with localcontext(Context(prec=50, rounding=ROUND_HALF_EVEN)) as context:
        result = Decimal(exact.numerator) / Decimal(exact.denominator)
        if abs(result.adjusted()) > 100:
            raise ValueError('The result is outside the supported range.')
        return {'formula': formula.strip(), 'result': format(result, 'f'), 'rounded': context.flags[Inexact]}

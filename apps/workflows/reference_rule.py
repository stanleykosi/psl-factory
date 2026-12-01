"""The work reference rule shared by the Finance lines that bound it."""
import re

PATTERN = r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}'
MESSAGE = 'Use letters, numbers, dot, dash, colon or underscore, no spaces. Start with a letter or number, at most 100 characters.'


def valid(reference):
    return isinstance(reference, str) and re.fullmatch(PATTERN, reference) is not None

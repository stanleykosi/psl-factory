"""What every work page read owes: the same JSON as an unremembered read, no row locks, and access asked again on the next request."""
from contextlib import nullcontext
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.identity.models import Grant
from apps.identity.team_models import StaffMembership


def same_read(test, url):
    """The read with nothing remembered and as it is served: identical answers. Returns the answer and the served read's queries."""
    with patch('apps.core.read_observation.observation_scope', nullcontext):
        plain = test.client.get(url)
    with CaptureQueriesContext(connection) as queries:
        served = test.client.get(url)
    test.assertEqual(served.status_code, 200, served.content[:500])
    answers = [plain.json(), served.json()]
    for answer in answers:
        answer.pop('as_of', None)   # tracking's own clock
    test.assertEqual(*answers)
    sql = [q['sql'] for q in queries]
    test.assertEqual([q for q in sql if "FOR UPDATE" in q], [])
    return answers[1], len(sql)


def refused_once_removed(test, actor, case, *urls):
    """Every grant and staff role on the case ends between two requests: the next one is refused."""
    Grant.objects.filter(user=actor, case=case).update(active=False)
    StaffMembership.objects.filter(user=actor).update(active=False)
    for url in urls:
        answer = test.client.get(url)
        test.assertIn(answer.status_code, (403, 404), (url, answer.content[:300]))

"""A remembered My work row hands back the caller's own work instance.

The row cache (#195) stores presentation() output for a minute. The work counts read the row with a plain work
instance; the queue then reads it with one carrying queue annotations (assistant_agent, has_attempt,
last_verification_at). The queue must get its own instance back, not the remembered one."""
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.workflows import factory_views


def empty(*_args, **_kwargs):
    return mock.MagicMock(**{'order_by.return_value.values_list.return_value': []})


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'row-cache-test'}})
class ListedRowCacheTests(SimpleTestCase):
    def test_remembered_row_carries_the_callers_work(self):
        cache.clear()
        actor = SimpleNamespace(pk=7)
        fields = dict(pk=3, definition='pmo-minutes/v1', revision=2, updated_at=None,
                      case_id=18, case=SimpleNamespace(revision=17), status='waiting')
        plain = SimpleNamespace(**fields)
        annotated = SimpleNamespace(**fields, assistant_agent='tola')
        with mock.patch('apps.identity.models.Grant.objects.filter', side_effect=empty), \
                mock.patch('apps.identity.models.StaffMembership.objects.filter', side_effect=empty), \
                mock.patch.object(factory_views, 'presentation', side_effect=lambda _a, work, **kw: {'work': work, 'state': 'Waiting'}) as built:
            first = factory_views.listed_presentation(actor, plain)
            second = factory_views.listed_presentation(actor, annotated)
        self.assertEqual(built.call_count, 1)
        self.assertIs(first['work'], plain)
        self.assertIs(second['work'], annotated)
        self.assertEqual(second['work'].assistant_agent, 'tola')
        self.assertEqual(second['state'], 'Waiting')

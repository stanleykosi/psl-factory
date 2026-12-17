"""Preserve actual signing time from the staff API through native validation."""
from datetime import datetime, timezone
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.core.factory_api.delivery import _filled_signer
from apps.pmo.go_live_attestations import instant


class GoLiveSignerTests(SimpleTestCase):
    def test_recorded_time_keeps_seconds_and_offset_instead_of_using_entry_time(self):
        supplied = '2026-11-18T06:05:26+01:00'
        recorded = _filled_signer(
            None, 'Client', SimpleNamespace(pk=12, version=3),
            {'signed_at': supplied, 'signer_reference': 'Sample signer'},
            datetime(2026, 11, 19, tzinfo=timezone.utc),
        )
        self.assertEqual(recorded['signed_at'], supplied)
        self.assertEqual(instant(recorded['signed_at']), datetime(2026, 11, 18, 5, 5, 26, tzinfo=timezone.utc))
        with self.assertRaises(ValidationError):
            instant('2026-11-18T06:05:26')

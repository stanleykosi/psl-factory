"""Keep the accepted staff journeys in sync with the committed API, in both directions."""
import json
from pathlib import Path
from unittest import TestCase

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
# Exact pairs only. Each exception needs a reason and must still exist and be unmapped.
SERVICE_ONLY = {
    "GET /api/v1/integrations/quickbooks/callback": "Intuit OAuth redirect target, consumed by the integration.",
}


class ScreenMapCoverageTests(TestCase):
    def test_all_staff_operations_are_mapped(self):
        spec = json.loads((CONTRACTS / "psl-factory.openapi.json").read_text(encoding="utf-8"))
        mapping = json.loads((CONTRACTS / "factory-api-screen-map.json").read_text(encoding="utf-8"))
        operations = {f"{method.upper()} {path}" for path, item in spec["paths"].items()
                      for method in item if method in METHODS}
        mapped = set()
        for name, screen in mapping["screens"].items():
            self.assertTrue(screen["frontend"], name)
            for label in screen["json"]:
                method, path = label.split(" ", 1)
                mapped.add(f"{method} {mapping['api_prefix']}{path}")
        self.assertTrue(operations)
        self.assertFalse(mapped - operations, sorted(mapped - operations))
        self.assertSetEqual(operations - mapped, set(SERVICE_ONLY))

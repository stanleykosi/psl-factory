"""Seed with previous-release services and compare conserved fields after the upgrade."""
import json
import os
from pathlib import Path
import sys

if os.environ.get("PGDATABASE") != "test_upgrade" or os.environ.get("PSL_ENV") != "development":
    raise RuntimeError("Requires the isolated upgrade database")

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django

django.setup()
from apps.core.models import Case
from apps.finance.models import BillingCoverage, Invoice, InvoiceJob
from apps.identity.models import Grant
from apps.identity.team_models import StaffMembership


def seed():
    from apps.finance import invoices
    from tests.helpers import admit_department, rev
    from tests.obligation_helpers import approve_identified
    from tests.settlement_helpers import draft, fixture

    actor, case, _, preparation, evidence = fixture()
    invoice = draft(actor, case, preparation)
    approve_identified(actor, case, invoice, evidence)
    invoices.reserve(actor, case.pk, invoice.pk, "issue", "Finance", rev(case))
    admit_department(actor, case, "pmo-lead")


def snapshot():
    rows = {}
    for model, fields in (
        (Case, "id tenant title synthetic"),
        (Grant, "id case_id user_id action active"),
        (StaffMembership, "id case_id user_id team_id role mode active"),
        (BillingCoverage, "id case_id customer reference"),
        (Invoice, "id case_id reference amount currency sha256"),
        (InvoiceJob, "id invoice_id operation_key status attempts"),
    ):
        records = list(model.objects.order_by("pk").values(*fields.split()))
        if not records:
            raise RuntimeError(f"Missing upgrade evidence for {model.__name__}")
        rows[model.__name__] = records
    return json.dumps(rows, sort_keys=True, default=str)


baseline = Path(os.environ["RUNNER_TEMP"]) / "upgrade-data.json"
if sys.argv[1] == "seed":
    seed()
    baseline.write_text(snapshot(), encoding="utf-8")
elif sys.argv[1] != "verify" or baseline.read_text(encoding="utf-8") != snapshot():
    raise RuntimeError("Upgrade changed protected records. Review the data migration and conservation checks.")

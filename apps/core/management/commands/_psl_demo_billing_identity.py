"""Synthetic demo data (D-216): Lagoon's legal billing details, so its invoice document names the client (psl-demo only).

Lagoon Health's billing coverage carries no saved billing identity, so the invoice document shows the bill-to address as
"—". This step saves one for Lagoon's coverage customer, as DEMO values (not a real client's legal details), through the
same service the `/clients/{case}/billing-identities` endpoint uses. Repeatable: saving identical details again returns
the record already there, so a second run adds nothing. `_psl_demo_complete.complete` calls `billing_identity`.
"""
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core import client_billing_identity as identity
from apps.core.models import Case, ClientBillingIdentityRevision
from apps.finance.client_billing import current_coverages

from ._psl_demo_complete import TENANT, admin

LABEL = 'Synthetic demo data (D-216)'
LAGOON = 'Lagoon Health · patient app'
LEGAL_NAME = 'Lagoon Health Limited'
ADDRESS = '12 Adeola Odeku Street, Victoria Island, Lagos'


def billing_identity(log):
    case = Case.objects.filter(tenant=TENANT, synthetic=True, kind='project', title=LAGOON).first()
    coverage = current_coverages(case).order_by('customer', 'reference', 'pk').first() if case else None
    if coverage is None:
        return
    if ClientBillingIdentityRevision.objects.filter(case=case, customer_ref=coverage.customer).exists():
        log('Lagoon billing identity: already saved')
        return
    try:
        identity.save(admin(), case, {
            'revision': case.revision, 'coverage': coverage, 'evidence': coverage.evidence,
            'legal_name': LEGAL_NAME, 'billing_address': ADDRESS, 'tax_reference': '',
        })
    except (PermissionDenied, ValidationError) as error:
        log(f'Lagoon billing identity: not saved ({error})')
        return
    log(f'Lagoon billing identity saved ({LABEL})')

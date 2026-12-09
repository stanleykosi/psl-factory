"""The one reference a project carries: the bid reference it was born with."""
import re

from .rfp_models import RFPCase


def project_reference(case, limit=100):
    """The bid reference, cleaned to letters, numbers and . _ : -, else a short code from the project id."""
    rfp = RFPCase.objects.filter(case=case).values_list('reference', flat=True).first()
    text = re.sub(r'[^A-Za-z0-9_.:-]+', '-', (rfp or '').strip()).strip('-_.:')
    return (text or f'PRJ-{case.pk.hex[:8].upper()}')[:limit]

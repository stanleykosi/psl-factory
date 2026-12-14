"""Join the Finance review cleanup and Lead cash authority histories.

The review cleanup updates workflow rows. The receipt branch replaces
PostgreSQL permission functions. Both can already be applied independently.
"""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('workflows', '0137_stop_finance_hidden_reviews'),
        ('workflows', '0138_finance_lead_receipts'),
    ]
    operations = []

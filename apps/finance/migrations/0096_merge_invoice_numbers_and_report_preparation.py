"""Join the independent invoice-number and report-preparation tables."""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('finance', '0095_invoice_numbers'),
        ('finance', '0095_report_preparation'),
    ]
    operations = []

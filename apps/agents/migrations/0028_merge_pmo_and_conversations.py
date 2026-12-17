"""Join the two independent Railway histories without replaying either schema change."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('agents', '0026_pmo_document_check'),
        ('agents', '0027_conversation_organisation'),
    ]
    operations = []

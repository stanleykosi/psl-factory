from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0090_finance_document_history'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='invoicejob',
            index=models.Index(fields=['status', 'lease_until', 'id'], name='fin_invjob_queue_idx'),
        ),
    ]

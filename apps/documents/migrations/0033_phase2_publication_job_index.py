from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('documents', '0032_contacts_template_files'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='publicationjob',
            index=models.Index(fields=['status', 'lease_until', 'id'], name='doc_pubjob_queue_idx'),
        ),
    ]

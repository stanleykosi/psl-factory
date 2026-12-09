# Generated for D-238 (Line 15 PM-record-sent fallback, mirroring pmo.0097_sow_sent_record)

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('agents', '0025_specialist_reading_provenance'),
        ('core', '0009_phase2_audit_indexes'),
        ('documents', '0033_phase2_publication_job_index'),
        ('pmo', '0099_engagement_contact_award_letter'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='GoLiveSentRecord',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('sent_to', models.CharField(max_length=160)),
                ('how', models.CharField(choices=[('email', 'Email'), ('portal', 'Client portal'), ('by_hand', 'By hand'), ('whatsapp', 'WhatsApp'), ('other', 'Other')], max_length=20)),
                ('where', models.CharField(blank=True, max_length=300)),
                ('sent_on', models.DateField()),
                ('proof_sha256', models.CharField(blank=True, max_length=64)),
                ('operation_key', models.UUIDField(unique=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.case')),
                ('dossier', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='go_live_sent_records', to='pmo.deliverydossier')),
                ('proof', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='agents.caseupload')),
                ('version', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='go_live_sent', to='documents.version')),
            ],
            options={
                'abstract': False,
            },
        ),
    ]

"""Pin the lead's company reads, workbook guidance and selected schedules."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def key():
    return ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID'))


def home():
    return ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.case'))


class Migration(migrations.Migration):
    dependencies = [('finance', '0096_merge_invoice_numbers_and_report_preparation'),
                    migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name='ReportLedgerReading',
            fields=[
                key(), home(),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('period', models.CharField(max_length=7)),
                ('lane', models.CharField(max_length=16)),
                ('grant', models.CharField(max_length=64)),
                ('fingerprint', models.CharField(max_length=64)),
                ('payload', models.JSONField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'indexes': [models.Index(fields=['case', 'period', 'lane', '-id'], name='finance_period_reading')]},
        ),
        migrations.CreateModel(
            name='ReportLedgerSource',
            fields=[
                key(),
                ('batch', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT,
                                               related_name='ledger_source', to='finance.reportinput')),
                ('reading', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                              to='finance.reportledgerreading')),
                ('selection', models.JSONField()),
                ('reason', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name='ReportLedgerLayout',
            fields=[
                key(), home(),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, null=True,
                                             to=settings.AUTH_USER_MODEL)),
                ('company', models.CharField(max_length=64)),
                ('sha256', models.CharField(max_length=64)),
                ('rows', models.JSONField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'indexes': [models.Index(fields=['case', 'company', '-id'], name='finance_ledger_layout')]},
        ),
    ]

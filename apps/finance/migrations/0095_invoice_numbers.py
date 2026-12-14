import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0094_report_inputs'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='InvoiceNumber',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tenant', models.CharField(max_length=100)),
                ('synthetic', models.BooleanField()),
                ('year', models.PositiveIntegerField()),
                ('sequence', models.PositiveIntegerField()),
                ('number', models.CharField(max_length=40)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('issue', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='number', to='finance.invoiceissue')),
                ('replaces', models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='replaced_by', to='finance.invoicenumber')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('tenant', 'synthetic', 'number'), name='invoice_number_once'), models.UniqueConstraint(fields=('tenant', 'synthetic', 'year', 'sequence'), name='invoice_number_sequence_once')],
            },
        ),
        migrations.CreateModel(
            name='InvoiceSend',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('email', 'Sent by email from PSL Factory'), ('recorded', 'Sent by hand and recorded')], max_length=10)),
                ('how', models.CharField(choices=[('email', 'Email'), ('portal', 'Client portal'), ('by_hand', 'By hand'), ('whatsapp', 'WhatsApp'), ('courier', 'Courier'), ('other', 'Other')], max_length=10)),
                ('sent_to', models.CharField(max_length=160)),
                ('address', models.CharField(blank=True, max_length=300)),
                ('sent_on', models.DateField()),
                ('copy', models.BooleanField()),
                ('pdf_sha256', models.CharField(max_length=64)),
                ('status', models.CharField(choices=[('pending', 'Sending'), ('sent', 'Sent'), ('failed', 'Not sent'), ('unknown', 'Not known yet')], max_length=10)),
                ('receipt', models.CharField(blank=True, max_length=200)),
                ('error', models.CharField(blank=True, max_length=300)),
                ('operation_key', models.UUIDField(unique=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.case')),
                ('issue', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='sends', to='finance.invoiceissue')),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(models.Q(('how', 'email'), ('kind', 'email')), models.Q(('kind', 'recorded'), ('status', 'sent')), _connector='OR'), name='invoice_send_kind_status')],
            },
        ),
    ]

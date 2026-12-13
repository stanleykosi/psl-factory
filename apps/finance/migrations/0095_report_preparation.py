import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('finance','0094_report_inputs'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name='ReportPreparation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(max_length=20)),
                ('period', models.CharField(max_length=7)),
                ('state', models.CharField(max_length=16)),
                ('available', models.DateTimeField()),
                ('revision', models.PositiveIntegerField(default=1)),
                ('findings', models.JSONField(default=dict)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.case')),
                ('edition', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='finance.reportedition')),
            ],
            options={
                'indexes': [models.Index(fields=['state','available'], name='finance_preparation_due')],
                'constraints': [models.UniqueConstraint(fields=('case','period','kind'),name='finance_preparation_scope')],
            },
        ),
    ]

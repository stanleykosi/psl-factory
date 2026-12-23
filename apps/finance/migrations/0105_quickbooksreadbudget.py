from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('finance', '0104_business_units_psl_four')]
    operations = [
        migrations.CreateModel(
            name='QuickBooksReadBudget',
            fields=[
                ('company', models.CharField(max_length=128, primary_key=True, serialize=False)),
                ('window_start', models.DateTimeField()),
                ('requests', models.PositiveIntegerField(default=0)),
                ('blocked_until', models.DateTimeField(null=True)),
            ],
        ),
    ]

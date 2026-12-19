from django.db import migrations

SEED = [{'name': 'SaaS', 'line': 'pm-projects'}]
# The four units PSL's management accounts and BU sheet report (design engineer, 18 Dec 2026), as apps/finance/business_units.DEFAULT_UNITS.
FOUR = [{'name': 'BaaS', 'line': None}, {'name': 'IT Services', 'line': None}, {'name': 'SaaS', 'line': 'pm-projects'},
        {'name': 'Core Banking', 'line': None}]


def seed(apps, schema_editor):
    """A new version with the four units for each organisation whose only version is 0102's untouched seed (SaaS, no one set it). An
    organisation where an administrator saved its units keeps them."""
    Setting = apps.get_model('finance', 'BusinessUnitSetting')
    for tenant, synthetic in Setting.objects.order_by().values_list('tenant', 'synthetic').distinct():
        rows = list(Setting.objects.filter(tenant=tenant, synthetic=synthetic).order_by('version'))
        if len(rows) == 1 and rows[0].actor_id is None and rows[0].units == SEED:
            Setting.objects.create(tenant=tenant, synthetic=synthetic, version=rows[0].version + 1, units=FOUR)


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0103_month_hub_work'),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]

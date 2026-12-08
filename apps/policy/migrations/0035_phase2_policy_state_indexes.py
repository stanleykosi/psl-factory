from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('policy', '0034_organisation_rule_set'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='policystate',
            index=models.Index(fields=['configuration', '-id'], name='pol_state_cfg_id_idx'),
        ),
        migrations.AddIndex(
            model_name='policystate',
            index=models.Index(fields=['configuration', 'state', '-id'], name='pol_state_cfg_st_id_idx'),
        ),
    ]

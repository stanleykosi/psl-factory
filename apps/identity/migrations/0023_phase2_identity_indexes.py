from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('identity', '0022_admin_lead_invitations'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='grant',
            index=models.Index(fields=['user', 'active', 'action'], name='id_grant_user_act_act_idx'),
        ),
        migrations.AddIndex(
            model_name='staffaccountchange',
            index=models.Index(fields=['user', '-id'], name='id_staffacct_user_id_idx'),
        ),
    ]

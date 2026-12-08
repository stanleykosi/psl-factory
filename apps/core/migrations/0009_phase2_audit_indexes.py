from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_client_project_people'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='audit',
            index=models.Index(fields=['case', 'id'], name='core_audit_case_id_idx'),
        ),
        migrations.AddIndex(
            model_name='audit',
            index=models.Index(fields=['case', 'action', 'id'], name='core_audit_case_act_id_idx'),
        ),
        migrations.RunSQL(
            sql='CREATE INDEX IF NOT EXISTS core_audit_action_pat_idx ON core_audit (action varchar_pattern_ops);',
            reverse_sql='DROP INDEX IF EXISTS core_audit_action_pat_idx;',
        ),
    ]

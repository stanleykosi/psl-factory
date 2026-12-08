from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('workflows', '0117_phase0_guard_and_pmo_lead_fixes'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='outbox',
            index=models.Index(fields=['status', 'lease_until', 'id'], name='wf_outbox_queue_idx'),
        ),
        migrations.AddIndex(
            model_name='humantask',
            index=models.Index(fields=['status', 'case', 'id'], name='wf_htask_st_case_id_idx'),
        ),
        migrations.AddIndex(
            model_name='humantask',
            index=models.Index(fields=['case', 'kind', 'status'], name='wf_htask_case_kind_st_idx'),
        ),
        migrations.RunSQL(
            sql='CREATE INDEX IF NOT EXISTS wf_htask_fkey_pat_idx ON workflows_humantask (factory_key varchar_pattern_ops);',
            reverse_sql='DROP INDEX IF EXISTS wf_htask_fkey_pat_idx;',
        ),
        migrations.AddIndex(
            model_name='factorywork',
            index=models.Index(fields=['status', 'lease_until', 'id'], name='wf_fwork_queue_idx'),
        ),
        migrations.AddIndex(
            model_name='factorywork',
            index=models.Index(fields=['case', 'definition', 'status', '-id'], name='wf_fwork_case_def_st_idx'),
        ),
        migrations.AddIndex(
            model_name='factorywork',
            index=models.Index(fields=['case', 'status', '-id'], name='wf_fwork_case_st_idx'),
        ),
        migrations.AddIndex(
            model_name='factoryattempt',
            index=models.Index(fields=['activity', '-id'], name='wf_fattempt_act_id_idx'),
        ),
        migrations.AddIndex(
            model_name='factoryattempt',
            index=models.Index(fields=['phase', '-created_at'], name='wf_fattempt_phase_ts_idx'),
        ),
    ]

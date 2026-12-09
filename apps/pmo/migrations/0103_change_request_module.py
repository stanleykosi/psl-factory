from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0009_phase2_audit_indexes'),
        ('pmo', '0102_issue_follow_up_and_workbook_link'),
    ]

    operations = [
        migrations.AlterField(
            model_name='changeversion', name='evidence',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='core.evidence'),
        ),
        migrations.AddField(model_name='changeversion', name='change_kind',
                            field=models.CharField(blank=True, default='', max_length=10)),
        migrations.AddField(model_name='changeversion', name='module_type',
                            field=models.CharField(blank=True, default='', max_length=12)),
        migrations.AddField(model_name='changeversion', name='module_key',
                            field=models.CharField(blank=True, default='', max_length=40)),
        migrations.AddField(model_name='changeversion', name='previous', field=models.JSONField(null=True)),
        migrations.AddField(model_name='changeversion', name='requested_by',
                            field=models.CharField(blank=True, default='', max_length=10)),
        migrations.AddField(
            model_name='changeversion', name='supporting',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.evidence'),
        ),
    ]

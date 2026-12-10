import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0009_phase2_audit_indexes'),
        ('pmo', '0112_plan_revision'),
    ]

    operations = [
        migrations.CreateModel(
            name='PlannedMilestone',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('position', models.PositiveIntegerField()),
                ('phase', models.CharField(max_length=160)),
                ('name', models.CharField(max_length=160)),
                ('weeks', models.PositiveIntegerField()),
                ('start_week', models.PositiveIntegerField()),
                ('end_week', models.PositiveIntegerField()),
                ('billing_stage', models.JSONField(null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.case')),
                ('packet', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.evidence')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('packet', 'position'), name='planned_milestone_position')],
            },
        ),
    ]

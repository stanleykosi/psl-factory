import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_client_project_people'),
        ('pmo', '0088_pmo_registration'),
    ]

    operations = [
        migrations.CreateModel(
            name='ActivitySnapshot',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('captured_at', models.DateTimeField()),
                ('fingerprint', models.CharField(max_length=64)),
                ('rows', models.JSONField()),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='ProjectActivityFeed',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(max_length=16)),
                ('source_key', models.CharField(max_length=200)),
                ('project', models.JSONField(blank=True, default=dict)),
                ('enabled', models.BooleanField(default=True)),
                ('checked_at', models.DateTimeField(null=True)),
                ('last_success', models.DateTimeField(null=True)),
                ('available', models.BooleanField(default=False)),
                ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.case')),
                ('current', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='pmo.activitysnapshot')),
            ],
        ),
        migrations.AddField(
            model_name='activitysnapshot',
            name='feed',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='pmo.projectactivityfeed'),
        ),
        migrations.AddConstraint(
            model_name='projectactivityfeed',
            constraint=models.UniqueConstraint(fields=('case', 'kind', 'source_key'), name='pmo_project_feed_identity'),
        ),
        migrations.AddConstraint(
            model_name='projectactivityfeed',
            constraint=models.UniqueConstraint(fields=('kind', 'source_key'), condition=models.Q(enabled=True),
                                               name='pmo_active_feed_owner'),
        ),
        migrations.RunSQL(
            'CREATE TRIGGER psl_immutable BEFORE UPDATE OR DELETE ON pmo_activitysnapshot '
            'FOR EACH ROW EXECUTE FUNCTION psl_append_only()',
            'DROP TRIGGER psl_immutable ON pmo_activitysnapshot',
        ),
    ]

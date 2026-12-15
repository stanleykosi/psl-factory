from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('agents', '0025_specialist_reading_provenance')]
    operations = [
        migrations.AddField(model_name='assistantturn', name='operation',
                            field=models.JSONField(blank=True, null=True)),
        migrations.CreateModel(name='AssistantBookCache', fields=[
            ('key', models.CharField(max_length=64, primary_key=True, serialize=False)),
            ('sealed', models.TextField()),
            ('expires_at', models.DateTimeField(db_index=True)),
        ]),
    ]

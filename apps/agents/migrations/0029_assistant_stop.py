from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('agents', '0028_merge_pmo_and_conversations')]
    operations = [
        migrations.CreateModel(
            name='AssistantStop',
            fields=[
                ('id', models.UUIDField(primary_key=True, serialize=False)),
                ('claimed_at', models.DateTimeField(null=True)),
                ('requested_at', models.DateTimeField(auto_now_add=True)),
                ('turn', models.ForeignKey(on_delete=models.PROTECT, to='agents.assistantturn')),
            ],
        ),
    ]

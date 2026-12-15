"""Nullable personal settings permit rolling upgrades alongside existing assistant workers."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('agents', '0026_assistant_operations')]
    operations = [
        migrations.AddField('assistantconversation', 'custom_title', models.CharField(blank=True, max_length=88, null=True)),
        migrations.AddField('assistantconversation', 'pinned_at', models.DateTimeField(blank=True, null=True)),
        migrations.AddField('assistantconversation', 'archived_at', models.DateTimeField(blank=True, null=True)),
    ]

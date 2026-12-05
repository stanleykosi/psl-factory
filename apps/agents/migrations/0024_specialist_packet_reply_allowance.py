from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('agents', '0023_assistant_images_and_finished_at'),
    ]

    operations = [
        migrations.AddField(
            model_name='specialistpacket',
            name='coordinator_token_limit',
            field=models.PositiveIntegerField(null=True),
        ),
    ]

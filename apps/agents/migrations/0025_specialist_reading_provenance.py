from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('agents','0024_specialist_packet_reply_allowance')]
    operations = [migrations.AddField(model_name='specialistreading', name='provenance',
                                      field=models.JSONField(default=dict,blank=True))]

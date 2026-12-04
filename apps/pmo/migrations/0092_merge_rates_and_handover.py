"""Both project-specific rates and contract-based Support handover are required."""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('pmo', '0088_project_rates'), ('pmo', '0091_contract_support')]
    operations = []

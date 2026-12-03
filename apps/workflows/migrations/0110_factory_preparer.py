"""Department preparation handoff (3 Dec 2026, apps/workflows/factory_preparers.py).

* FactoryWork.preparer: the Finance or HR person who prepares work its starter may not prepare. It is named once, only
  while the work waits as `preparer_needed`, and never changes afterwards.
* The closed factory task kinds gain `factory_preparation`, the department's open handoff task.
* The schedules guard (which the invoice preparation and draft triggers call) also accepts a current Finance team member
  whom the Finance Lead named to prepare a milestone invoice on that project, for the invoice preparation actions only.
  Stored grants and the Finance Lead's role branch (0105-0107) are unchanged.

tests/test_preparation_handoff.py checks these definitions against the live database (drift).
"""
from importlib import import_module

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

ROLE_GUARDS = import_module('apps.workflows.migrations.0105_finance_lead_role_guards')
LEAD = import_module('apps.workflows.migrations.0107_finance_lead_invoice_draft')
TASKS = import_module('apps.workflows.migrations.0080_factory_issue_reference')

KINDS_BEFORE = "NEW.kind NOT IN ('issue_followup','factory_information','factory_review','factory_governance','factory_accounting_review')"
KINDS_AFTER = ("NEW.kind NOT IN ('issue_followup','factory_information','factory_review','factory_governance',"
               "'factory_accounting_review','factory_preparation')")

# The actions the invoice preparation and draft triggers call the schedules guard with.
ASSIGNED_ACTIONS = ('case.read', 'finance.billing.prepare', 'finance.invoice.draft', 'finance.read')
ASSIGNED = """
  OR (EXISTS(SELECT 1 FROM auth_user WHERE id=uid AND is_active)
   AND actions <@ ARRAY[%s]::text[]
   AND EXISTS(SELECT 1 FROM workflows_factorywork w WHERE w.case_id=cid AND w.preparer_id=uid AND w.definition='pmo-finance/v1')
   AND EXISTS(SELECT 1 FROM core_case home
    JOIN core_case assigned ON assigned.tenant=home.tenant AND assigned.synthetic=home.synthetic AND assigned.kind='project'
    JOIN identity_staffmembership membership ON membership.case_id=assigned.id
    WHERE home.id=cid AND home.kind='project' AND membership.user_id=uid AND membership.active
     AND membership.role='finance-lead'))"""

PREPARER_GUARD = """
CREATE FUNCTION psl_factory_preparer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' AND NEW.preparer_id IS NOT NULL THEN
  RAISE EXCEPTION 'A preparer is named only after the work waits for one'; END IF;
 IF TG_OP='UPDATE' AND NEW.preparer_id IS DISTINCT FROM OLD.preparer_id
  AND (OLD.preparer_id IS NOT NULL OR OLD.status<>'preparer_needed' OR NEW.preparer_id=NEW.actor_id) THEN
  RAISE EXCEPTION 'The preparer is named once, while the work waits for one, and is not its starter'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER psl_factory_preparer_guard BEFORE INSERT OR UPDATE ON workflows_factorywork
 FOR EACH ROW EXECUTE FUNCTION psl_factory_preparer_guard();
"""


def schedules(actions):
    listed = ','.join(f"'{action}'" for action in LEAD.FINANCE_LEAD_ACTIONS)
    assigned = ','.join(f"'{action}'" for action in actions)
    return ROLE_GUARDS.definition('psl_schedules_grants', ROLE_GUARDS.ROLE % listed + ASSIGNED % assigned)


def forwards(apps, schema_editor):
    schema_editor.execute(TASKS.TASK.replace(KINDS_BEFORE, KINDS_AFTER), params=None)
    schema_editor.execute(schedules(ASSIGNED_ACTIONS), params=None)
    schema_editor.execute(PREPARER_GUARD, params=None)


def backwards(apps, schema_editor):
    schema_editor.execute('DROP TRIGGER psl_factory_preparer_guard ON workflows_factorywork', params=None)
    schema_editor.execute('DROP FUNCTION psl_factory_preparer_guard()', params=None)
    LEAD.PREVIOUS.install(LEAD.FINANCE_LEAD_ACTIONS, schema_editor)
    schema_editor.execute(TASKS.TASK, params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0109_leadership_current_summary'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.AddField(model_name='factorywork', name='preparer', field=models.ForeignKey(
            null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
        migrations.RunPython(forwards, backwards),
    ]

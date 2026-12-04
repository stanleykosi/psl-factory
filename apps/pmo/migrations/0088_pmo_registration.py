"""Apply the December PMO intake decision to new operational registrations."""
from importlib import import_module

from django.db import migrations, models


def previous_function(name):
    sql = import_module('apps.pmo.migrations.0069_engagement_details_guard').SQL
    start = sql.index('CREATE FUNCTION ' + name + '(')
    return sql[start:sql.index('END $$;', start) + len('END $$;')].replace(
        'CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION', 1)


CURRENT = previous_function('psl_engagement_registration_details_current')
GUARD = previous_function('psl_engagement_details_registration_guard')
MEETING = CURRENT.replace(' has_binding:=FOUND;', """ has_binding:=FOUND;
 IF r.data->>'registration_standard' = 'pmo-registration/2026-12-02' THEN
  IF NOT has_binding OR d.planned_start IS NULL OR btrim(d.brief) = '' OR NOT EXISTS (
   SELECT 1 FROM core_clientcontactrevision c JOIN core_case p ON p.id = c.case_id
   WHERE c.id = d.contact_id AND c.case_id = r.case_id AND btrim(p.title) <> ''
     AND btrim(c.name) <> '' AND btrim(c.client_name) <> '' AND btrim(c.email) <> ''
  ) THEN RETURN false; END IF;
  required := '{"planned_start":true,"client_contact":true}'::jsonb;
 END IF;""")
OPERATIONAL = GUARD.replace(" IF NEW.kind='registration'", """ IF NEW.kind = 'registration'
    AND EXISTS (SELECT 1 FROM core_case WHERE id=NEW.case_id AND NOT synthetic)
    AND NEW.data->>'registration_standard' IS DISTINCT FROM 'pmo-registration/2026-12-02'
 THEN RAISE EXCEPTION 'PMO registration requires a tentative start and current primary client contact'; END IF;
 IF NEW.kind='registration'""")


# Preserve every other condition on these functions, including later access-rule upgrades.
# Updating the stored definition also avoids reverting unrelated changes on a downgrade.
SOURCE_GUARDS = [
    ('psl_engagement_details_current(bigint)', "e.kind='plan'",
     "(e.kind='plan' OR (e.id=c.evidence_id AND EXISTS (SELECT 1 FROM core_case cc WHERE cc.id=d.case_id AND NOT cc.synthetic)))"),
    ('psl_engagement_details_history_guard()', "AND kind='plan'",
     "AND (kind='plan' OR (id=(SELECT evidence_id FROM pmo_engagementrecord WHERE id=NEW.capture_id) AND EXISTS (SELECT 1 FROM core_case cc WHERE cc.id=NEW.case_id AND NOT cc.synthetic)))"),
    ('psl_engagement_factory_current(workflows_factorywork,jsonb)', "plan.kind='plan'",
     "(plan.kind='plan' OR (plan.id=c.evidence_id AND r.data->>'registration_standard'='pmo-registration/2026-12-02'))"),
]


def update_sources(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        for signature, old, new in SOURCE_GUARDS:
            cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [signature])
            definition = cursor.fetchone()[0]
            before, after = (old, new) if forward else (new, old)
            if definition.count(before) != 1:
                raise RuntimeError('Unrecognized engagement source guard ' + signature)
            cursor.execute(definition.replace(before, after))


def apply_sources(apps, schema_editor):
    update_sources(schema_editor, True)


def revert_sources(apps, schema_editor):
    update_sources(schema_editor, False)


class Migration(migrations.Migration):
    dependencies = [('pmo', '0087_proposal_discount'), ('workflows', '0113_finance_lead_policy_read')]
    operations = [
        migrations.AddField('engagementdetails', 'brief', models.CharField(blank=True, default='', max_length=2000)),
        migrations.RunSQL(MEETING + OPERATIONAL, CURRENT + GUARD),
        migrations.RunPython(apply_sources, revert_sources),
    ]

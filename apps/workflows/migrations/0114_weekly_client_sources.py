"""Keep legacy weekly reports valid and check the new source-cited client draft."""
from importlib import import_module
from django.db import migrations

OLD = import_module('apps.workflows.migrations.0081_pmo_client_sections')
END = ' AND EXISTS(SELECT 1 FROM workflows_factoryactivity fa'
NEW = """
 OR (content.source='psl:weekly-client-draft/v2' AND content.body::jsonb->>'protocol'='pmo-weekly-client-content/v2'
 AND EXISTS(SELECT 1 FROM core_audit a WHERE a.case_id=w.case_id AND a.actor_id=content.created_by_id
     AND a.action='report.weekly_sources_selected' AND a.data=jsonb_build_object('evidence',content.id,'sha256',content.sha256))
 AND (content.body::jsonb->'sources'->>'start')::timestamptz=r.start_at
 AND (content.body::jsonb->'sources'->>'end')::timestamptz=r.end_at
 AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(content.body::jsonb->'sources'->'trackers') pin
    WHERE NOT EXISTS(SELECT 1 FROM pmo_activitysnapshot s JOIN pmo_projectactivityfeed f ON s.feed_id=f.id
      WHERE f.case_id=w.case_id AND f.enabled AND f.current_id IS NOT NULL AND s.id=(pin->>'snapshot')::bigint
      AND f.id=(pin->>'feed')::bigint AND s.fingerprint=pin->>'fingerprint' AND s.captured_at>=r.start_at AND s.captured_at<r.end_at))
 AND NOT EXISTS(SELECT 1 FROM unnest(ARRAY['status','risks','timeline','next_steps','scope','dependencies']) k
    WHERE NOT COALESCE(length(trim(content.body::jsonb->'sections'->>k)) BETWEEN 1 AND 10000,false)
    OR v.fields->k->>'text' IS DISTINCT FROM content.body::jsonb->'sections'->>k
    OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(v.payload->'sections') s WHERE s->>'heading'=k
        AND s->>'text'=content.body::jsonb->'sections'->>k)))
"""
BEGIN = ' AND ( (TRUE\n'


def install(editor, reverse):
    with editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_reporting_document(bigint,bigint,bigint)'::regprocedure)")
        sql = cursor.fetchone()[0]
    start = sql.index(OLD.COVERAGE)
    end = sql.index(END, start)
    if reverse:
        sql = sql.replace(BEGIN + OLD.COVERAGE, OLD.COVERAGE).replace(')' + NEW + ')\n' + END, '\n' + END)
    else:
        sql = sql[:start] + BEGIN + sql[start:end].rstrip() + ')' + NEW + ')\n' + sql[end:]
    editor.execute(sql, params=None)


def forward(apps, editor):
    install(editor, False)


def backward(apps, editor):
    install(editor, True)


class Migration(migrations.Migration):
    dependencies = [('workflows','0113_finance_lead_policy_read'), ('pmo','0090_agreed_plan_guard')]
    operations = [migrations.RunPython(forward, backward)]

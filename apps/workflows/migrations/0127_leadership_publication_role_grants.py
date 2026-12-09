"""9 Dec 2026 (live QA): accept role-managed PMO Lead in psl_publication_factory_scope() for Line 11.

psl_publication_factory_scope() already verified psl_leadership_principals() and
psl_leadership_distribution() using psl_leadership_role_grants(), but its final line for
pmo-leadership-report/v1 still called psl_reporting_grants() (raw Grant rows only), blocking
operational role-managed PMO Lead leadership reports from reserving publication.
"""
from django.db import migrations


OLD = """     AND psl_leadership_distribution(w.case_id,v.id,NEW.policies,NEW.recipient_ids,NEW.retention_days)
     AND psl_reporting_grants(w.case_id,NEW.actor_id,ARRAY['case.read','report.read','factory.execute','document.publish']))"""

NEW = """     AND psl_leadership_distribution(w.case_id,v.id,NEW.policies,NEW.recipient_ids,NEW.retention_days)
     AND psl_leadership_role_grants(w.case_id,NEW.actor_id,ARRAY['case.read','report.read','factory.execute','document.publish']))"""


def swap(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_publication_factory_scope()'::regprocedure)")
        ddl = cursor.fetchone()[0]
    old, new = (OLD, NEW) if forward else (NEW, OLD)
    if new in ddl:
        return
    if ddl.count(old) != 1:
        raise RuntimeError('psl_publication_factory_scope() has an unexpected leadership grant check')
    schema_editor.execute(ddl.replace(old, new), params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0126_ceo_leadership_read_domains')]
    operations = [
        migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False)),
    ]

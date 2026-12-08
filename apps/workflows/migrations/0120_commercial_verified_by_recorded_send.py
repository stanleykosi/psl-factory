"""8 Dec 2026: a Costing work may be verified on the project PM's record that the SOW was sent.

Where sending is not set up the work has no publication or receipts; its verified state rests on a `pmo_sowsentrecord` for the
exact bound SOW version. Where a publication exists the guard is exactly as before: every recipient's exact receipt.
"""
from django.db import migrations

JOIN_OLD = "JOIN documents_publication p ON p.version_id=v.id JOIN pmo_commercialrevision r ON r.id=b.revision_id"
JOIN_NEW = "LEFT JOIN documents_publication p ON p.version_id=v.id JOIN pmo_commercialrevision r ON r.id=b.revision_id"
RECEIPTS_OLD = """    AND jsonb_array_length(p.recipient_ids)>0 AND NOT EXISTS(
      SELECT 1 FROM jsonb_array_elements_text(p.recipient_ids) AS destinations(recipient) WHERE NOT EXISTS(
       SELECT 1 FROM documents_publicationreceipt pr WHERE pr.publication_id=p.id AND pr.recipient_id::text=destinations.recipient
       AND pr.payload_sha256=v.payload_sha256 AND pr.payload=v.payload)))
  THEN RAISE EXCEPTION 'Exact native costing, commercial document and all recipient receipts required'; END IF;"""
RECEIPTS_NEW = """    AND ((p.id IS NULL AND EXISTS(SELECT 1 FROM pmo_sowsentrecord sr WHERE sr.version_id=v.id AND sr.case_id=NEW.case_id))
     OR (p.id IS NOT NULL AND jsonb_array_length(p.recipient_ids)>0 AND NOT EXISTS(
      SELECT 1 FROM jsonb_array_elements_text(p.recipient_ids) AS destinations(recipient) WHERE NOT EXISTS(
       SELECT 1 FROM documents_publicationreceipt pr WHERE pr.publication_id=p.id AND pr.recipient_id::text=destinations.recipient
       AND pr.payload_sha256=v.payload_sha256 AND pr.payload=v.payload)))))
  THEN RAISE EXCEPTION 'Exact native costing, commercial document and all recipient receipts required'; END IF;"""


def swap(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        ddl = cursor.fetchone()[0]
    pairs = [(JOIN_OLD, JOIN_NEW), (RECEIPTS_OLD, RECEIPTS_NEW)]
    for old, new in pairs:
        old, new = (old, new) if forward else (new, old)
        if ddl.count(old) != 1:
            raise RuntimeError('psl_factory_identity() has an unexpected commercial verification guard')
        ddl = ddl.replace(old, new)
    schema_editor.execute(ddl, params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0119_resume_sow_work_blocked_on_sending'), ('pmo', '0097_sow_sent_record')]
    operations = [migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False))]

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('pmo','0089_project_activity_feeds')]
    operations = [migrations.RunSQL("""
        CREATE FUNCTION psl_pmo_agreed_plan_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE ready jsonb; pin jsonb;
        BEGIN
          IF NEW.kind = 'planning_readiness' AND EXISTS (
            SELECT 1 FROM core_case WHERE id=NEW.case_id AND NOT synthetic
          ) THEN
            ready := NEW.body::jsonb;
            pin := ready->'inputs'->'agreed_plan';
            IF 5 <> (SELECT count(DISTINCT d.department) FROM pmo_planningdepartmentinput d
              WHERE d.case_id=NEW.case_id AND d.packet_id::text=ready->>'packet_id'
                AND d.department IN ('Product','Engineering','QA','Infrastructure','Security'))
            THEN RAISE EXCEPTION 'The five planning department inputs are required'; END IF;
            IF NOT EXISTS (
              SELECT 1 FROM core_evidence e
              JOIN agents_caseupload u ON u.id::text=pin->>'upload_id' AND u.case_id=e.case_id
                AND u.actor_id=e.created_by_id AND u.sha256=pin->>'sha256'
              JOIN core_audit a ON a.case_id=e.case_id AND a.actor_id=e.created_by_id
                AND a.action='planning.plan_attached' AND a.data->>'evidence_id'=e.id::text
                AND a.data->>'packet_id'=ready->>'packet_id'
              WHERE e.id::text=pin->>'evidence_id' AND e.case_id=NEW.case_id
                AND e.kind='agent_private_agreed_plan' AND e.source='psl:agreed-plan:' || (ready->>'packet_id')
                AND e.body::jsonb->>'upload_id'=u.id::text AND e.body::jsonb->>'sha256'=u.sha256
                AND NOT EXISTS (SELECT 1 FROM core_evidence n WHERE n.case_id=e.case_id
                  AND n.kind=e.kind AND n.source=e.source AND n.id>e.id)
            ) THEN RAISE EXCEPTION 'Current agreed project plan file required'; END IF;
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER psl_pmo_agreed_plan BEFORE INSERT ON core_evidence
        FOR EACH ROW WHEN (NEW.kind='planning_readiness') EXECUTE FUNCTION psl_pmo_agreed_plan_guard();
    ""","DROP TRIGGER psl_pmo_agreed_plan ON core_evidence; DROP FUNCTION psl_pmo_agreed_plan_guard()")]

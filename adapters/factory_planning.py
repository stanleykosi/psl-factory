"""Domain-authorised internal commands, not an external approval simulator."""
from django.core.exceptions import ValidationError
from apps.pmo import planning,delivery
from apps.pmo.models import DeliveryDossier

class NativePlanningAdapter:
    def investigate(self,work):
        from apps.agents.planning import investigate
        value=investigate(work.execution_actor,work.case_id)
        from apps.pmo.planning_sources import clarify
        from django.core.exceptions import PermissionDenied
        from apps.identity.services import require
        routed=[]
        try:
            require(work.execution_actor,work.case,'action.manage')
            existing={r['key']:r for r in value.get('source_clarifications',[])}
            for finding in value.get('source_correlation',{}).get('findings',[]):
                old=existing.get(finding['key'])
                item=clarify(work.execution_actor,work.case_id,work.source_head_id,finding['key'],old['owner_id'] if old else None)
                routed.append({'key':finding['key'],'action_id':item.pk,'owner_id':item.current.owner_id,'external_message_sent':False})
        except (ValidationError,PermissionDenied) as exc:
            value['clarification_route_hold']=str(exc)
        value['internal_clarifications']=routed
        return value

    def route(self,work):
        return planning.open_requests(work.execution_actor,work.case_id,work.source_head_id)

    def prepare(self,work):
        return planning.prepare(work.execution_actor,work.case_id,work.source_head_id)

    def handoff(self,work,ready):
        value=planning.current_readiness(work.case,ready.pk)
        dossier=DeliveryDossier.objects.filter(case=work.case,candidate_id=value['inputs']['candidate_id']).first()
        if dossier is None:
            work.case.refresh_from_db()
            dossier=delivery.open_dossier(work.execution_actor,work.case_id,value['inputs']['candidate_id'],ready.pk,
                'Source-referenced planning readiness; delivery verification remains separate.',work.case.revision)
        source = planning.bridge(work.execution_actor,work.case_id,ready.pk,dossier.pk)
        # Auto-handoff: open Release gates work for this dossier if not already started.
        from django.core.exceptions import PermissionDenied
        from apps.workflows import factory_delivery, factory_progress
        from apps.workflows.models import FactoryWork
        try:
            if not FactoryWork.objects.filter(
                case_id=work.case_id, definition=factory_delivery.DEFINITION, request__dossier=dossier.pk
            ).exists():
                work.case.refresh_from_db(fields=['revision'])
                rel_work = factory_delivery.start(
                    work.execution_actor, work.case_id, f'RELEASE-AUTO-{dossier.pk}', dossier.pk,
                    f'Release · {dossier.candidate.reference}'[:100], work.case.revision,
                )
                factory_progress.set_progress(work.execution_actor, rel_work.pk, rel_work.revision, True, initial=True)
        except (PermissionDenied, ValidationError):
            pass
        return source

    def verify(self,work,ready,source):
        value=planning.current_readiness(work.case,ready.pk)
        if value['packet_id']!=work.source_head_id or source.dossier.case_id!=work.case_id or source.dossier.candidate_id!=value['inputs']['candidate_id'] or source.kind!='scope_baseline' or source.evidence_id!=ready.pk or source.external_ref!='psl:planning-readiness:'+str(ready.pk):
            raise ValidationError('Exact current planning readiness and delivery handoff required')
        if source.dossier.sources.filter(kind='scope_baseline').order_by('-pk').first().pk!=source.pk:raise ValidationError('The delivery scope source was superseded; source-owned review is required')
        # Receipt of an internal source is not native source verification or Planning exit.
        return {'verified':True,'verification_scope':'current_planning_artifact_and_internal_handoff',
            'packet':work.source_head_id,'readiness':ready.pk,'delivery_source':source.pk,'dossier':source.dossier_id,
            'owner_observations':value['inputs']['observations'],'native_verified':False,'environment':'synthetic_reference_only'}

"""Keep the agreed plan file with the exact planning packet the PM confirmed."""
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from adapters import case_uploads
from apps.agents.models import CaseUpload
from apps.core.models import Audit
from apps.core.services import add_evidence, event
from apps.identity.services import require
from . import engagement, planning

KIND = 'agent_private_agreed_plan'


def may_attach(actor, case):
    try:
        require(actor, case, 'planning.coordinate')
        require(actor, case, 'evidence.add')
        return engagement.current_assignment(case).data['pm_id'] == actor.pk
    except (ValidationError, PermissionDenied):
        return False


def latest(case, packet):
    return case.evidence.filter(kind=KIND, source=f'psl:agreed-plan:{packet.pk}').order_by('-pk').first()


def pin(case, packet):
    row = latest(case, packet)
    if not row or not Audit.objects.filter(case=case, action='planning.plan_attached', actor=row.created_by,
                                           data__evidence_id=row.pk, data__packet_id=packet.pk).exists():
        raise ValidationError('The assigned project manager must attach the agreed project plan before finishing planning.')
    data = json.loads(row.body)
    if not CaseUpload.objects.filter(case=case, actor=row.created_by, pk=data['upload_id'], sha256=data['sha256']).exists():
        raise ValidationError('Review the file recorded as the agreed plan.')
    return {'evidence_id': row.pk, 'upload_id': data['upload_id'], 'sha256': data['sha256']}


@transaction.atomic
def attach(actor, case, packet_id, upload_id):
    packet, _ = planning.packet(case, packet_id)
    if not may_attach(actor, case):
        raise PermissionDenied('The assigned project manager confirms the agreed plan.')
    upload = CaseUpload.objects.filter(pk=upload_id, case=case, actor=actor).first()
    if not upload:
        raise ValidationError('Choose a file you uploaded to this project.')
    # The storage adapter verifies size and digest against the retained object.
    case_uploads.read(upload)
    body = json.dumps({'upload_id': upload.pk, 'sha256': upload.sha256}, sort_keys=True)
    old = latest(case, packet)
    if old and old.body == body:
        pin(case, packet)
        return old
    row = add_evidence(actor, case.pk, KIND, body, f'psl:agreed-plan:{packet.pk}')
    event(actor, case, 'planning.plan_attached', packet_id=packet.pk, evidence_id=row.pk)
    return row

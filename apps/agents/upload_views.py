import hashlib
import os

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.db import transaction
from django.views.decorators.http import require_safe

from adapters import case_uploads
from apps.core.workbench import granted
from apps.identity.factory_access import readable_cases
from apps.identity.services import require, visible_cases
from .models import AgentJob, CaseUpload
from .upload_jobs import ROLES, authorize
from . import file_draft_reviews
from . import upload_recovery


def file_workspaces(actor):
    # 4 Dec 2026: a staff role (e.g. the organisation admin on PSL's home workspace) opens the workspaces it reads; each
    # upload still checks `evidence.add` there.
    return readable_cases(actor) | granted(actor, ['agent.extract', 'evidence.add']).filter(synthetic=True)


def upload_file(actor, case, file):
    require(actor, case, 'evidence.add')
    if file is None or not 0 < file.size <= case_uploads.LIMIT:
        raise ValidationError('Choose a file up to 5 MiB.')
    data = file.read()
    sha = hashlib.sha256(data).hexdigest()
    key = hashlib.sha256(f'{case.pk}:{actor.pk}:{sha}'.encode()).hexdigest()
    # Repeat uploads reuse a key only for the same case and uploader.
    case_uploads.put(key, data)
    upload, _ = CaseUpload.objects.get_or_create(key=key, defaults={
        'case': case, 'actor': actor, 'sha256': sha, 'size': len(data), 'name': file.name[:160],
    })
    return upload


@transaction.atomic
def queue_draft(actor, upload, role):
    from apps.core.services import lock_case
    lock_case(actor, upload.case_id, 'agent.extract')
    authorize(actor, upload)
    if role not in ROLES or not os.getenv('OPENROUTER_MODEL'):
        raise ValidationError('Choose an available agent. A model must be configured to start a draft.')
    job, created = AgentJob.objects.get_or_create(upload=upload, actor=actor, role=role)
    if created:
        upload_recovery.audit(job, 'queued')
    if job.status in {'held', 'interrupted'}:
        raise ValidationError('Open the stopped file review below and record why another review is needed.')
    if job.status == 'draft' and not file_draft_reviews.reviewable(job):
        raise ValidationError('The earlier draft needs a new review. Record the reason in its recovery form below.')
    return job


@login_required
@require_safe
def download(request, case_id, upload_id):
    from io import BytesIO

    case = get_object_or_404(file_workspaces(request.user), pk=case_id)
    upload = get_object_or_404(CaseUpload, case=case, actor=request.user, pk=upload_id)
    response = FileResponse(BytesIO(case_uploads.read(upload)), as_attachment=True,
                            filename=upload.name, content_type='application/octet-stream')
    response['Cache-Control'] = 'no-store'
    return response

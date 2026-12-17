"""PMO advisory document-check readback and change request upload."""

from pathlib import PurePath

from django.db import transaction
from django.utils import timezone

from apps.agents import pmo_document_checks
from apps.agents.upload_views import upload_file
from apps.core.services import lock_case
from apps.workflows import factory_change, factory_emergency

from .commands import require_line
from .http import BOOLEAN, ID, REVISION, TEXT, Problem, array, choice, endpoint, obj


LOCATION = obj({'location': TEXT, 'excerpt': TEXT})
FINDING = obj({'upload': LOCATION, 'approved': LOCATION, 'difference': TEXT, 'why': TEXT})
CHECKS = array(obj({'id': ID, 'name': TEXT, 'status': choice('queued', 'running', 'complete', 'needs_review'),
                    'message': TEXT, 'findings': array(FINDING, limit=12)}), limit=12)
CHANGE_FIELDS = {'document_checks': CHECKS, 'can_upload_document_check': BOOLEAN}
BODY = obj({'case_revision': REVISION, 'change_version_id': ID, 'file': {'type': 'string', 'format': 'binary'}})
RESULT = obj({'id': ID})


def open_for_upload(work):
    return (not work.cancel_requested and work.status not in ('verified', 'cancelled', 'followup_needed')
            and not (work.lease_until and work.lease_until > timezone.now()))


def change_readback(actor, work, version):
    return {'document_checks': pmo_document_checks.readback(actor, version=version),
            'can_upload_document_check': open_for_upload(work)
            and pmo_document_checks.can_queue_change(actor, work.case, version)}


def upload_change(request, work_id, workflow):
    actor = request.user
    work = require_line(actor, work_id, workflow.DEFINITION)
    try:
        expected = int(request.POST['case_revision'])
    except (TypeError, ValueError):
        raise Problem(422, 'invalid_input', 'Use the current project revision.') from None
    case = lock_case(actor, work.case_id, 'evidence.add', expected)
    # The job may have progressed while waiting for the case lock.
    work = require_line(actor, work_id, workflow.DEFINITION)
    if work.case_id != case.pk or not open_for_upload(work):
        raise Problem(409, 'stale_version', 'Refresh the project before attaching another request.')
    work.case = case
    selected, _ = workflow.source(work, actor)
    version = selected.version if workflow is factory_emergency else selected
    if str(version.pk) != request.POST['change_version_id']:
        raise Problem(409, 'stale_version', 'Open the current change version before uploading.')
    if not pmo_document_checks.can_queue_change(actor, case, version):
        raise Problem(403, 'forbidden', 'The current change and permission to add evidence are required.')
    file = request.FILES['file']
    if PurePath(file.name).suffix.lower() not in pmo_document_checks.FILE_TYPES:
        raise Problem(422, 'invalid_input', 'Choose a PDF or Word file for Tola to compare.')
    upload = upload_file(actor, case, file)
    return {'id': pmo_document_checks.queue_change(upload, version).pk}


@endpoint(method='POST', request=BODY, response=RESULT, status=201, multipart=True,
          summary='Upload a private Standard or Normal Change request for a comparison with the approved baseline')
@transaction.atomic
def ordinary(request, work_id):
    return upload_change(request, work_id, factory_change)


@endpoint(method='POST', request=BODY, response=RESULT, status=201, multipart=True,
          summary='Upload a private Emergency Change request for an advisory comparison')
@transaction.atomic
def emergency(request, work_id):
    return upload_change(request, work_id, factory_emergency)

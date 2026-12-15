from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from django.http import FileResponse, Http404
from django.views.decorators.http import require_safe
from django.views.decorators.cache import never_cache
from adapters import case_uploads
from . import rfp_intake_upload
from .models import RFPIntake


@login_required
@never_cache
@require_safe
def intake_attachment(request, case_id, intake_id):
    case = rfp_intake_upload.bid_workspace(request.user, case_id)
    rfp_intake_upload.require_read(request.user, case)
    intake = get_object_or_404(RFPIntake.objects.select_related('rfp', 'actor').defer('actor__password'),
                               rfp__case=case, pk=intake_id)
    attachment = rfp_intake_upload.attachment_for(request.user, case, intake)
    if attachment is None:
        raise Http404('Bid document unavailable.')
    try:
        data = case_uploads.read(attachment)
    except (OSError, ValidationError) as exc:
        raise Http404('Bid document unavailable.') from exc
    return FileResponse(BytesIO(data), as_attachment=True, filename=attachment.name, content_type='application/octet-stream')

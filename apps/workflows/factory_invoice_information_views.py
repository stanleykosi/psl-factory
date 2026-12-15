"""Supply and review private proof on the invoice's exact milestone request."""

from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from adapters import case_uploads

from . import factory_invoice_information as service
from .models import FactoryWork


@login_required
@never_cache
@require_safe
def download(request, work_id, proof_id):
    work = get_object_or_404(FactoryWork.objects.select_related('case', 'invoice'), pk=work_id)
    try:
        proof = service.readable_proof(request.user, work)
        if proof is None or proof.pk != proof_id:
            raise Http404
        data = case_uploads.read(proof.upload)
    except (PermissionDenied, ValidationError, OSError) as exc:
        raise Http404 from exc
    response = FileResponse(BytesIO(data), as_attachment=True, filename=proof.upload.name,
                            content_type='application/octet-stream')
    response['X-Content-Type-Options'] = 'nosniff'
    return response

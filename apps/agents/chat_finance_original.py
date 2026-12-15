"""Only an explicitly requested, still-current private Finance original can leave the reader."""
from hashlib import sha256
from pathlib import PurePath
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_safe

from adapters import case_uploads
from adapters.finance_documents import EXTENSIONS
from apps.core.factory_api.http import error
from apps.documents.contracts import digest
from apps.finance import document_review
from apps.finance.document_models import FinanceDocument
from apps.identity.factory_access import department_memberships

from .assistant_models import AssistantTurn
from .chat_line_tools import display
from .chat_types import Reply, link


REQUEST = 'Download Finance original'


def url(key):
    return f'/assistant/turns/{key}/finance-original'


def _pin(actor, case, doc):
    if (doc.status not in ('review', 'returned', 'approved') or not doc.attempt
            or PurePath(doc.name).suffix.lower() not in EXTENSIONS or not 0 < doc.size <= case_uploads.LIMIT
            or not re.fullmatch(r'[0-9a-f]{64}', doc.sha256)):
        raise PermissionDenied
    # A team transfer should not carry over a link issued under a previous
    # assignment, including where both teams still have project access.
    role = document_review.review_rule()['reviewer_department']
    memberships = department_memberships(actor, role).filter(
        Q(case=case) | Q(mode='lead', case__tenant=case.tenant, case__synthetic=case.synthetic))
    authority = list(memberships.order_by('pk').values_list('pk', 'team_id', 'mode'))
    return digest([actor.pk, authority, str(case.pk), doc.pk, doc.sha256, doc.size, doc.name, doc.uploader_id,
                   str(doc.attempt), doc.status, doc.reviewer_id, doc.updated_at.isoformat()])


def _source(case, state):
    return get_object_or_404(FinanceDocument.objects.defer('draft', 'approved'), case=case,
                             pk=state['document_id'], sha256=state['document_sha'])


def current(actor, case, state):
    return _pin(actor, case, _source(case, state)) == state.get('original_pin')


def receipt(f, doc):
    pin = _pin(f.actor, f.case, doc)
    state = dict(flow='billing_receipt', action='finance_reading', reading='original', case_id=str(f.case.pk),
                 document_id=doc.pk, document_sha=doc.sha256, original_pin=pin)
    return Reply(f'{display(doc.name)} · Reading #{doc.pk}\n'
                 'This is the original upload. Check the figures and units against it before deciding.',
                 state=state, title='Finance original', status='Private file',
                 links=[link('Download original', url(f.key), True), *f.links], suggestions=['Check Finance reading'])


def _authorised(turn, actor):
    from . import assistant, chat_operations
    op = turn.operation or {}
    state = op.get('state') or {}
    if (turn.conversation.actor_id != actor.pk or not actor.is_active or turn.conversation.persona != 'chidi'
            or op.get('tool') != 'lines' or state.get('flow') != 'billing_receipt'
            or state.get('action') != 'finance_reading' or state.get('reading') != 'original'
            or not any(item.get('url') == url(turn.pk) and item.get('download') is True
                       for item in (op.get('result') or {}).get('links', []))):
        raise Http404
    assistant.check(actor, turn.conversation)
    turn.conversation.actor = actor
    if not chat_operations.verified(turn):
        raise Http404
    case = get_object_or_404(document_review.workspaces(actor), pk=state['case_id'])
    doc = _source(case, state)
    if state['original_pin'] != _pin(actor, case, doc):
        raise Http404
    return doc


@require_safe
def download(request, turn_id):
    turn = get_object_or_404(AssistantTurn.objects.select_related('conversation__case'), pk=turn_id,
                             conversation__actor=request.user, status='answered', conversation__persona='chidi')
    try:
        doc = _authorised(turn, request.user)
        data = case_uploads.read(doc)
        if len(data) != doc.size or sha256(data).hexdigest() != doc.sha256:
            raise Http404
        # Storage can be slow. Recheck after I/O before any bytes leave the application.
        _authorised(turn, request.user)
    except (PermissionDenied, ValidationError, ValueError, TypeError, KeyError) as exc:
        raise Http404 from exc
    except OSError:
        return error(503, 'storage_unavailable', 'The original file is temporarily unavailable.')
    name = f'PSL-Finance-original-{doc.pk}' + PurePath(doc.name).suffix.lower()
    response = HttpResponse(data, content_type='application/octet-stream')
    response['Content-Disposition'] = content_disposition_header(True, name)
    response['Cache-Control'] = 'no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Security-Policy'] = "sandbox; default-src 'none'"
    return response

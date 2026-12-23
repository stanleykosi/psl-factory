"""Explicit read-only retrieval of Finance's exact, immutable published workbook."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from adapters import case_uploads
from apps.core.presentation import workspace_name
from apps.documents.contracts import digest
from apps.finance import report_export, reports
from apps.finance.report_calculations import TITLES
from apps.finance.report_models import ReportAction, ReportEdition

from . import chat_report_intents as language
from .chat_types import Reply, link

ACTION = 'signed_copy'
REPEAT = {'download', 'download it', 'download again', 'download it again', 'get it again', 'another copy'}
HEX = re.compile(r'[a-f0-9]{64}')
VERSION = re.compile(r'\b(?:v(?:ersion)?|edition)\s*#?\s*([1-9]\d{0,8})\b(?![./-]\d)')


def matches(question, previous):
    q = language.text(question)
    if previous.get('stage') in (ACTION, 'proof_unavailable') and q in REPEAT:
        return True
    if language.has(r"do not|don't|never|cancel|invoice|receipt|contract|sow|proposal|payroll|payslip", q):
        return False
    return (language.has(r'signed|sealed|historical approved|approved historical', q)
            and language.has(r'download|get|fetch|show|open|retrieve|give me|export', q)
            and bool(language.has(r'report|workbook|copy|edition|version|xlsx', q) or language.kind_for(q, {})))


def version(question, previous, request):
    """The caller may name a single version. A missing version never means an older available approval."""
    q = language.text(question)
    versions = VERSION.findall(q)
    if len(versions) > 1 or re.search(r'\b(?:v(?:ersion)?|edition)\s*#?\s*\d', VERSION.sub('', q)):
        raise ValidationError('Choose one report version, for example “Download signed copy v2”.')
    if versions:
        return int(versions[0])
    if previous.get('action') == ACTION and previous.get('stage') in ('period', 'kind', 'workspace'):
        return previous.get('signed_version', 0)
    if (previous.get('stage') in ('edition', ACTION, 'proof_unavailable') and not language.has('latest|newest|current|workspace|project', q)
            and all(request.get(field) == previous.get(field) for field in ('kind', 'period'))):
        return previous.get('version') or previous.get('signed_version', 0)
    return 0


def _receipt(approval, case_id):
    """Validate the publication identity made by report_export.publish at the time of sign-off."""
    payload = approval.payload
    receipt = payload.get('publication')
    if (not isinstance(receipt, dict) or not isinstance(payload.get('pin'), str)
            or not HEX.fullmatch(payload['pin']) or not isinstance(receipt.get('sha256'), str)
            or not HEX.fullmatch(receipt['sha256']) or type(receipt.get('size')) is not int
            or not 0 < receipt['size'] <= case_uploads.LIMIT):
        raise ValidationError('No verified publication is available.')
    expected = digest(['finance-publication/v1', str(case_id), approval.edition_id, payload['pin'], receipt['sha256']])
    if receipt.get('key') != expected:
        raise ValidationError('This publication does not match the approved version.')
    return dict(key=expected, size=receipt['size'], sha256=receipt['sha256'])


def offered(view):
    """Metadata only. Do not read a private file during report polling."""
    if view['state'] != 'approved':
        return False
    actions = list(ReportAction.objects.filter(edition_id=view['id'], action='approved')[:2])
    try:
        return len(actions) == 1 and bool(_receipt(actions[0], view['case_id']))
    except ValidationError:
        return False


def _authorized(conversation, case, state):
    if (conversation.persona != 'chidi' or not conversation.actor.is_active
            or str(case.pk) != state.get('case_id')
            or conversation.scope == 'project' and case.pk != conversation.case_id
            or (case.tenant, case.synthetic) != (conversation.case.tenant, conversation.case.synthetic)):
        raise PermissionDenied
    row = reports.source(conversation.actor, case.pk, state['edition'])
    if (row.kind, row.period, row.version) != (state['kind'], state['period'], state['version']):
        raise PermissionDenied
    # This also applies the current invoice and underlying record restrictions.
    view = reports.read(conversation.actor, row)
    approvals = [a for a in row.actions.all() if a.action == 'approved']
    if view['state'] != 'approved' or len(approvals) != 1:
        raise ValidationError('Choose a version with a recorded approval.')
    approval = approvals[0]
    receipt = _receipt(approval, case.pk)
    proof = digest(['finance-signed-copy/1', str(conversation.pk), conversation.actor_id, str(case.pk),
                    row.kind, row.period, row.pk, row.version, approval.pk, receipt])
    return approval, receipt, proof


def current(conversation, case, state):
    approval, _, proof = _authorized(conversation, case, state)
    return state.get('approval') == approval.pk and state.get('proof') == proof


def _read(conversation, case, state, receipt):
    try:
        # A historical request can never fall back to recomputing a workbook from current inputs.
        data = report_export.verified_copy(receipt)
    except (OSError, KeyError) as exc:
        raise ValidationError('The published workbook could not be verified.') from exc
    if not current(conversation, case, state):
        raise PermissionDenied
    return data


def handle(conversation, case, request, key):
    kind, month, number = request['kind'], request['period'], request.get('signed_version')
    rows = ReportEdition.objects.filter(case=case, kind=kind, period=month)
    if number:
        rows = rows.filter(version=number)
    selected = rows.order_by('-version').values_list('pk', 'version').first()
    title = f"{TITLES[kind]} · {language.month_label(month)}"
    state = dict(case_id=str(case.pk), kind=kind, period=month, key=str(key), stage='proof_unavailable',
                 signed_version=number or 0)
    try:
        if not selected:
            raise ValidationError('No matching version.')
        edition, number = selected
        target = dict(state, stage=ACTION, edition=edition, version=number)
        approval, receipt, proof = _authorized(conversation, case, target)
        target.update(approval=approval.pk, proof=proof)
        _read(conversation, case, target, receipt)
    except (PermissionDenied, Http404, ValidationError):
        return Reply('I couldn’t verify a signed copy for this request. Check the workspace, month and version. '
                     'I haven’t substituted another workbook.', state=state, title=title, status='Copy unavailable',
                     suggestions=['Show my latest reports'])
    when = approval.created_at.astimezone(language.ZONE).strftime('%d %B %Y at %H:%M WAT')
    file = link('Download signed copy · v' + str(number), f'/api/v1/assistant/turns/{key}/download', True)
    source = dict(label='Finance approval · v' + str(number), url=file['url'],
                  record={'field': 'finance_report_approval', 'pk': approval.pk})
    return Reply(f'{workspace_name(case)} · {title} · v{number}\n\nFinance approved this workbook '
                 f"{'as provisional, with some inputs not in, ' if approval.payload.get('provisional') else ''}on {when}. "
                 'I verified the saved copy against its approval record. It preserves the figures at sign-off. '
                 'Later records may differ.', state=target, title=title + ' · v' + str(number),
                 status='Historical signed copy', links=[file], sources=[source],
                 suggestions=['Show my latest reports', 'Check report inputs again'])


def download(conversation, case, state):
    approval, receipt, proof = _authorized(conversation, case, state)
    if approval.pk != state.get('approval') or proof != state.get('proof'):
        raise PermissionDenied
    data = _read(conversation, case, state, receipt)
    return f"{state['kind']}-{state['period']}-v{state['version']}-signed.xlsx", data

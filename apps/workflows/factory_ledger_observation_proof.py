"""Private file provenance for one supplied incumbent observation."""
from dataclasses import dataclass
import hashlib
import json
import logging
import re
import secrets

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone

from adapters import case_uploads
from adapters.hrfinance import timestamp
from apps.core.models import Audit
from apps.core.services import add_evidence, event
from apps.finance import ledger, ledger_check_facts as facts, month_books
from apps.identity.services import require
from . import factory, factory_ledger as flow
from .factory_ppe_opening import pdf_bytes
from .models import FactoryWork


ATTACHED = 'factory.ledger_observation_proof_attached'
BASIS = 'factory.ledger_observation_basis'
READ, FILE = 'quickbooks_read', 'proof_file'
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Proof:
    name: str
    key: str
    size: int
    sha256: str


def proof_name(name):
    name = name.replace('\\', '/').rsplit('/', 1)[-1]
    if not name.lower().endswith(('.png', '.pdf')) or len(name)>160 or any(ord(value)<32 for value in name):
        raise ValidationError('Choose one PNG or PDF proof with a valid filename.')
    return name


def proof_bytes(file):
    if file is None or not 0<file.size<=case_uploads.LIMIT:
        raise ValidationError('Choose one PNG or PDF proof file up to 5 MiB.')
    name = proof_name(file.name)
    if name.lower().endswith('.pdf'):
        return pdf_bytes(file)
    data = file.read(case_uploads.LIMIT + 1)
    if (len(data)!=file.size or not data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
            or not data.endswith(b'\x00\x00\x00\x00IEND\xae\x42\x60\x82')):
        raise ValidationError('Choose a valid PNG screenshot.')
    return name, data


def key_prefix(work, check):
    return f'ledger-observation-{work.pk}-{check.pk}-'


def record(actor, work_id, revision, case_revision, target, evidence, outcome, uploaded):
    """The server decides whether a proof file is needed: only when QuickBooks was not read for this exact reference, never on the client's word."""
    if outcome not in {'found','not_found','unknown','multiple'}:
        raise ValidationError('Select the exact outcome described in the structured observation.')
    key = None
    try:
        with transaction.atomic(durable=True):
            work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case','source_head').get(
                pk=work_id, definition=flow.DEFINITION)
            factory.access(actor,work.case,'ledger.verify',flow.DEFINITION)
            require(actor,work.case,'evidence.add')
            seen = facts.amount(work.case,flow.lineage(work))
            if uploaded is None and seen is None:
                raise ValidationError('QuickBooks couldn’t be read for this reference, so attach one PNG or PDF proof of the record.')
            name, data = proof_bytes(uploaded) if uploaded is not None else (None, None)
            check = flow.command(actor,work.pk,revision,case_revision,'observe',target,evidence,outcome=outcome)
            key = key_prefix(work,check) + secrets.token_hex(24) if data is not None else None
            event(actor,work.case,BASIS,work=work.pk,lineage=check.lineage_id,check=check.pk,
                  basis=READ if seen else FILE,read_at=seen and seen['at'],amount=seen and seen['value'],currency=seen and seen['currency'])
            if data is not None:
                event(actor,work.case,ATTACHED,work=work.pk,source_head=work.source_head_id,lineage=check.lineage_id,
                      check=check.pk,observation_evidence=check.evidence_id,observation_sha256=check.evidence.sha256,
                      name=name,storage_key=key,sha256=hashlib.sha256(data).hexdigest(),size=len(data))
                case_uploads.put(key,data)
        return check
    except Exception as exc:
        if key:
            try:
                if not Audit.objects.filter(action=ATTACHED,data__storage_key=key).exists():
                    case_uploads.discard_unbound(key)
            except (DatabaseError,OSError,ValidationError):
                LOGGER.warning('Private observation proof for work %s needs storage reconciliation',work_id)
        if isinstance(exc,OSError):
            raise ValidationError('Private proof storage is unavailable. Try again later.') from exc
        raise


def confirm_month(actor, work_id, revision, case_revision):
    """Chidi's own reading of the whole month is the observation: recorded as found through the native check, never for incomplete books.

    The reading Chidi stored is what the check rests on; the observation names it and carries the time Chidi read. The independence and
    permission rules are the native service's, unchanged: someone else reviews it."""
    with transaction.atomic(durable=True):
        work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case','source_head').get(
            pk=work_id, definition=flow.DEFINITION)
        factory.access(actor,work.case,'ledger.verify',flow.DEFINITION)
        require(actor,work.case,'evidence.add')
        lineage = flow.lineage(work)
        reading = month_books.month_reading(flow.match(work,lineage,actor)) if lineage else None
        if reading is None:
            raise ValidationError('This check is not Chidi’s reading of a month, so there is nothing to confirm here.')
        month = reading['month']
        if not reading['complete']:
            raise ValidationError(f'Chidi’s reading of the {month} books is not complete, so it can’t be confirmed. Read the books again from the monthly reports page.')
        _, rules = ledger.config(work.case, ledger.RULES)
        at = timestamp(reading['checked_at'])
        if (timezone.now() - at).total_seconds() > rules['max_age_seconds']:
            raise ValidationError(f'Chidi’s reading of the {month} books is older than the ledger check rules allow. Read the books again from the monthly reports page.')
        source = lineage.payload
        value = {key: source[key] for key in ('provider', 'realm', 'entity', 'source_reference', 'target_reference', 'transaction_date',
                                              'accounting_period', 'treatment_evidence_id')}
        value.update(state='found', observed_at=reading['checked_at'], incumbent_version=f'chidi-reading-{reading["evidence"].pk}')
        saved = add_evidence(actor, work.case_id, 'quickbooks_verification', json.dumps(value, sort_keys=True),
                             f'chidi:quickbooks-month-confirmed:{reading["evidence"].pk}', case_revision)
        work.case.refresh_from_db(fields=['revision'])
        check = flow.command(actor,work.pk,revision,work.case.revision,'observe',lineage.pk,saved.pk,outcome='found')
        event(actor,work.case,BASIS,work=work.pk,lineage=check.lineage_id,check=check.pk,basis=READ,read_at=reading['checked_at'],
              amount=None,currency=None,reading=reading['evidence'].pk)
        return check


def basis_for(work, check):
    """How this check was backed: a QuickBooks read (with its time and figure) or a proof file; None for a check made before this was recorded."""
    return Audit.objects.filter(case=work.case,action=BASIS,data__work=work.pk,data__lineage=check.lineage_id,data__check=check.pk
        ).values_list('data',flat=True).first()


def attachment_for(actor, work, check):
    factory.access(actor,work.case,'factory.read',flow.DEFINITION)
    pin = Audit.objects.filter(case=work.case,action=ATTACHED,actor_id=check.actor_id,data__work=work.pk,
        data__source_head=work.source_head_id,data__lineage=check.lineage_id,data__check=check.pk,
        data__observation_evidence=check.evidence_id,data__observation_sha256=check.evidence.sha256
    ).values_list('data',flat=True).first()
    if not pin:
        return None
    lineage = flow.match(work,flow.lineage(work),actor)
    if check.lineage_id!=lineage.pk:
        return None
    flow.readable(lineage.actor,work.case)
    require(lineage.actor,work.case,'ledger.capture')
    flow.readable(check.actor,work.case)
    require(check.actor,work.case,'ledger.verify')
    require(check.actor,work.case,'evidence.add')
    if actor.pk!=check.actor_id:
        ledger.authority(actor,check)
    key = pin.get('storage_key')
    size = pin.get('size')
    digest = pin.get('sha256')
    name = pin.get('name')
    if (not isinstance(key,str) or not re.fullmatch(re.escape(key_prefix(work,check))+r'[0-9a-f]{48}',key)
            or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest)
            or type(size) is not int or not 0<size<=case_uploads.LIMIT
            or not isinstance(name,str) or proof_name(name)!=name):
        return None
    return Proof(name,key,size,digest)

"""PSL's organisation-scoped QuickBooks grant. Tokens never enter workflow evidence or the browser."""
import base64
from datetime import timedelta
import hashlib
import json
import os
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from adapters import intuit_oauth as provider
from adapters.quickbooks_online import ID
from apps.core.models import Audit
from apps.core.services import event
from apps.identity import primary_roles, teams
from apps.policy.organisation_rules import current_set
from .intuit_models import IntuitConnection
from .report_models import ReportLedgerReading

CALLBACK = '/api/v1/integrations/quickbooks/callback'
SETUP = '/setup/accounting-connection'


def options():
    environment = os.getenv('PSL_QBO_ENVIRONMENT', '')
    return {
        'environment': environment,
        'tenant': os.getenv('PSL_QBO_TENANT', 'psl'),
        'synthetic': os.getenv('PSL_QBO_SYNTHETIC', '0') == '1',
        'client': os.getenv('PSL_QBO_CLIENT_ID', ''),
        'secret': os.getenv('PSL_QBO_CLIENT_SECRET', ''),
        'realm': os.getenv('PSL_QBO_REALM_ID', ''),
        'redirect': os.getenv('PSL_QBO_REDIRECT_URI', ''),
    }


def token_roots():
    current = os.getenv('PSL_QBO_TOKEN_KEY', '')
    old = [k.strip() for k in os.getenv('PSL_QBO_TOKEN_KEY_FALLBACKS', '').split(',') if k.strip()]
    if not current and not old:
        return []
    keys = [current, *old]
    if (len(keys) > 8 or any(len(key.strip()) < 32 or key in (settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS)
                             for key in keys)):
        raise ValidationError('Configure independent QuickBooks vault keys of at least 32 characters.')
    return keys


def use_legacy_vault():
    if token_roots():
        return False
    if settings.ENVIRONMENT != 'development':
        raise ValidationError('Set PSL_QBO_TOKEN_KEY before storing accounting credentials.')
    return True


def ready(cfg):
    try:
        legacy = use_legacy_vault()
        if cfg['environment'] == 'production' and (
                settings.DEBUG or settings.ENVIRONMENT != 'production' or legacy):
            return False
        url = urlsplit(cfg['redirect'])
        origin = f'{url.scheme}://{url.netloc}'
        return bool(cfg['client'] and cfg['secret'] and ID.fullmatch(cfg['realm']) and
                    cfg['environment'] in ('production', 'sandbox') and
                    not (cfg['environment'] == 'production' and cfg['synthetic']) and
                    url.scheme == 'https' and origin in settings.CSRF_TRUSTED_ORIGINS and
                    cfg['redirect'] == origin + CALLBACK)
    except (ValueError, ValidationError):
        return False


def fingerprint(cfg):
    keys = ('environment', 'tenant', 'synthetic', 'client', 'realm', 'redirect')
    return hashlib.sha256(json.dumps([cfg[key] for key in keys]).encode()).hexdigest()


def home_for(cfg):
    organisation = current_set(cfg['tenant'], cfg['synthetic'])
    if not organisation:
        raise PermissionDenied
    return organisation.home


def administrator(actor, cfg):
    home = home_for(cfg)
    if not actor.is_authenticated or not actor.is_active or not teams.memberships(actor).filter(
            case=home, role='admin', mode='lead').exists() or not primary_roles.is_admin(actor, home):
        raise PermissionDenied
    return home


def vault(row, *, legacy=False):
    # Domain-separated keys bind the encrypted bundle to its original home and grant.
    context = f'{row.home_id}:{row.generation}'
    keys = (settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS) if legacy else token_roots()
    salt = 'psl.intuit.token-vault.v1' if legacy else 'psl.intuit.token-vault.v2'
    if not keys and not legacy and settings.ENVIRONMENT != 'production':
        # Non-production sandbox/test environments without PSL_QBO_TOKEN_KEY use an
        # isolated development salt; production always fails closed in token_roots()/ready().
        keys = (settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS)
        salt = 'psl.intuit.token-vault.v2-dev-sandbox'
    if not keys:
        raise ValidationError('The dedicated QuickBooks vault key is unavailable.')
    return MultiFernet([Fernet(base64.urlsafe_b64encode(salted_hmac(
        salt, context, secret=key, algorithm='sha256').digest())) for key in keys])


def unseal(row):
    try:
        legacy = not row.sealed_tokens.startswith('v2.')
        encrypted = row.sealed_tokens if legacy else row.sealed_tokens[3:]
        return json.loads(vault(row, legacy=legacy).decrypt(encrypted.encode()))
    except (InvalidToken, ValueError):
        raise ValidationError('The stored connection needs its original encryption key.') from None


def seal(row, tokens):
    legacy = use_legacy_vault()
    return ('' if legacy else 'v2.') + vault(row, legacy=legacy).encrypt(json.dumps(tokens).encode()).decode()


@transaction.atomic
def reencrypt_connection(pk):
    """Lock one grant against refresh. Preserve generation and both provider expiry times."""
    if not token_roots():
        raise ValidationError('Configure PSL_QBO_TOKEN_KEY before rotating stored grants.')
    row = IntuitConnection.objects.select_for_update().get(pk=pk)
    if row.sealed_tokens:
        row.sealed_tokens = seal(row, unseal(row))
        row.save(update_fields=['sealed_tokens'])
        return True
    return False


def store_tokens(row, issued):
    access, refresh, access_life, refresh_life = issued
    row.sealed_tokens = seal(row, [access, refresh])
    now = timezone.now()
    row.access_until, row.refresh_until = now + access_life, now + refresh_life


def live_status(row, cfg):
    if row and row.status == 'connected' and (
            row.configuration != fingerprint(cfg) or row.refresh_until <= timezone.now()):
        return 'reconnect_required'
    return row.status if row else 'disconnected'


def reader(actor, cfg):
    """An Admin may change the connection; any active member of the home may read its status."""
    try:
        return administrator(actor, cfg), True
    except PermissionDenied:
        home = home_for(cfg)
        if actor.is_authenticated and actor.is_active and teams.memberships(actor).filter(case=home).exists():
            return home, False
        raise


def person(audit):
    return (audit.actor.get_full_name() or audit.actor.get_username()).strip() if audit else None


def last_reads(home):
    """When each kind of QuickBooks read last finished, from the invoice-read audit and the report readings."""
    tenant = dict(case__tenant=home.tenant, case__synthetic=home.synthetic)
    invoices = Audit.objects.filter(action='ledger.qbo.completed', **tenant).order_by('-id').first()
    lanes = {}
    for lane in ('company', 'receivables'):
        reading = ReportLedgerReading.objects.filter(case=home, lane=lane).order_by('-pk').first()
        if reading and 'error' not in reading.payload:
            lanes[lane] = {'at': reading.created_at, 'through': str(reading.payload['through']) if reading.payload.get('through') else None}
    return {'invoices': {'at': invoices.created_at, 'through': None} if invoices else None,
            'company': lanes.get('company'), 'receivables': lanes.get('receivables')}


def describe(actor, *, include_refresh=False):
    cfg = options()
    home, manage = reader(actor, cfg)
    row = IntuitConnection.objects.filter(home=home).first()
    fields = {'environment': 'PSL_QBO_ENVIRONMENT', 'redirect': 'PSL_QBO_REDIRECT_URI',
              'client': 'PSL_QBO_CLIENT_ID', 'secret': 'PSL_QBO_CLIENT_SECRET', 'realm': 'PSL_QBO_REALM_ID'}
    missing = [name for key, name in fields.items() if not cfg[key]]
    status = live_status(row, cfg)
    audits = Audit.objects.filter(case=home).select_related('actor').order_by('-id')
    connected = audits.filter(action='finance.intuit_connected').first() if status != 'disconnected' else None
    disconnected = audits.filter(action='finance.intuit_disconnected').first() if status == 'disconnected' else None
    return {'configured': ready(cfg), 'status': status, 'can_manage': manage,
            'organisation': home.tenant, 'environment': cfg['environment'] or None,
            'company_ending': cfg['realm'][-4:] if ID.fullmatch(cfg['realm']) else None,
            'redirect_uri': cfg['redirect'] if manage and cfg['redirect'].startswith('https://') else None,
            'missing': missing if manage else [], 'invoice_read_binding': 'psl-oauth',
            'sample': cfg['synthetic'],
            'company_name': (row.company_name or None) if row and status != 'disconnected' else None,
            'connected_by': person(connected), 'connected_at': connected.created_at if connected else None,
            # The current public STATUS schema is closed. Opt in only for the extended service projection.
            **({'refresh_until': row.refresh_until if row and status == 'connected' else None} if include_refresh else {}),
            'access_until': row.access_until if row and status == 'connected' else None,
            'waiting_at_intuit': bool(manage and row and row.pending_until and row.pending_until > timezone.now() and
                                      row.pending_actor_id == actor.pk and status in ('disconnected', 'reconnect_required')),
            'disconnected_by': person(disconnected), 'disconnected_at': disconnected.created_at if disconnected else None,
            'reads': last_reads(home) if status != 'disconnected' else None}


def clear_pending(row):
    row.state_hash = row.session_hash = row.pending_configuration = ''
    row.pending_actor = row.pending_until = None


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@transaction.atomic
def start(request):
    cfg = options()
    home = administrator(request.user, cfg)
    if not ready(cfg) or not request.session.session_key:
        raise ValidationError('Set the Intuit connection details in Railway before connecting.')
    row, _ = IntuitConnection.objects.select_for_update().get_or_create(home=home)
    if live_status(row, cfg) not in ('disconnected', 'reconnect_required') or (
            row.sealed_tokens and row.configuration != fingerprint(cfg)):
        raise ValidationError('Disconnect the existing company using its original settings first.')
    state = secrets.token_urlsafe(32)
    row.state_hash = digest(state)
    row.session_hash = digest(request.session.session_key)
    row.pending_actor = request.user
    row.pending_until = timezone.now() + timedelta(minutes=10)
    row.pending_configuration = fingerprint(cfg)
    row.save()
    event(request.user, home, 'finance.intuit_consent_started')
    return provider.authorize(cfg['client'], cfg['redirect'], state)


@transaction.atomic
def complete(request):
    cfg = options()
    home = administrator(request.user, cfg)
    row = IntuitConnection.objects.select_for_update().filter(home=home).first()
    values = request.GET
    state = values.get('state', '')
    session = request.session.session_key
    if (not ready(cfg) or not session or not row or len(state) != 43 or len(values.getlist('state')) != 1 or
            row.pending_actor_id != request.user.pk or row.pending_configuration != fingerprint(cfg) or
            not row.pending_until or row.pending_until <= timezone.now() or
            not secrets.compare_digest(digest(state), row.state_hash) or
            not secrets.compare_digest(digest(session), row.session_hash)):
        return 'invalid'
    clear_pending(row)
    row.save()
    if values.get('error') == 'access_denied':
        return 'cancelled'
    code = values.get('code', '')
    if ('error' in values or len(values.getlist('code')) != 1 or not 0 < len(code) <= 4096 or
            values.getlist('realmId') != [cfg['realm']]):
        return 'invalid'
    try:
        issued = provider.tokens(cfg['client'], cfg['secret'], {
            'grant_type': 'authorization_code', 'code': code, 'redirect_uri': cfg['redirect']})
    except provider.ProviderError:
        event(request.user, home, 'finance.intuit_exchange_failed')
        return 'failed'
    row.generation = uuid4()
    row.configuration = fingerprint(cfg)
    store_tokens(row, issued)
    try:
        row.company_name = provider.verify_company(cfg['environment'], cfg['realm'], issued[0])
    except provider.ProviderError:
        row.status = 'revocation_pending'
        row.save()
        event(request.user, home, 'finance.intuit_company_unverified')
        return 'failed'
    row.status = 'connected'
    row.save()
    event(request.user, home, 'finance.intuit_connected', **_consent_identity(home, cfg, row))
    return 'connected'


def _consent_identity(home, cfg, row):
    """Retain the reading identity across client changes without storing provider credentials."""
    from . import report_ledger
    return dict(generation=str(row.generation), company=report_ledger.company_key(cfg),
                grant=report_ledger.grant_tag(home, row))


def disconnect(actor):
    cfg = options()
    home = administrator(actor, cfg)
    # Disable reads and invalidate pending consent before contacting Intuit.
    with transaction.atomic():
        row = IntuitConnection.objects.select_for_update().filter(home=home).first()
        if not row:
            return
        clear_pending(row)
        if row.sealed_tokens:
            row.status = 'revocation_pending'
        row.save()
        if not row.sealed_tokens:
            return
        generation = row.generation
    with transaction.atomic():
        row = IntuitConnection.objects.select_for_update().get(home=home)
        if row.generation != generation or row.status != 'revocation_pending':
            return
        if not ready(cfg) or row.configuration != fingerprint(cfg):
            raise ValidationError('Restore the original Intuit settings to finish disconnecting.')
        try:
            provider.revoke(cfg['client'], cfg['secret'], unseal(row)[1])
        except provider.ProviderError:
            raise ValidationError('Reads are paused. Retry disconnect to confirm revocation with Intuit.') from None
        identity = _consent_identity(home, cfg, row)
        row.sealed_tokens = row.configuration = row.company_name = ''
        row.access_until = row.refresh_until = None
        row.status = 'disconnected'
        row.save()
        event(actor, home, 'finance.intuit_disconnected', **identity)


def managed_row(case, binding, *, lock=False):
    cfg = options()
    if (not ready(cfg) or (case.tenant, case.synthetic) != (cfg['tenant'], cfg['synthetic']) or
            (binding['environment'], binding['realm']) != (cfg['environment'], cfg['realm'])):
        raise ValidationError('The company does not match the current accounting connection.')
    rows = IntuitConnection.objects.select_for_update() if lock else IntuitConnection.objects
    row = rows.filter(home=home_for(cfg)).first()
    if live_status(row, cfg) != 'connected':
        raise ValidationError('Connect the company in Setup before reading an invoice.')
    return cfg, row


def access_token(case, binding, generation, *, deadline=None):
    with transaction.atomic():
        cfg, row = managed_row(case, binding, lock=True)
        if str(row.generation) != generation:
            raise ValidationError('Connection changed. Reserve a new read.')
        access, refresh = unseal(row)
        if row.access_until > timezone.now() + timedelta(seconds=60):
            return access
        try:
            issued = provider.tokens(cfg['client'], cfg['secret'],
                                     {'grant_type': 'refresh_token', 'refresh_token': refresh}, deadline=deadline)
        except provider.ProviderError as exc:
            if exc.code != 'invalid_grant':
                raise ValidationError('Intuit is unavailable. Check the read before trying again.') from None
            row.status = 'reconnect_required'
            row.save(update_fields=['status'])
        else:
            store_tokens(row, issued)
            row.save(update_fields=['sealed_tokens', 'access_until', 'refresh_until'])
            return issued[0]
    raise ValidationError('Reconnect the company in Setup.')

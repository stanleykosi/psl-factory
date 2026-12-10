"""Client-safe weekly facts with private, dated references for the project reviewer."""
import json
from collections import Counter

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.models import Audit
from apps.core.services import add_evidence, event
from apps.identity.services import require
from . import activity_feeds, planning, planning_agreement
from .models import Baseline, BaselineAdoption

PROTOCOL = 'pmo-weekly-client-content/v2'
SOURCE = 'psl:weekly-client-draft/v2'
TOPICS = ('status', 'risks', 'timeline', 'next_steps', 'scope', 'dependencies')
REVIEW_TOPICS = TOPICS


def signed_scope(case):
    baseline = Baseline.objects.filter(case=case).first()
    if not baseline or not baseline.signed_id:
        return None
    adoption = BaselineAdoption.objects.filter(revision__dossier__case=case, response__evidence_id=baseline.signed_id,
        after__plan_id=baseline.plan_id).select_related('response__receipt__publication__version', 'response__sent__version').first()
    if adoption:
        version = adoption.response.document_version
        if version.audience == 'client' and version.document.case_id == case.pk:
            return version
    return None


def brief(text, limit=300):
    """10 Dec 2026: a weekly update gives one or two lines of the signed scope, not the whole of it."""
    import re
    text = ' '.join(text.split())
    if len(text) <= limit:
        return text
    out = ''
    for sentence in re.split(r'(?<=[.!?])\s+', text)[:2]:
        if len(out) + len(sentence) > limit:
            break
        out = f'{out} {sentence}'.strip()
    return out or text[:limit].rsplit(' ', 1)[0] + '…'


def facts(actor, case, inputs, snapshot, objective='', dependencies=''):
    from apps.workflows.factory_reporting import input_rows
    from .reporting import client_safe_values
    start, end = input_rows(case, inputs)
    values = client_safe_values(snapshot, start, end, end)
    pins = {'start': start.isoformat(), 'end': end.isoformat(), 'trackers': []}
    sources = activity_feeds.review_sources(actor, case)
    for feed in sources:
        if feed['state'] == 'unavailable' or not feed['snapshot_id']:
            continue
        snap = activity_feeds.ActivitySnapshot.objects.filter(feed_id=feed['id'], captured_at__gte=start,
            captured_at__lt=end, pk__lte=feed['snapshot_id']).order_by('-captured_at').first()
        if not snap and feed.get('last_success') and feed['last_success'] >= start:
            snap = activity_feeds.ActivitySnapshot.objects.filter(
                feed_id=feed['id'], captured_at__lt=end, pk__lte=feed['snapshot_id'],
            ).order_by('-captured_at').first()
        if not snap:
            continue
        pins['trackers'].append({'feed': feed['id'], 'snapshot': snap.pk, 'at': snap.captured_at.isoformat(),
                                 'kind': feed['kind'], 'fingerprint': snap.fingerprint})
        if feed['kind'] == 'jira':
            counts = Counter(row.get('category') for row in snap.rows)
            total = len(snap.rows)
            noun = 'task' if total == 1 else 'tasks'
            values['status'] += (f" On {snap.captured_at:%d %b}, Engineering recorded {total} shareable {noun}, "
                                 f"including {counts['done']} marked complete.")
        else:
            values['status'] += f" Support tracked {len(snap.rows)} items at its {snap.captured_at:%d %b} check."
    signed = signed_scope(case)
    if signed:
        pins['signed_version'] = signed.pk
        scope = brief(signed.fields.get('scope', {}).get('text', ''))
        if scope:
            values['scope'] = scope
    packet = planning.latest(case, 'packet')
    if packet and (objective or dependencies):
        require(actor, case, 'planning.read')
        packet, _ = planning.packet(case, packet.pk)
        pins['plan'] = {'packet': packet.pk, **planning_agreement.pin(case, packet)}
        if objective:
            values['scope'] = objective
        if dependencies:
            values['dependencies'] = dependencies
    elif objective or dependencies:
        raise ValidationError('Attach the agreed plan before adding its client-facing objectives or dependencies.')
    return pins, {key:values[key] for key in TOPICS}


def save(actor, case, pins, sections):
    if set(sections) != set(TOPICS) or any(not isinstance(v,str) or not v.strip() or len(v)>10000 for v in sections.values()):
        raise ValidationError('Each client section needs a short statement or an explanation of the missing information.')
    body = json.dumps({'protocol':PROTOCOL, 'sources':pins, 'sections':sections}, sort_keys=True)
    evidence = add_evidence(actor, case.pk, 'agent_private_report_content', body, SOURCE)
    event(actor, case, 'report.weekly_sources_selected', evidence=evidence.pk, sha256=evidence.sha256)
    return evidence


def verified(case, evidence, data):
    if evidence.source != SOURCE or not Audit.objects.filter(case=case, actor_id=evidence.created_by_id,
            action='report.weekly_sources_selected', data={'evidence':evidence.pk,'sha256':evidence.sha256}).exists():
        raise ValidationError('Use a weekly draft prepared from this project’s recorded sources.')
    pins = data['sources']
    if pins.get('signed_version') and getattr(signed_scope(case), 'pk', None) != pins['signed_version']:
        raise ValidationError('The signed scope changed. Prepare the report again.')
    if 'plan' in pins:
        packet = planning.latest(case, 'packet')
        if not packet or {'packet':packet.pk, **planning_agreement.pin(case, packet)} != pins['plan']:
            raise ValidationError('The agreed plan changed. Review the client wording again.')
    allowed = {row['id']:row for row in activity_feeds.review_sources(evidence.created_by, case)}
    for pin in pins['trackers']:
        feed = allowed.get(pin['feed'])
        if not feed or not feed['snapshot_id'] or not activity_feeds.ActivitySnapshot.objects.filter(
                pk=pin['snapshot'], feed__case=case, feed_id=pin['feed'], fingerprint=pin['fingerprint']).exists():
            raise ValidationError('A cited tracker is no longer accessible. Review the weekly sources again.')
    return {key:{'text':data['sections'][key], 'evidence_ids':[evidence.pk]} for key in TOPICS}


def citations(actor, case, content):
    if not content or content.source != SOURCE:
        return []
    pins = json.loads(content.body)['sources']
    rows = [f"Project records for {pins['start'][:10]} through the reporting cutoff {pins['end'][:10]}."]
    if 'signed_version' in pins:
        rows.append(f"Signed client document version {pins['signed_version']}.")
    if 'plan' in pins:
        try:
            planning.readable(actor, case)
        except PermissionDenied:
            pass
        else:
            rows.append(f"Agreed plan file {pins['plan']['upload_id']} on planning packet {pins['plan']['packet']}.")
    visible = {feed['id'] for feed in activity_feeds.review_sources(actor, case) if feed['snapshot_id']}
    rows.extend(f"{p['kind'].title()} snapshot {p['snapshot']} recorded {p['at']}." for p in pins['trackers'] if p['feed'] in visible)
    return rows

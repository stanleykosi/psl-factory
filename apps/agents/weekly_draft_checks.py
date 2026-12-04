"""Keep checks of Tola's client wording attached to the exact PMO review."""
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.services import event
from apps.documents.contracts import digest
from apps.documents.controlled import validate_review
from apps.pmo.weekly_client_sources import REVIEW_TOPICS, SOURCE
from apps.policy.services import resolve
from apps.workflows import factory_reporting as reporting
from . import specialist_packets
from .specialist_models import SpecialistPacket


def written_source(work):
    if work.definition != reporting.DEFINITION:
        return None
    selection = reporting.source(work, work.execution_actor, current=False)['inputs']
    return work.weekly_writing.filter(status='ready', evidence_id=selection['content_id'],
        evidence__case_id=work.case_id, evidence__source=SOURCE).exclude(generation_id='').values_list('evidence_id', flat=True).first()


def matches(packet, source_id):
    return bool(source_id and packet.process == 'P41' and packet.members.filter(source_id=source_id).exists()
                and not packet.members.exclude(source_id=source_id).exists())


def queue_final_checks(work):
    """Let a configured coordinator finish while the lead reads the draft."""
    packets = SpecialistPacket.objects.filter(work=work, consumed_at=None, superseded_by=None).exclude(
        coordinator_model='').exclude(coordination__phase='review')
    if not packets.exists():
        return
    source_id = written_source(work)
    for packet in packets:
        if matches(packet, source_id):
            try:
                result = specialist_packets.inspect(packet, work.execution_actor)
            except (ValidationError, PermissionDenied):
                continue
            if result['review_input']:
                packet.coordination.get_or_create(phase='review', defaults={'input_sha256': result['review_input']})


def can_decide(packet, observation):
    if observation['state'] == 'review':
        return True
    # A PMO lead may check the wording personally if an optional model check
    # failed. A project-mandated reading or coordination agreement still applies.
    if observation['state'] != 'unavailable':
        return False
    if packet.coordinator_model:
        # All three specialists must have finished and the failed final check
        # must refer to those exact readings. Preserve a required project policy.
        if (packet.members.exclude(status='ready').exists()
                or not packet.coordination.filter(phase='route', status='ready').exists()
                or not packet.coordination.filter(phase='review', status__in=('held', 'uncertain'),
                                                  input_sha256=observation['digest']).exists()):
            return False
    return (
            packet.work.case.synthetic and not packet.members.exclude(permission_id=None).exists()
            and resolve(specialist_packets.memory.COMPONENT, packet.work.case).status == 'MISSING'
            and not packet.members.filter(finding__in=('Source permission changed.', 'Private file receipt could not be confirmed.')).exists()
            and not packet.members.filter(status__in=('awaiting_route','queued','reading','storing')).exists())


def review_fingerprint(packet, result):
    if packet.coordinator_model and result['state'] == 'unavailable':
        phases = list(packet.coordination.order_by('phase').values_list('phase', 'status', 'input_sha256', 'output_sha256'))
        return digest([result['digest'], phases])
    return result['digest']


REVIEW_SECTIONS = {
    'status': ('Status', 'The client uses this update to judge how much work is complete.'),
    'risks': ('Risks', 'The client uses this update to decide which risks need attention.'),
    'timeline': ('Timeline', 'The client may plan around the dates in this update.'),
    'next_steps': ('Next steps', 'The client may rely on the actions and commitments in this update.'),
}


def flagged_record(source_id, reading, citations, finding=None):
    summary, _, remaining = reading.removeprefix('Working interpretation\n').partition('\n\nSource excerpts\n')
    _, _, questions = remaining.partition('\n\nOpen questions\n')
    sections = []
    cited = []
    for number, value in citations.items():
        if finding and finding['line'] != number:
            continue
        section, impact = REVIEW_SECTIONS[REVIEW_TOPICS[int(number) - 1]]
        sections.append(impact)
        cited.append(f'{section} (line {number}) · {value}')
    record = f'Flagged record · Weekly draft #{source_id}'
    lines = [record, *cited]
    if not cited:
        lines.append('The reviewer could not cite a supporting line in this draft.')
    if finding:
        kind = finding.get('kind')
        if not kind:  # Older checks stored a written finding only.
            problem = finding['issue']
        elif kind == 'unsupported':
            problem = 'The cited record does not support this reading.'
        else:
            problem = 'The reviewers disagree about what this record supports.'
        lines.append(f'What looks wrong · {problem} Reviewer’s reading: {summary.strip()}')
    else:
        lines.append(f'What looks wrong · {summary.strip()}')
        if questions.strip():
            lines.append('Still open · ' + ' '.join(questions.splitlines()))
    lines.append('Why it matters · ' + ' '.join(dict.fromkeys(sections or [
        'The client would receive a statement that PMO cannot verify from this draft.'])))
    return '\n'.join(lines)


def for_review(work, version):
    """Return only details about this project's outward wording, never unrelated readings."""
    source_id = written_source(work)
    if not source_id or not version:
        return None
    details, fingerprints = [], []
    blocked = False
    packets = SpecialistPacket.objects.filter(work=work, consumed_at=None, superseded_by=None).order_by('pk')
    for packet in packets:
        if not matches(packet, source_id):
            continue
        try:
            result = specialist_packets.inspect(packet, work.execution_actor, include_citations=True)
        except (PermissionDenied, ValidationError):
            return {'token': None, 'details': ['Project evidence or access changed. Refresh the source before approval.']}
        if result['state'] == 'ready':
            continue
        fingerprints.append([packet.pk, review_fingerprint(packet, result)])
        blocked |= not can_decide(packet, result)
        if result['state'] == 'waiting':
            details.append('Automated checks of the draft are still running.')
        if result['state'] == 'unavailable' and packet.coordinator_model:
            blocked = True
            details.append('Approval is waiting for the final automated cross-check of this draft.')
        for index, entry in enumerate(result['contributions'], 1):
            flags = [row for row in result['coordinator_findings'] if row['report'] == str(entry['task'])]
            if entry['status'] == 'ready' and entry['assessment'] == 'supported' and not flags:
                continue
            name = f'Source check {index}'
            if entry['status'] == 'ready':
                from adapters import case_uploads
                reading = packet.members.get(pk=entry['task'])
                try:
                    interpretation = case_uploads.read(reading).decode('utf-8')
                except (OSError, UnicodeError, ValidationError):
                    blocked = True
                    details.append(f'{name}: the saved source finding is unavailable. Restore access before approval.')
                else:
                    citations = result['citations'][reading.pk]
                    if entry['assessment'] != 'supported':
                        details.append(flagged_record(source_id, interpretation, citations))
                    details.extend(flagged_record(source_id, interpretation, citations, row) for row in flags)
            else:
                details.append(f'{name}: the automated check is {entry["status"]}. Check the figures and wording against the project records.')
        details.extend(f'Conflicting readings of {row["field"]}. Check that value against the source.' for row in result['disagreements'])
    if not fingerprints:
        return None
    return {'token': None if blocked else digest([work.pk, work.source_head_id, version.pk, fingerprints]),
            'details': list(dict.fromkeys(details)), 'fingerprints': fingerprints}


def final_checks(work, source_id):
    """Expose the recorded outcome to staff who can read this draft, even after delivery."""
    if not source_id:
        return []
    checks = []
    packets = SpecialistPacket.objects.filter(work=work, process='P41', superseded_by=None,
        members__source_id=source_id).exclude(coordinator_model='').distinct().order_by('pk')
    for packet in packets:
        if not matches(packet, source_id):
            continue
        phases = {row.phase: row for row in packet.coordination.all()}
        final = phases.get('review')
        failed = next((row for row in phases.values() if row.status in ('held', 'uncertain')), None)
        data = final.result if final and final.status == 'ready' else {}
        if failed:
            state, message = 'failed', failed.finding or 'The worker could not confirm the original model call.'
        elif final and final.status == 'ready':
            count = len(data['findings'])
            state, message = 'complete', f'Compared the specialist findings with their cited project records. Findings for PMO: {count}.'
        else:
            state, message = 'pending', 'Waiting for the specialist findings and their final comparison.'
        checks.append({'state':state, 'message':message, 'checked_at':data.get('checked_at'),
                       'generation':data.get('generation')})
    return checks


def record(actor, work, version, review, token):
    checks = for_review(work, version)
    if not checks:
        return
    if not token or token != checks['token']:
        raise ValidationError('Read the current source checks before approving this version.')
    for packet_id, fingerprint in checks['fingerprints']:
        event(actor, work.case, 'report.weekly_checks_reviewed', work=work.pk, head=work.source_head_id,
              version=version.pk, review=review.pk, packet=packet_id, fingerprint=fingerprint)


def accepted(work, packet, result):
    if not can_decide(packet, result):
        return None
    version = reporting.document(work)
    if not version:
        return None
    try:
        review = validate_review(work.case, version)
    except (ValidationError, PermissionDenied):
        return None
    approved = work.case.audit.filter(actor_id=review.actor_id, action='report.weekly_checks_reviewed',
        data={'work':work.pk, 'head':work.source_head_id, 'version':version.pk, 'review':review.pk,
              'packet':packet.pk, 'fingerprint':review_fingerprint(packet, result)}).exists()
    return review.actor_id if approved else None

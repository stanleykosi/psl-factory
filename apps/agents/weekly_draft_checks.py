"""Keep checks of Tola's client wording attached to the exact PMO review."""
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.services import event
from apps.documents.contracts import digest
from apps.documents.controlled import validate_review
from apps.pmo.weekly_client_sources import REVIEW_TOPICS
from apps.pmo import weekly_record_check
from apps.policy.services import resolve
from apps.workflows import factory_reporting as reporting
from . import specialist_packets
from .specialist_models import SpecialistPacket


def written_source(work):
    if work.definition != reporting.DEFINITION:
        return None
    selection = reporting.source(work, work.execution_actor, current=False)['inputs']
    return selection['content_id']


def matches(packet, source_id):
    return bool(source_id and packet.process == 'P41' and packet.members.filter(source_id=source_id).exists()
                and not packet.members.exclude(source_id=source_id).exists())


def queue_final_checks(work, sources, profile):
    """Let a configured coordinator finish while the lead reads the draft."""
    from apps.workflows.models import HumanTask
    version = reporting.document(work)
    if not version or not HumanTask.objects.filter(version=version, status='open').exists():
        return
    source_id = written_source(work)
    child = work.activities.filter(kind='ACT04', status='succeeded').order_by('-pk').first()
    if child and source_id:
        current = specialist_packets.schedule(work, child, 'P41', sources, profile, weekly_content_only=True)
        if current:
            stale = SpecialistPacket.objects.filter(work=work, process='P41', consumed_at=None,
                superseded_by=None, members__source_id=source_id).exclude(pk=current.pk).distinct()
            for old in stale:
                if matches(old, source_id):
                    old.superseded_by = current
                    old.save(update_fields=['superseded_by'])
    packets = SpecialistPacket.objects.filter(work=work, consumed_at=None, superseded_by=None).exclude(
        coordinator_model='').exclude(coordination__phase='review')
    if not packets.exists():
        return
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
    'scope': ('Scope', 'The client may expect work outside the agreed deliverables.'),
    'dependencies': ('Dependencies', 'An omitted or incorrect dependency can affect the client’s delivery plans.'),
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


def section_results(work, packet, evidence):
    from . import specialist_coordination
    final = packet.coordination.filter(phase='review', status='ready').first()
    checked = (final.result or {}).get('section_review', {}) if final else {}
    verdicts = checked.get('verdicts', {})
    if checked.get('signature') != evidence['signature'] or set(verdicts) != set(REVIEW_TOPICS):
        return False, ['Approval needs a current check of all six sections against the project records and the agreed plan.']
    try:
        specialist_packets.memory.permission(work, 'A06', 'P41', 'plan', packet.coordinator_model)
    except PermissionDenied:
        return False, ['The project’s permission to use the agreed plan for this check has changed.']
    if not specialist_coordination.source_authorised(work):
        return False, ['This project’s final comparison permission has changed.']
    citations = checked['citations']
    if any(verdicts[topic] == 'conflict' for topic in citations):
        try:
            evidence = weekly_record_check.material(work, work.execution_actor, with_file=True)
        except (OSError, PermissionDenied, ValidationError):
            return False, ['The cited plan file could not be read. Restore the confirmed file before approval.']
        if evidence['signature'] != checked['signature'] or not set(citations.values()) <= evidence['agreed_plan'].keys():
            return False, ['The cited plan has changed. Run a fresh check before approval.']
    messages = []
    for topic in REVIEW_TOPICS:
        label, impact = REVIEW_SECTIONS[topic]
        verdict, line = verdicts[topic], citations.get(topic)
        if verdict == 'silent':
            messages.append(f'{label} · The plan is silent and the draft identifies the missing information.')
        elif verdict == 'ok':
            source = f'the agreed plan, line {line}' if line else 'the project records'
            messages.append(f'{label} · Checked against {source}.')
        else:
            record = evidence['sections'][topic]
            basis = record['project_record']
            if topic in ('scope', 'dependencies'):
                basis = f"Agreed plan file #{checked['plan']['upload_id']}"
            if line:
                basis += f", line {line} · {evidence['agreed_plan'][line]}"
            issue = 'The cited evidence contradicts this text.' if verdict == 'conflict' else 'The evidence does not support this text.'
            messages.append(f"{label} · {record['draft']}\nRecord · {basis}\nWhat looks wrong · {issue}\nWhy it matters · {impact}\nReturn the draft for correction before approving.")
    return all(value in ('ok', 'silent') for value in verdicts.values()), messages


def not_set_up(work):
    """Why the automated plan check cannot run for this project at all, in plain words, or None (9 Dec 2026).

    Design engineer decision, PSL to confirm. The check compares the six sections with the agreed plan through the project's
    specialist reading policy. A project with no agreed plan, or without that policy, can never produce one, so the PMO Lead
    reads the report against the project records and the approval records that the check was not run. Where the check can run it
    is still required in full.
    """
    from apps.pmo import planning, planning_agreement
    packet = planning.latest(work.case, 'packet')
    if not packet or not planning_agreement.latest(work.case, packet):
        return 'This project has no agreed plan yet, so the automated check of the scope and dependencies against the plan cannot run.'
    if not work.case.synthetic and resolve(specialist_packets.memory.COMPONENT, work.case).status != 'ACTIVE':
        return 'Automated source checks are not switched on for this project, so the check against the agreed plan cannot run.'
    return None


def for_review(work, version, actor=None):
    """Return only details about this project's outward wording, never unrelated readings."""
    source_id = written_source(work)
    if not version:
        return None
    reason = not_set_up(work)
    if reason:
        return {'token': digest([work.pk, work.source_head_id, version.pk, 'not-run', reason]), 'fingerprints': [], 'not_run': reason,
                'details': [reason + ' Read the report against the project records yourself before you approve it.']}
    details, fingerprints = [], []
    try:
        if actor:
            from apps.pmo import planning
            planning.readable(actor, work.case)
        evidence = weekly_record_check.material(work, work.execution_actor)
    except (PermissionDenied, ValidationError) as exc:
        message = ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'The project and agreed plan must be available to the report reviewer.'
        return {'token': None, 'details': [message], 'fingerprints': []}
    blocked = False
    packets = SpecialistPacket.objects.filter(work=work, consumed_at=None, superseded_by=None).order_by('pk')
    for packet in packets:
        if not matches(packet, source_id):
            continue
        try:
            result = specialist_packets.inspect(packet, work.execution_actor, include_citations=True)
        except (PermissionDenied, ValidationError):
            return {'token': None, 'details': ['Project evidence or access changed. Refresh the source before approval.']}
        fingerprints.append([packet.pk, review_fingerprint(packet, result)])
        supported, messages = section_results(work, packet, evidence)
        blocked |= not supported
        details.extend(messages)
        blocked |= result['state'] != 'ready' and not can_decide(packet, result)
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
        return {'token': None, 'details': ['The six-section project and plan check has not completed. Run the weekly source checks before approval.'], 'fingerprints': []}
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
            if 'section_review' in data:
                verdicts = data['section_review']['verdicts']
                passed = sum(v in ('ok','silent') for v in verdicts.values())
                message = f'Checked all six sections against project records, including the agreed plan. {passed} of 6 supported.'
                if passed != 6:
                    state = 'failed'
            else:
                message += ' This earlier check did not verify all six sections against the agreed plan.'
        else:
            state, message = 'pending', 'Waiting for the specialist findings and their final comparison.'
        checks.append({'state':state, 'message':message, 'checked_at':data.get('checked_at'),
                       'generation':data.get('generation')})
    return checks


def record(actor, work, version, review, token):
    checks = for_review(work, version, actor)
    if not checks:
        return
    if not token or token != checks['token']:
        raise ValidationError('Read the current source checks before approving this version.')
    if checks.get('not_run'):
        event(actor, work.case, 'report.weekly_checks_not_run', work=work.pk, head=work.source_head_id, version=version.pk,
              review=review.pk, reason=checks['not_run'])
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

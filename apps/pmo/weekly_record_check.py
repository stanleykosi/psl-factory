"""Evidence for checking the actual six client sections before a weekly report is released."""
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from django.core.exceptions import ValidationError
from pypdf.errors import PdfReadError

from adapters import case_uploads, upload_text
from apps.agents.models import CaseUpload
from apps.documents.contracts import digest
from . import planning, planning_agreement, reporting, weekly_client_sources as weekly


class PlanFileError(ValidationError):
    """The confirmed file cannot supply readable evidence for this comparison."""


def section_records(work, actor, inputs, snapshot, sections):
    # Never use the writer's proposed objectives, dependencies or free-text notes as proof.
    pins, facts = weekly.facts(actor, work.case, inputs, snapshot)
    actions = snapshot['actions']
    milestones = snapshot['milestones']
    dates = [m.completed_at.date().isoformat() for m in milestones]
    if dates:
        facts['timeline'] += ' Recorded completion dates: ' + ', '.join(sorted(dates)) + '.'
    # Only expose client-safe dates and counts. A staff action description may contain private notes.
    due = [a.current.due_at.date().isoformat() for a in actions
           if a.current.due_at and a.current.status not in ('completed', 'cancelled')]
    facts['next_steps'] += ' Open commitment due dates on record: ' + (', '.join(sorted(due)) or 'none recorded') + '.'
    legacy = {'scope': reporting.CLIENT_SCOPE_COVERAGE, 'dependencies': reporting.CLIENT_DEPENDENCY_COVERAGE}
    return pins, {key: {'draft': sections[key]['text'] if key in sections else legacy[key],
                        'project_record': facts[key]} for key in weekly.TOPICS}


def material(work, actor, *, with_file=False):
    from apps.workflows import factory_reporting as factory
    inputs = factory.source(work, actor)['inputs']
    snapshot = factory.inventory(actor, work.case, inputs)
    content, sections = reporting.client_content(work.case, snapshot, inputs['content_id'])
    pins, compared = section_records(work, actor, inputs, snapshot, sections)
    planning.readable(actor, work.case)
    packet = planning.latest(work.case, 'packet')
    if not packet or not planning_agreement.latest(work.case, packet):
        raise ValidationError('Attach the agreed plan to the current planning packet so scope and dependencies can be checked.')
    packet, _ = planning.packet(work.case, packet.pk)
    plan = planning_agreement.pin(work.case, packet)
    reference = {'packet': packet.pk, **plan}
    signature = digest([str(work.case_id), work.source_head_id, content.pk, snapshot['manifest'], pins, compared, reference])
    result = {'sections': compared, 'plan_reference': reference, 'signature': signature}
    if with_file:
        upload = CaseUpload.objects.get(case=work.case, pk=plan['upload_id'], sha256=plan['sha256'])
        # PSL's Gantt workbook contains dates, formulas and cached values. Retain the complete
        # readable plan or hold this check; the ordinary chat-upload limit is smaller.
        try:
            extracted = upload_text.extract(upload.name, case_uploads.read(upload), text_limit=160000)
        except (ValidationError, OSError, BadZipFile, ParseError, PdfReadError, ValueError, KeyError, IndexError) as exc:
            raise PlanFileError('The agreed plan could not be read. Check access to the file or attach a readable copy, then run the check again.') from exc
        result['agreed_plan'] = {str(n): line for n, line in enumerate(extracted.splitlines(), 1) if line.strip()}
    return result

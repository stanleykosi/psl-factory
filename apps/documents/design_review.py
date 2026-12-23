"""Audience preview, native review and bounded text rework for standalone reports."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404

from apps.core.evidence_access import public_evidence
from apps.core.services import lock_case
from apps.policy.services import decision_authority
from apps.workflows.models import HumanTask

from . import controlled
from .contracts import digest
from .models import Publication, Version


def visible_reports(case):
    return Version.objects.filter(document__case=case, template__definition__document_type='status_report',
                                  minutesreportbinding__isnull=True, forecastbinding__isnull=True,
                                  financedocumentbinding__isnull=True).exclude(audience='group')


def sources_for(case, version):
    ids = {entry['id'] for entry in version.source_manifest}
    evidence = list(public_evidence(case.evidence.filter(pk__in=ids)).only('kind', 'version', 'source').order_by('pk'))
    if {row.pk for row in evidence} != ids:
        raise Http404
    return evidence


def possible_verdicts(actor, case, task):
    choices = []
    for delegated in (False, True):
        for verdict in ('approve', 'return', 'reject'):
            try:
                decision_authority(actor, case, task.required_role, verdict, delegated)
            except (ValidationError, PermissionDenied):
                continue
            label = {'approve': 'Approve this version', 'return': 'Return for changes', 'reject': 'Reject this version'}[verdict]
            choices.append((f'{verdict}:{int(delegated)}', label + (' using delegation' if delegated else '')))
    return choices


@transaction.atomic
def revise_report(actor, case, version, revision, changes):
    locked = lock_case(actor, case.pk, 'document.draft', revision)
    version = get_object_or_404(visible_reports(locked).select_related('template', 'document'), pk=version.pk)
    sources_for(locked, version)
    task = HumanTask.objects.filter(version=version).first()
    if version.document.current_id != version.pk:
        raise ValidationError('STALE_VERSION: Open the current report before revising it.')
    publication = Publication.objects.filter(version=version).first()
    if publication:
        controlled.ensure_replaceable(publication)
    if task and task.status not in {'returned', 'rejected', 'withdrawn'} and not (
            publication and task.status == 'completed'):
        raise ValidationError('Only a report with no outstanding review or delivery can be revised here.')
    allowed = version.fields.keys() & set(version.template.definition['audience_fields'].get(version.audience, []))
    if not changes or set(changes) - allowed:
        raise ValidationError('Choose editable sections from the current report audience.')
    fields = {key: {**section, 'text': changes.get(key, section['text'])} for key, section in version.fields.items()}
    return controlled.create_version(actor, case.pk, version.template_id, version.document.title,
        version.audience, fields, revision, version.document_id,
        template_scope_id=version.template_current_manifest.get('scope_id'))


@transaction.atomic
def publish_report(actor, case, version, revision, token):
    locked = lock_case(actor, case.pk, 'document.publish', revision)
    sources_for(locked, version)
    checked, packet, _ = controlled.guard_reserve_publication(actor, locked, version.pk)
    if checked.document.current_id != version.pk or digest(packet) != token:
        raise ValidationError('STALE_VERSION: Publication details changed. Review the current version and recipients.')
    return controlled.reserve_publication(actor, case.pk, version.pk, revision)

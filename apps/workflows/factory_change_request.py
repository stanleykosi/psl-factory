"""Request a change (8 Dec 2026, design engineer decision): one Start work step that records the change and starts its work.

A change adds a new module to the project's agreed scope or changes one that is already there. Pressing Start records the
change (ChangeRequest and ChangeVersion, append-only, numbered CR-001, CR-002 ... per project) and starts the pmo-change/v1
factory work in one transaction; if either part is refused, neither is kept. The stations after the start are unchanged
(factory_change). The project's module list changes only when the change is closed with signatures and verified
(apps.pmo.project_modules); nothing here rewrites the approved scope or the signed SOW.
"""
import json
import re

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.services import add_evidence, lock_case
from apps.documents.models import Template
from apps.pmo import changes, project_modules
from apps.pmo.models import ChangeRequest, ChangeVersion
from apps.pmo.services import subject

from . import factory_change
from .models import FactoryWork

SOURCE = 'psl:request-a-change/v1'
REQUESTERS = ('Client', 'Internal')
LIMITS = {'name': 120, 'description': 400, 'reason': 2000}
CATEGORY = 'Normal'  # The existing category every ordinary change takes; no new category rule here.
REFERENCE = re.compile(r'^CR-(\d+)$')


def next_reference(case):
    used = [int(m.group(1)) for ref in ChangeRequest.objects.filter(case=case, reference__startswith='CR-').values_list('reference', flat=True)
            if (m := REFERENCE.match(ref))]
    return f'CR-{max(used, default=0) + 1:03d}'


def text(value, limit, what, *, required=True):
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValidationError(f'Enter {what}.')
        return None
    if not isinstance(value, str):
        raise ValidationError(f'Enter {what}.')
    value = ' '.join(value.split()) if limit <= 400 else value.strip()
    if len(value) > limit:
        raise ValidationError(f'Keep {what} to {limit} characters or fewer.')
    return value


def change_template(case, actor=None):
    """The project's change notice template: the organisation's plain one, else its latest notice-type template."""
    from apps.pmo import change_documents
    found = change_documents.current(case)
    if found is None:
        found = Template.objects.filter(case=case, definition__document_type__in=['project_artifact', 'status_report']).order_by('-pk').first()
    if found is None and actor is not None:
        found = change_documents.prepare(case, actor)
    return found


def details(case, mode, module_type, module_id, name, description):
    if mode == 'add':
        if module_type not in project_modules.TYPE_LABELS:
            raise ValidationError('Choose what kind of module this is.')
        name = text(name, LIMITS['name'], 'the module name')
        description = text(description, LIMITS['description'], 'what the module should do')
        return {'change_kind': 'add', 'module_type': module_type, 'module': name, 'description': description, 'previous': None}
    modules = project_modules.current_modules(case)
    if type(module_id) is not int or not 1 <= module_id <= len(modules):
        raise ValidationError('Choose a module from the project’s current module list.')
    old = modules[module_id - 1]
    name = text(name, LIMITS['name'], 'the new name', required=False)
    description = text(description, LIMITS['description'], 'the new description', required=False)
    if name is None and description is None:
        raise ValidationError('Enter a new name, a new description, or both.')
    name, description = name or old['name'], description or old['description']
    if (name, description) == (old['name'], old['description']):
        raise ValidationError('That is the module as it already stands. Enter what should be different.')
    return {'change_kind': 'change', 'module_type': old['type'], 'module_key': old['key'], 'module': name,
            'description': description, 'previous': {'name': old['name'], 'description': old['description'], 'type': old['type']}}


@transaction.atomic
def start(actor, case_id, key, expected, mode, reason, requested_by, module_type=None, module_id=None, name=None,
          description=None, evidence_id=None):
    from .factory import access
    case = lock_case(actor, case_id, 'factory.start', expected)
    access(actor, case, 'factory.start', factory_change.DEFINITION)
    if case.kind != 'project' or not isinstance(key, str) or not key.isascii() or not 1 <= len(key) <= 100:
        raise ValidationError('Choose a project and a bounded start identity.')
    if mode not in ('add', 'change') or requested_by not in REQUESTERS:
        raise ValidationError('Choose whether to add or change a module, and who asked for it.')
    reason = text(reason, LIMITS['reason'], 'why the change is needed')
    fields = details(case, mode, module_type, module_id, name, description)
    old = FactoryWork.objects.filter(case=case, key=key, definition=factory_change.DEFINITION).first()
    if old:
        # The same start sent again returns its work; a different one under the same key is a conflict.
        version = ChangeVersion.objects.filter(change_id=old.request['change']).order_by('-number').first()
        if old.actor_id != actor.pk or version is None or (version.change_kind, version.module, version.description, version.reason) != (
                mode, fields['module'], fields['description'], reason):
            raise ValidationError('IDEMPOTENCY_CONFLICT: changed change request')
        return old
    from apps.documents.controlled import baseline_manifest
    if not {'plan_id', 'costing_id'} <= {k for k, v in baseline_manifest(case).items() if v}:
        raise ValidationError('This project’s plan isn’t agreed yet. Finish Planning first, then request changes.')
    supporting = subject(case, evidence_id) if evidence_id else None
    reference = next_reference(case)
    fields['module_key'] = fields.get('module_key') or f'added:{reference}'
    record = {'schema': 'request-a-change/v1', 'reference': reference, 'mode': mode, 'requested_by': requested_by, 'reason': reason,
              'supporting_evidence_id': supporting.pk if supporting else None, **{k: fields[k] for k in ('module', 'description', 'module_type', 'module_key', 'previous')}}
    source = add_evidence(actor, case.pk, 'change_request', json.dumps(record, sort_keys=True), SOURCE)
    case.refresh_from_db()
    version = changes.log_change(actor, case.pk, reference, CATEGORY, fields['module'], fields['description'], reason, source.pk,
                                 case.revision, requested_by=requested_by, supporting=supporting,
                                 **{k: fields[k] for k in ('change_kind', 'module_type', 'module_key', 'previous')})
    template = change_template(case, actor)
    if template is not None:
        from apps.pmo import change_documents
        change_documents.ensure_delivery(case, actor, template)
    case.refresh_from_db()
    verb = 'Add' if mode == 'add' else 'Change'
    return factory_change.start(actor, case.pk, key, version.pk, {'template_id': template.pk if template else None, 'authorization_id': None},
                                f'{reference}: {verb} {fields["module"]}'[:160], case.revision)

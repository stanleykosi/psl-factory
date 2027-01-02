"""Publish the submitted PSL workbook as the organisation's official costing source."""

import json
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from adapters import case_uploads, costing_workbook
from apps.agents.models import CaseUpload
from apps.agents.upload_views import upload_file
from apps.core.models import Audit
from apps.core.read_observation import observed_value
from apps.core.services import add_evidence, event
from apps.documents.contracts import digest
from apps.identity.factory_access import department_cases
from apps.identity.services import require
from apps.policy import organisation_rules, scopes
from apps.policy.costing_drafts import draft_costing_policy
from apps.policy.costing_validators import COMPONENT
from apps.policy.services import reference_values, transition

from . import costing, costing_studio
from .costing_models import CostingRule
from .rate_card import MARGINS, card_for, rule_from_rate_card


REFERENCE = 'psl-official-rate-card'
BASIS = 'psl-rate-card:official-workbook'
ACTIVATED = 'costing.official_workbook_activated'


def uploader_action(actor, case):
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    if not rule_set or rule_set.home_id != case.pk:
        raise PermissionDenied('Upload the official workbook on the organisation’s home workspace.')
    costing.readable(actor, case, True)
    require(actor, case, 'evidence.add')
    for role, action in (('pmo-lead', 'costing.rule.review'), ('finance-lead', 'costing.oracle.review')):
        if department_cases(actor, role, heads_only=True).filter(pk=case.pk).exists():
            require(actor, case, action)
            return action
    require(actor, case, 'costing.capture')
    return 'costing.capture'


def can_upload(actor, case):
    try:
        uploader_action(actor, case)
        return True
    except PermissionDenied:
        return False


def receipt(case, rule, value):
    key = ('costing.workbook', case.pk, rule.pk, rule.sha256, value['upload_id'], value['upload_sha256'], value['rule_sha256'])
    return observed_value(key, lambda: _receipt(case, rule, value))


def _receipt(case, rule, value):
    upload = CaseUpload.objects.filter(pk=value['upload_id'], case=case, sha256=value['upload_sha256']).first()
    audit = Audit.objects.filter(case=case, actor_id=rule.actor_id, action=ACTIVATED,
                                 data__rule=rule.pk, data__upload=value['upload_id'],
                                 data__upload_sha256=value['upload_sha256']).first()
    if (upload is None or audit is None or rule.reference != REFERENCE
            or upload.actor_id != rule.actor_id or rule.payload.get('contract_basis') != BASIS
            or value['rule_sha256'] != rule.sha256 or digest(rule.payload) != rule.sha256):
        raise ValidationError('The official costing rule needs its exact workbook and upload record.')
    return upload, audit


def current(case):
    source = costing_studio.organisation_source(case)
    if source is None:
        return None
    value = reference_values(source.configuration)[0]
    if 'upload_id' not in value:
        return None
    home = source.configuration.case
    rule = costing.rule_for(home, value['rule_id'])
    upload, audit = receipt(home, rule, value)
    return rule, upload, audit


def chosen(file):
    if file is None or not file.name.lower().endswith('.xlsx') or not 0 < file.size <= case_uploads.LIMIT:
        raise ValidationError('Choose PSL’s Excel costing workbook (.xlsx, up to 5 MiB).')
    return file.read()


def preview(actor, case, file):
    """What the workbook would put in use, read the way an upload reads it. Stores nothing and changes nothing."""
    uploader_action(actor, case)
    return costing_workbook.read(chosen(file))


@transaction.atomic
def activate(actor, case, file, revision):
    action = uploader_action(actor, case)
    case = costing.locked(actor, case.pk, action)
    content = chosen(file)
    card, layout = costing_workbook.read(content)
    existing = current(case)
    if existing and existing[1].sha256 == sha256(content).hexdigest():
        return existing[0]
    if case.revision != revision:
        raise ValidationError('The costing setup changed. Refresh it before replacing the workbook.')

    file.seek(0)
    upload = upload_file(actor, case, file)
    if case_uploads.read(upload) != content:
        raise ValidationError('The uploaded workbook could not be verified.')
    source = f'local:official-costing-workbook:{upload.pk}'
    stored = add_evidence(actor, case.pk, 'p14_rate_card', json.dumps(card, sort_keys=True), source)
    keys = ([f'rate:{role["key"]}' for role in card['roles']]
            + [f'margin:{key}' for key, _ in MARGINS] + ['contingency:rate'])
    parameters = add_evidence(actor, case.pk, 'p14_parameter', json.dumps({
        'parameters': keys, 'rate_card_evidence_id': stored.pk, 'workbook_sha256': upload.sha256,
    }, sort_keys=True), source)
    previous = CostingRule.objects.filter(case=case, reference=REFERENCE).order_by('-version').first()
    in_use = costing_studio.organisation_source(case)
    replaced = reference_values(in_use.configuration)[0]['rule_id'] if in_use else None
    version = (previous.version if previous else 0) + 1
    payload = rule_from_rate_card(card, parameter_evidence=dict.fromkeys(keys, parameters.pk),
                                  calculator_version=f'workbook-v{version}', source_locator=source,
                                  owner_id=None, oracle_owner_id=None)
    payload['contract_basis'] = BASIS
    proof = add_evidence(actor, case.pk, 'p14_rule', json.dumps(payload, sort_keys=True), source)
    rule = costing.capture_rule(actor, case.pk, REFERENCE, proof.pk,
                                predecessor=previous.pk if previous else None, action=action)
    event(actor, case, ACTIVATED, rule=rule.pk, version=rule.version, upload=upload.pk,
          upload_sha256=upload.sha256, replaced=replaced, **layout)

    runner = organisation_rules.setup_account(case)
    decision = add_evidence(runner, case.pk, 'policy_decision', json.dumps({
        'source': 'official_costing_workbook', 'uploader_id': actor.pk, 'upload_sha256': upload.sha256,
        'upload_id': upload.pk, 'rule_id': rule.pk, 'version': rule.version,
    }, sort_keys=True), source)
    config = draft_costing_policy(runner, case.pk, {
        'rule_id': rule.pk, 'rule_sha256': rule.sha256, 'upload_id': upload.pk, 'upload_sha256': upload.sha256,
    }, decision.pk, timezone.now() - timedelta(seconds=1))
    transition(runner, config.pk, 'validated')
    scope = scopes.create(runner, config.pk, 'organization', case.tenant, [])
    scopes.transition(runner, scope.pk, 'validated')
    scopes.transition(runner, scope.pk, 'active')
    return rule


def activate_and_apply(actor, case, file, revision):
    rule = activate(actor, case, file, revision)
    results = organisation_rules.apply_to_existing_projects(case.tenant, case.synthetic, [COMPONENT],
                                                             requested_by=actor, refresh=[COMPONENT])
    return rule, sum(refusal is not None for _, _, _, refusal in results)


def assistant_fact(actor, case):
    costing.readable(actor, case, True)
    official = current(case)
    if official is None:
        return None
    rule, _, _ = official
    card = card_for(rule)
    if card is None:
        return None
    detail = ', '.join(f"{role['name']} NGN {role['daily_rate']} per day" for role in card['roles'])
    contingency = card['contingency']
    return (rule, f"PSL’s official costing workbook, version {rule.version}. Rates are cost per role, per working day. "
           f"{detail}. Contingency is {Decimal(contingency['rate'])*100:g}% of resource cost. "
           "Use the project’s recorded costing for its estimate and approvals.")

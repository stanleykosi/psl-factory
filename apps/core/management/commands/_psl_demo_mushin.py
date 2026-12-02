"""Start Mushin Bank's Support handover and project closure as the project's own no-sign-in helper (psl-demo only).

Synthetic demo data (D-216). Nobody who can sign in holds the PM role on Mushin, so a person could not start these two
lines there; the helper account the seed made for the closure sample holds it and starts them, the same way the Apapa
closure sample is started by its builder. The role assignments are not touched. Repeatable: a line that already has
work on the project is left alone.
"""
from django.contrib.auth import get_user_model

from apps.core.models import Case, Evidence
from apps.pmo.models import MeetingVersion
from apps.workflows import factory, factory_closure, factory_handover
from apps.workflows.models import FactoryWork

TENANT = 'psl-demo'
TITLE = 'Mushin Bank · mobile app'
HELPER_PREFIX = 'closure-report-builder-'


def mushin_lines(log):
    from apps.documents.models import Template
    from apps.pmo import delivery
    from apps.pmo.models import DeliveryDossier
    from apps.identity.models import Grant
    from tests.helpers import rev
    case = Case.objects.filter(tenant=TENANT, synthetic=True, title=TITLE).first()
    helper = next((user for user in get_user_model().objects.filter(
        username__startswith=HELPER_PREFIX, is_active=True, first_name='Closure report builder (automated)')
        if case and Grant.objects.filter(case=case, user=user, action='factory.start', active=True).exists()), None)
    dossier = DeliveryDossier.objects.filter(case=case).order_by('pk').first() if case else None
    if helper is None or dossier is None:
        log('mushin lines: no Mushin project, helper or delivery dossier; skipped')
        return
    started = []

    def evidence(kind):
        return Evidence.objects.filter(case=case, kind=kind).order_by('-pk').first()

    def template(name):
        return Template.objects.filter(case=case, name=name).order_by('-pk').first()

    plans = (
        (factory_handover, 'PSL-DEMO-MUSHIN-HANDOVER', 'Support handover: Mushin Bank (Synthetic demo data D-216)',
         {'template_id': getattr(template('Reviewed support handover') or template('Delivery artifact'), 'pk', None),
          'support_document': getattr(evidence('support_document'), 'pk', None),
          'escalation_document': getattr(evidence('escalation_document'), 'pk', None)}),
        (factory_closure, 'PSL-DEMO-MUSHIN-CLOSURE', 'Project closure: Mushin Bank (Synthetic demo data D-216)',
         {'template_id': getattr(template('Reviewed closure report'), 'pk', None),
          'retrospective_id': getattr(MeetingVersion.objects.filter(meeting__case=case, kind='retrospective')
                                      .order_by('-pk').first(), 'pk', None),
          'report_evidence_id': getattr(evidence('closure_report'), 'pk', None)}),
    )
    for module, key, reference, inputs in plans:
        if FactoryWork.objects.filter(case=case, definition=module.DEFINITION).exists():
            continue
        if any(value is None for value in inputs.values()):
            log(f'mushin lines: {module.DEFINITION} has no complete source on Mushin; skipped')
            continue
        case.refresh_from_db()
        work = module.start(helper, case.pk, key, dossier.pk, inputs, reference, rev(case))
        factory.run_until_wait(work.pk)
        started.append(module.DEFINITION)
    log(f'mushin lines: started {", ".join(started) or "nothing"}')

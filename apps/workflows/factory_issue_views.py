"""Work-centric issue investigation with native source controls and owner response."""
from django.core.exceptions import ValidationError,PermissionDenied
from . import factory,factory_issues as domain


def presentation(actor,work):
    from .factory_views import permitted
    from .factory_execution import can_control
    factory.access(actor,work.case,'factory.read',domain.DEFINITION)
    row={'work':work,'title':'Issue investigation and owner follow-up','owner':'Current responsible owner','state':work.status,'next_action':'Inspect current issue evidence','blocker':'','needs_me':False,'can_advance':False,'jobs':[],'tasks':[],'readiness_changed':False,'issues':{}}
    try:panel=domain.projection(actor,work)
    except (ValidationError,PermissionDenied):
        row.update(state='Source access needs review',next_action='Current issue and external source-reader permission is required');return row
    stopped=work.cancel_requested or work.status in ['verified','cancelled','followup_needed']
    row.update(title=panel['issue'].current.title,owner=panel['team']['label'],issues=panel,tasks=panel['tasks'],blocker=panel['finding'],next_action=panel['finding'],readiness_changed=panel['readiness_changed'],can_advance=bool(panel['options']) and not stopped and permitted(actor,work,'factory.execute'),can_configure=permitted(actor,work,'policy.configure'),can_manage=permitted(actor,work,'factory.manage'))
    if panel['team']['assignment'] is None and panel['issue'].current.status in ['Open','In Progress'] and not stopped:
        row.update(blocker='No owner yet. The project’s PM sets the owner.',next_action='No owner yet. The project’s PM sets the owner.')
    owner_can=panel['can_respond'] and permitted(actor,work,'issue.work')
    panel['can_respond']=owner_can and not stopped
    # the named owner may report again after an earlier update was checked: Progress, or Fixed (an owner on an external team records through the team form)
    row['can_report']=bool(owner_can and work.status=='verified' and not panel['readiness_changed'] and panel['team']['mode']!='team' and panel['issue'].current.status in ['Open','In Progress'] and panel['issue'].current.acknowledged_at is not None and not any(t.status=='open' for t in panel['tasks']))
    row['can_assign_team'] = not stopped and permitted(actor,work,'issue.manage')
    row['can_request_update'] = work.status=='verified' and not panel['readiness_changed'] and row['can_manage']
    row['can_advance'] = row['can_advance'] and can_control(actor,work)
    row['can_background_update'] = row['can_request_update'] and can_control(actor,work)
    gap_labels = {'PM severity classification is not recorded': 'Project manager severity assessment is not recorded'}
    panel['display_gaps'] = [gap_labels.get(gap,gap) for gap in (panel.get('native') or {}).get('gaps',[])]
    panel['can_record_team'] = panel['team']['mode']=='team' and panel['team']['can_record'] and panel['can_respond']
    row['needs_me']=panel['can_respond'] and any(t.status=='open' for t in panel['tasks']) or row['can_advance']
    if work.status=='verified' and not panel['readiness_changed']:row.update(next_action='Owner follow-up recorded. Review issue resolution in the issue register.',blocker='')
    return row

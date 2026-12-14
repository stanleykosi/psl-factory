"""Work-centric payroll console: references only, native private data boundaries."""
from django.core.exceptions import ValidationError,PermissionDenied
from apps.identity.services import require
from . import factory,factory_payroll as payroll
from .aggregate_presentation import publication_audience

STAGES = {
    'input_review': 'Payroll inputs need review',
    'combine': 'Preparing the combined payroll',
    'combine_review': 'Combined payroll needs review',
    'match': 'Preparing the staff match',
    'match_review': 'Staff match needs review',
    'draft_match': 'Draft staff matching approved',
    'draft_match_held': 'Draft staff matching recorded',
    'aggregate': 'Calculating payroll totals',
    'aggregate_review': 'Payroll totals need review',
    'publish': 'Ready for publication',
    'receipt': 'Waiting for payroll receipts',
}

REVIEW_HEADINGS = {'input':'Review payroll input','combine':'Review combined payroll',
                   'match':'Review staff match','aggregate':'Review payroll totals'}


def recipient_withdrawal(actor, work, current=None):
    notice = payroll.withdrawal(work)
    if not notice:
        return None
    try:
        require(actor, work.case, 'payroll.report.read')
    except PermissionDenied:
        return None
    candidates = payroll.publication_history(work).only('pk', 'version', 'policy_ids').filter(pk=notice.data['publication'])
    if current is not None:
        candidates = candidates.filter(pk__lt=current.pk)
    original = candidates.first()
    if original is None or actor.pk not in (publication_audience(original, payroll.REPORT) or []):
        return None
    receipt = payroll.PayrollReportReceipt.objects.filter(publication=original, actor=actor).values_list('pk', 'created_at').first()
    return {'publication': original.pk, 'version': original.version, 'withdrawn_at': notice.created_at,
            'receipt_id': receipt[0] if receipt else None, 'received_at': receipt[1] if receipt else None}


def presentation(actor,work):
    from .factory_views import permitted
    factory.access(actor,work.case,'factory.read',payroll.DEFINITION)
    row={'work':work,'title':work.request['reference'],'owner':work.actor.get_full_name() or work.actor.username,'state':work.status,'next_action':'Review restricted payroll work','blocker':'','needs_me':False,'can_advance':False,'jobs':[],'tasks':[],'readiness_changed':False,'payroll':{}}
    try:q,data=payroll.source(work,actor,False)
    except (PermissionDenied,ValidationError):
        row.update(title='Received aggregate report', owner='')
        p=payroll.publication(work)
        value=None
        if p:
            try:value=payroll.native.observe_publication(actor,p.pk)
            except (PermissionDenied,ValidationError):pass
        if value is not None:
            receipt=payroll.PayrollReportReceipt.objects.filter(publication=p,actor=actor).first()
            row.update(state='Receipt acknowledged' if receipt else 'Aggregate available',next_action='Your receipt is recorded. You can inspect the aggregate report.' if receipt else 'Inspect the aggregate and acknowledge receipt as yourself',needs_me=not bool(receipt))
            row['payroll']={'publication':p.pk,'recipient_only':True,'receipt':receipt,
                            'withdrawal_history':recipient_withdrawal(actor,work,current=p),
                            'totals':value['by_bu'],'currency':value['currency'],'period':value['period'],
                            'verified_at':work.updated_at if receipt and work.status=='verified' else None};return row
        history=recipient_withdrawal(actor,work)
        if history:
            row.update(state='Published payroll withdrawn',next_action='Wait for a newly reviewed report from Finance')
            row['payroll']={'publication':history['publication'],'recipient_only':True,'withdrawn':True,
                            'withdrawal_history':history}
            return row
        try:require(actor,work.case,'payroll.read')
        except PermissionDenied:
            row.update(state='Restricted payroll work',next_action='A current nominated source reader or report recipient is required')
            row['payroll']={'restricted':True};return row
        # 14 Dec 2026 (FL6 3c): a reader the payroll visibility setting does not admit still sees where the run stands, by counts and row numbers
        row.update(state='Totals only',next_action='Payroll rows are for admitted readers. You can see counts and held row numbers.')
        row['payroll']={'counts_only':True}
        from .finance_line_rows import add_payroll
        add_payroll(actor,work,row);return row
    try:state=payroll.report(work,actor)
    except (PermissionDenied,ValidationError):state={'stage':'source','finding':'Source changed or expired. Select an exact source-owned replacement.','runs':{}}
    changed=work.status=='verified' and state['stage']!='complete'
    row.update(next_action=state.get('finding') or 'Verify exact aggregate and recipient receipts',blocker=state.get('finding',''),readiness_changed=changed,can_advance=permitted(actor,work,'factory.execute') and work.status not in ['cancelled','verified','followup_needed'])
    stage=state['stage'];match=state['runs'].get('match',{})
    hr_held=(stage=='match' and not data['inputs']['hr_snapshot_id']) or 'hr_receipt_missing' in match.get('codes',[])
    if stage=='draft_match':
        hr_held=not state['draft_match']['has_hr_receipt']
    if work.status=='followup_needed':
        row.update(state='Published payroll needs follow-up',next_action='Review the original publication and outstanding receipts')
    elif work.status!='cancelled' and (work.status!='verified' or changed):
        if hr_held:
            row.update(state='Staff matching held',next_action='Confirm receipt of the exact HR snapshot before recalculating')
        else:
            row['state']=STAGES.get(stage,'Ready for verification' if stage=='complete' else work.status)
    row['payroll']={**state,'request':q,'inputs':data['inputs'],'can_correct':permitted(actor,work,'factory.manage'),
                    'can_review':permitted(actor,work,'payroll.review') and not work.cancel_requested,
                    'can_publish':stage=='publish' and not work.cancel_requested and permitted(actor,work,'payroll.publish'),
                    'hr_held':hr_held}
    if row['payroll']['can_publish']:
        try:payroll.native.authority(actor,q,'publish')
        except (ValidationError,PermissionDenied):row['payroll']['can_publish']=False
    row['needs_me']=row['can_advance'] or row['payroll']['can_review']
    from .finance_line_rows import add_payroll
    add_payroll(actor,work,row);return row

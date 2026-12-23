"""Keep activity, earned amounts, invoices and collections on their respective dates."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db import connection
from django.db.models import Q
from django.shortcuts import get_object_or_404

from apps.core.models import Case
from apps.core.services import event
from apps.identity.factory_access import department_cases, department_memberships, organisation_scope
from apps.identity.primary_roles import administered_projects
from .models import InvoiceIssue, CashVerification, CashReversal
from .report_calculations import money, period_start, period_after
from .report_models import RevenueEntry, RevenueDecision

# Match only the service names that identify a specific line on the product sheet.
# None means a Finance classification is needed for this engagement. A team is
# never a default cost centre, reporting unit, pricing rule or recognition rule.
SERVICE_PRODUCTS = {
    'BaaS': {
        'Verification':'verification', 'Account creation':'account_creation', 'QR code':'qr',
        'Inward credit':'inward', 'Outward transfer':'outward', 'Lending share':'lending',
        'POS commission':'pos', 'Bill payments':'bill_payments', 'Direct debit':'direct_debit',
    },
    'SaaS': {
        'Development':'development', 'Implementation':'implementation', 'Subscription':'subscription',
        'Maintenance':'maintenance', 'Retainer':'retainer', 'Engineering assignment':'engineering',
    },
    'IT Operations': dict.fromkeys(['Hardware','Licence','Mailbox','Installation','Support']),
    'Security & Control': dict.fromkeys(['Assessment','Advisory','Training','Managed service']),
}
DRIVERS = {team:list(services) for team,services in SERVICE_PRODUCTS.items()}
ZONE = ZoneInfo('Africa/Lagos')


def tracker_cases(actor):
    ceo = department_memberships(actor,'ceo').filter(mode='standalone')
    admin = department_memberships(actor,'admin').filter(mode='lead')
    return Case.objects.filter(organisation_scope(ceo) | organisation_scope(admin) |
                               Q(pk__in=administered_projects(actor)), kind='project')


def finance_cases(actor, lead=False):
    return department_cases(actor,'finance-lead',heads_only=lead)


def amount(entry):
    with localcontext() as ctx:
        ctx.prec = 44
        return money(entry.quantity*entry.rate) if entry.rate is not None else None


def link_problem(entry, sale):
    """Resolve one dated, scoped activity against one version of a Finance sales row."""
    if not entry:
        return 'No matching activity in this workspace and reporting period. Check the reference and date.'
    if entry.customer != sale['customer'] or entry.day.isoformat() != sale['date']:
        return 'The customer or date differs from the activity. Check the original record.'
    decision = getattr(entry,'decision',None)
    if entry.rate is None:
        return 'The activity has no price. Obtain pricing evidence and a reviewed, priced activity.'
    if not decision:
        return 'The activity is waiting for a Finance Lead to review the fee.'
    if not decision.accepted:
        return 'The activity was returned. Link a corrected, accepted fee.'
    products = SERVICE_PRODUCTS.get(entry.unit,{})
    if entry.service not in products:
        return 'The service does not match the activity team. Check the activity record.'
    product = products[entry.service]
    if product and sale['product'] != product:
        return f'The activity is {entry.service}. Check the sales product against {product}.'
    if not product or entry.unit != sale['unit']:
        if sale.get('classification_ref','').casefold() in ('','none','unknown','n/a','-'):
            return (f'{entry.unit} supplied {entry.service}. Give the Finance reference for '
                    f'{sale["product"]} under {sale["unit"]} in classification_ref.')
    return ''


def fields(entry, actor, lead):
    decision = getattr(entry, 'decision', None)
    return dict(id=entry.pk,day=entry.day.isoformat(),unit=entry.unit,service=entry.service,
                reference=entry.reference,customer=entry.customer,quantity=format(entry.quantity,'f'),
                rate=format(entry.rate,'f') if entry.rate is not None else None,amount=amount(entry),
                evidence=entry.evidence, state=('accepted' if decision.accepted else 'returned') if decision else 'pending',
                reason=decision.reason if decision else '', can_review=lead and not decision)


@transaction.atomic
def capture(actor,case_id,body):
    case = get_object_or_404(finance_cases(actor).select_for_update(),pk=case_id)
    if body['service'] not in DRIVERS.get(body['unit'],[]):
        raise ValidationError('Choose a service for this business unit.')
    data = {k:v.strip() if isinstance(v,str) else v for k,v in body.items()}
    if not all(data.get(k) for k in ('reference','customer','evidence')):
        raise ValidationError('Supply the customer, evidence and unique source reference.')
    data['day'] = date.fromisoformat(data['day'])
    if data['day'] > datetime.now(ZONE).date():
        raise ValidationError('Use actual activity dates. Put future amounts in a forecast.')
    data['reference'] = data['reference'].upper()
    if len(data['reference'])>100:
        raise ValidationError('Shorten the source reference to 100 characters.')
    data['quantity'] = Decimal(data['quantity'])
    data['rate'] = Decimal(data['rate']) if data['rate'] is not None else None
    if data['quantity'] <= 0:
        raise ValidationError('Supply a positive billable quantity.')
    if data['rate'] is not None and data['rate'] < 0:
        raise ValidationError('Supply a non-negative unit price or leave the price blank for review.')
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                       [f"activity/{case.tenant}/{case.synthetic}/{data['reference']}"])
    duplicate = RevenueEntry.objects.filter(case__tenant=case.tenant,case__synthetic=case.synthetic,
                                            reference=data['reference']).first()
    if duplicate:
        if duplicate.case_id == case.pk and all(getattr(duplicate,k) == v for k,v in data.items()):
            return fields(duplicate,actor,finance_cases(actor,True).filter(pk=case.pk).exists())
        raise ValidationError('This source reference already exists. Reconcile the original before recording a correction.')
    row = RevenueEntry.objects.create(case=case,actor=actor,**data)
    event(actor,case,'finance.activity_received',entry=row.pk)
    from .preparation import fee_changed
    fee_changed(row)
    return fields(row,actor,finance_cases(actor,True).filter(pk=case.pk).exists())


@transaction.atomic
def decide(actor,case_id,entry_id,body):
    case = get_object_or_404(finance_cases(actor,True).select_for_update(),pk=case_id)
    row = get_object_or_404(RevenueEntry,pk=entry_id,case=case)
    if hasattr(row,'decision'):
        raise ValidationError('STALE_VERSION: Activity already reviewed.')
    if not body['reason'].strip() or (body['accept'] and row.rate is None):
        raise ValidationError('Give a reason. Unpriced activity must be returned for pricing.')
    RevenueDecision.objects.create(actor=actor,entry=row,accepted=body['accept'],reason=body['reason'].strip())
    event(actor,case,'finance.activity_reviewed',entry=row.pk,accepted=body['accept'],
          prepared_by_reviewer=row.actor_id==actor.pk)
    from .preparation import fee_changed
    fee_changed(row,reviewed=True)
    return fields(RevenueEntry.objects.get(pk=row.pk),actor,False)


def period_entries(case,period):
    start = period_start(period)
    end = period_start(period_after(start,1))
    return RevenueEntry.objects.filter(case=case,day__gte=start,day__lt=end).select_related('decision').order_by('-day','-pk')


def total(values):
    values = list(values)
    if None in values:
        return None
    priced = [Decimal(v) for v in values]
    with localcontext() as ctx:
        ctx.prec = 50
        return money(sum(priced)) if priced else None


def tracker(actor,case_id,day):
    anchor = get_object_or_404(tracker_cases(actor),pk=case_id)
    cases = tracker_cases(actor).filter(tenant=anchor.tenant,synthetic=anchor.synthetic)
    try:
        start = datetime.combine(date.fromisoformat(day),time.min,ZONE)
        end = start + timedelta(days=1)
    except (ValueError,OverflowError) as exc:
        raise ValidationError('Select a day.') from exc
    rows = list(RevenueEntry.objects.filter(case__in=cases,day=start.date()).select_related('decision').order_by('pk')[:1001])
    if len(rows)>1000:
        raise ValidationError('The daily view exceeds its review limit. No partial total is shown.')
    items = [fields(r,actor,False) for r in rows]
    current = [r for r in items if r['state']!='returned']
    units = [dict(unit=unit,total=total(r['amount'] for r in current if r['unit']==unit),
                  absent=[s for s in services if not any(r['unit']==unit and r['service']==s for r in current)])
             for unit,services in DRIVERS.items()]
    issues = InvoiceIssue.objects.filter(invoice__case__in=cases,invoice__currency='NGN',created_at__gte=start,created_at__lt=end)
    lots = CashVerification.objects.filter(receipt__case__in=cases,created_at__gte=start,created_at__lt=end).exclude(
        pk__in=CashReversal.objects.filter(lot__isnull=False).values('lot_id'))
    # A verification is dated by confirmation. Never treat an unverified receipt as cash.
    from .cash import lot_payload
    cash = [l.amount for l in lots.select_related('receipt','successor') if lot_payload(l).get('currency')=='NGN']
    from .reports import active, provisional, status
    from .generation import outdated
    company = active(anchor,day[:7]).get('accounts')
    approved = None
    if company and 'daily_sales' in company.result and status(company)=='approved' and not outdated(company):
        parts = company.result['daily_sales'].get(day,{})
        approved = dict(workspace=anchor.title,version=company.version,amount=total(parts.values()),
                        **({'provisional':True} if provisional(company) else {}),
                        units=[dict(name=k,amount=v) for k,v in sorted(parts.items())])
    return dict(day=day,approved_sales=approved,generated=total(r['amount'] for r in current),
                accepted=total(r['amount'] for r in current if r['state']=='accepted'),
                issued=total(issues.values_list('invoice__amount',flat=True)), verified=total(cash),
                unpriced=sum(r['amount'] is None for r in current), units=units, entries=items)

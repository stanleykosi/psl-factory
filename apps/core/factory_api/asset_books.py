"""The fixed asset schedule from the month's books: the account list, the schedule with its checks, the review and the Excel download."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404

from apps.finance import asset_books, revenue
from apps.finance.report_calculations import period_start

from .finance_reports import MONTH, XLSX
from .http import BOOLEAN, DATETIME, TEXT, array, choice, endpoint, nullable, obj

CELL = obj(dict(state=choice('amount', 'unknown', 'none', 'unsplit'), amount=nullable(TEXT), note=nullable(TEXT)))
TABLE = obj(dict(key=choice('tangible', 'intangible'), title=TEXT,
                 columns=array(obj(dict(key=TEXT, label=TEXT, cells={'type': 'object', 'additionalProperties': CELL}))),
                 lines=array(obj(dict(heading=nullable(TEXT), key=nullable(TEXT), label=nullable(TEXT)))), empty=TEXT))
ACCOUNT = obj(dict(id=TEXT, name=TEXT, number={'type': 'string'}, type=TEXT, asset=nullable(TEXT), part=nullable(TEXT),
                   confirmed=BOOLEAN, placed=BOOLEAN, balance=nullable(TEXT), note=nullable(TEXT), line=nullable(TEXT)), optional=('line',))
OPTION = array(obj(dict(value=TEXT, label=TEXT)))
PAGE = obj(dict(
    period=TEXT, month=TEXT, company=TEXT, accounts=array(ACCOUNT), current_accounts=array(ACCOUNT), accounts_pin=nullable(TEXT),
    schedule=nullable(obj(dict(tables=array(TABLE, limit=2),
                               checks=array(obj(dict(key=TEXT, title=TEXT, state=choice('agrees', 'differs', 'not_checked'),
                                                     blocks=BOOLEAN, text=TEXT))),
                               missing=array(TEXT), notes=array(TEXT)))),
    pin=nullable(TEXT), hold=nullable(TEXT), through=nullable(TEXT), checked_at=nullable(DATETIME),
    reviewed=nullable(obj(dict(by=TEXT, at=DATETIME, through=TEXT, changed=BOOLEAN, list_changed=BOOLEAN))),
    choices=obj(dict(types=OPTION, whole=OPTION, parts=OPTION))))
CHOICE = obj(dict(id=TEXT, asset=nullable(TEXT), part=nullable(TEXT)))
PATH = dict(period=MONTH)


def _case(request, case_id, period):
    period_start(period)
    return get_object_or_404(revenue.finance_cases(request.user), pk=case_id)


@endpoint(response=PAGE, path_parameters=PATH, summary='Read the fixed asset schedule worked out from the month’s books')
def page(request, case_id, period):
    return asset_books.read(request.user, _case(request, case_id, period), period)


@endpoint(method='POST', request=obj(dict(shown=TEXT, choices=array(CHOICE, limit=1000))), path_parameters=PATH, response=PAGE,
          summary='The Finance Lead confirms which type of asset each account belongs to and what it holds')
def confirm_accounts(request, case_id, period, *, body):
    case = _case(request, case_id, period)
    asset_books.confirm(request.user, case, period, body['choices'], body['shown'])
    return asset_books.read(request.user, case, period)


@endpoint(method='POST', request=obj(dict(pin=TEXT)), path_parameters=PATH, response=PAGE,
          summary='The Finance Lead reviews the fixed asset schedule exactly as shown')
def approve(request, case_id, period, *, body):
    case = _case(request, case_id, period)
    asset_books.approve(request.user, case, period, body['pin'])
    return asset_books.read(request.user, case, period)


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type=XLSX, path_parameters=PATH,
          summary='Download the fixed asset schedule as Excel, with its checks')
def export(request, case_id, period):
    response = HttpResponse(asset_books.workbook(request.user, _case(request, case_id, period), period), content_type=XLSX)
    response['Content-Disposition'] = f'attachment; filename="fixed-asset-schedule-{period}.xlsx"'
    response['Cache-Control'] = 'private, no-store'
    return response

"""Apply the company budget at each HTTP request, including batch and discovery traffic."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import ceil
from urllib.request import BaseHandler


def retry_seconds(headers, default=60):
    value = next((v for k,v in (headers or {}).items() if k.lower() == 'retry-after'), None)
    if not isinstance(value, str) or len(value) > 100:
        return default
    try:
        value = value.strip()
        if value.isascii() and value.isdecimal():
            seconds = int(value)
        else:
            seconds = ceil((parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        if 0 < seconds <= 604800:
            return seconds
    except (ValueError, OverflowError, TypeError):
        pass
    return default


class CompanyBudget(BaseHandler):
    handler_order = 450

    def __init__(self, company, failure):
        self.company, self.failure = company, failure

    def https_request(self, request):
        from apps.finance.quickbooks_budget import acquire
        company = self.company() if callable(self.company) else self.company
        self.company = company
        wait = acquire(company)
        if wait:
            raise self.failure(wait)
        return request

    def https_response(self, request, response):
        from apps.finance.quickbooks_budget import defer
        wait = retry_seconds(response.headers, 60 if response.status == 429 else None)
        if wait:
            try:
                defer(self.company, wait)
            except Exception:
                response.close()
                raise
        return response

"""Private action context is retained on the turn. Only the display fields cross the API."""
from dataclasses import dataclass, field
from decimal import Decimal


def money(currency, value):
    """Show the exact registered amount with grouping, even below one hundredth."""
    from apps.finance.rules import amount_text

    exact = amount_text(value)
    return f'{currency} {Decimal(exact):,f}' if exact is not None else 'Awaiting reconciliation'


def metric(label, value, detail=''):
    return {'label': str(label), 'value': str(value), 'detail': str(detail)}


def link(label, url, download=False):
    return {'label': str(label), 'url': str(url), 'download': bool(download)}


@dataclass
class Reply:
    answer: str
    state: dict = field(default_factory=dict)
    title: str = ''
    status: str = ''
    metrics: list[dict] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    links: list[dict] = field(default_factory=list)
    refresh: bool = False
    sources: list[dict] = field(default_factory=list)
    work_id: int | None = None
    kind: str = ''
    upload_case_id: str = ''
    comparison: dict = field(default_factory=dict)
    next_work: str = ''

    def display(self, module, as_of):
        result = dict(kind=self.kind or module, title=self.title, status=self.status,
                      metrics=self.metrics, suggestions=self.suggestions, links=self.links,
                      refresh=self.refresh, upload_case_id=str(self.upload_case_id or ''), as_of=as_of)
        if self.comparison:
            result['comparison'] = self.comparison
        return result

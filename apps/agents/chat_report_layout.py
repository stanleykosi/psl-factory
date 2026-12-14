"""Presentation of the private chat sheets. Keep Finance's template tabs and passive writer intact."""
from collections import defaultdict
from textwrap import wrap
from xml.etree import ElementTree as ET

from apps.finance.report_books import MAIN, xml
from apps.finance.report_export import pack
from apps.finance.report_layout import Layout, col


STATEMENT_TABS = {
    'ProfitAndLoss': 'QuickBooks P&L',
    'BalanceSheet': 'QuickBooks balance sheet',
    'CashFlow': 'QuickBooks cash flow',
}

# Widths are in Excel characters. Each leading section fits a landscape page.
SHEETS = {
    'Draft and coverage': ('FF225772', (36, 28, 27, 26, 22)),
    'QuickBooks observations': ('FF167965', (36, 24, 14, 25, 21, 20)),
    'Ledger accounts': ('FF167965', (20, 49, 23, 23, 13, 27)),
    **{tab: ('FF167965', (20, 41, 24, 24, 18, 29, 28)) for tab in STATEMENT_TABS.values()},
    'QuickBooks checks': ('FF167965', (36, 23, 23, 23, 13, 19)),
    'Inputs and checks': ('FFD99737', (38, 33, 24, 24, 23)),
    'Comparison': ('FF225772', (34, 28, 28, 23, 14, 29)),
}
FILTERS = {'QuickBooks observations', 'Ledger accounts', 'Comparison', *STATEMENT_TABS.values()}


class Workpaper(Layout):
    def __init__(self):
        super().__init__()
        self.notes = defaultdict(set)
        self.totals = defaultdict(set)

    def section(self, sheet, n, *labels):
        width = len(SHEETS[sheet][1])
        self.row(sheet, n, [*labels, *[''] * (width - len(labels))], True)
        return n + 1

    def note(self, sheet, n, label, message):
        """Show one sentence across the page without making the amount column too wide."""
        capacity = int(sum(SHEETS[sheet][1][1:]) * .87)
        for i, part in enumerate(wrap(str(message), capacity)):
            self.row(sheet, n, [label if not i else '', part])
            self.notes[sheet].add(n)
            n += 1
        return n

    def sheet_xml(self, name):
        raw = super().sheet_xml(name)
        if name not in SHEETS:
            return raw
        root = xml(raw)
        colour, widths = SHEETS[name]
        last = col(len(widths))
        settings = ET.Element(MAIN + 'sheetPr')
        ET.SubElement(settings, MAIN + 'tabColor', rgb=colour)
        ET.SubElement(settings, MAIN + 'pageSetUpPr', fitToPage='1')
        root.insert(0, settings)
        view = root.find(MAIN + 'sheetViews/' + MAIN + 'sheetView')
        view.set('zoomScale', '85')
        if name in FILTERS:
            pane = view.find(MAIN + 'pane')
            pane.attrib.update(ySplit='4', topLeftCell='A5', activePane='bottomLeft')
            end = max(self.sheets[name])
            if end > 4:
                ET.SubElement(root, MAIN + 'autoFilter', ref=f'A4:{last}{end}')
        for i, column in enumerate(root.find(MAIN + 'cols')):
            key = col(i + 1)
            values = [row.get(key) for n, row in self.sheets[name].items() if n not in self.notes[name]]
            widest = max((len(str(v)) + 4 for v in values if v is not None), default=0)
            # Leave enough room for thousands separators and parentheses on large negative values.
            numeric = max((len(f'{v:,.2f}') + 5 for v in values if v is not None and not isinstance(v, str)), default=0)
            limit = 86 if key == 'B' and (name == 'Ledger accounts' or name in STATEMENT_TABS.values()) else 55
            column.set('width', str(max(widths[i], min(widest, limit), numeric)))
        for row in root.find(MAIN + 'sheetData'):
            n = int(row.get('r'))
            row.set('ht', '26' if (name, n) in self.heading else '18')
            if n in self.totals[name]:
                # The passive Finance layout already supplies bold text and bold decimal styles.
                for cell in row:
                    cell.set('s', '4' if cell.get('t') == 'n' else '3')
        if self.notes[name]:
            merges = ET.SubElement(root, MAIN + 'mergeCells', count=str(len(self.notes[name])))
            for n in sorted(self.notes[name]):
                ET.SubElement(merges, MAIN + 'mergeCell', ref=f'B{n}:{last}{n}')
        ET.SubElement(root, MAIN + 'pageMargins', left='.35', right='.35', top='.5', bottom='.5',
                      header='.2', footer='.2')
        ET.SubElement(root, MAIN + 'pageSetup', orientation='landscape', fitToWidth='1', fitToHeight='0')
        return pack(root)

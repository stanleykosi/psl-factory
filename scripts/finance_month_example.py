"""Build twelve importable CSV extracts, never report cells or model replies.

All organisations, prices, shared costs and amounts are illustrative. Running
this file creates a new directory. It has no credentials or network calls.
"""
import csv
from collections import defaultdict
from io import StringIO
from pathlib import Path


def extracts():
    fields = {
        'sales': 'customer code product unit quantity rate activity classification_ref',
        'costs': 'account code unit amount',
        'pay': 'code unit amount',
        'split': 'pool unit weight',
        'position': 'basis account code amount',
        'cash': 'code amount',
        'budget': 'code amount',
        'bills': 'customer invoice due type amount tax',
        'settlements': 'customer invoice type amount',
        'control': 'account amount',
        'banks': 'account amount',
        'plan': 'direction line description amount received customer invoice',
    }
    rows = defaultdict(list)
    customers = [
        ('Demo Switch', 'baas', 'verification', 'BaaS', 10000, 20),
        ('Demo Retail', 'it', 'it', 'IT Services', 1, 400000),
        ('Demo Stores', 'maintenance', 'subscription', 'SaaS', 100, 1500),
        ('Demo Savings', 'implementation', 'core_banking', 'Bank', 1, 130000),
    ]
    for month in range(1, 5):
        date = f'2026-{month:02d}-'
        for i, (client, code, service, unit, qty, price) in enumerate(customers):
            ref = f'{month:02d}-{i+1}'
            if i == 0:
                qty += month * 1000
            rows['sales'].append([date+'05', 'USE-'+ref, client, code, service, unit, qty, price, '', ''])
            rows['split'].append([date+'01', 'W-'+ref, '@delivery', unit, (4, 3, 2, 1)[i]])
            bill = 'INV-'+ref
            rows['bills'].append([date+'06', 'AR-'+ref, client, bill, date+'20', 'invoice', qty*price, 0])
            paid = qty*price if month < 4 else (200000, 60000, 130000, 50000)[i]
            rows['settlements'].append([date+'19', 'BANK-'+ref, client, bill, 'receipt', paid])
        rows['costs'].extend([
            [date+'06', f'VER-{month}', '5100', 'baas_cost', 'BaaS', 40000],
            [date+'11', f'DEV-{month}', '5200', 'development_cost', 'IT Services', 60000],
            [date+'15', f'RENT-{month}', '6100', 'rent', '@delivery', 50000],
        ])
        rows['pay'].extend([
            [date+'25', f'PAY-{month}', 'salary', '@delivery', 280000],
            [date+'25', f'PEN-{month}', 'employer_pension', '@delivery', 20000],
        ])
    rows['settlements'].append(['2026-04-23', 'BANK-RETURN', 'Demo Switch', 'INV-04-1', 'reversal', 20000])
    rows['control'] = [['2026-04-30', 'AR-CONTROL', '1200', 540000]]
    rows['position'] = [
        ['2026-01-01', 'OPEN-1', 'opening', '1000', 'bank', 800000],
        ['2026-01-01', 'OPEN-2', 'opening', '3100', 'capital', 800000],
        ['2026-04-30', 'CLOSE-1', 'closing', '1000', 'bank', 2180000],
        ['2026-04-30', 'CLOSE-2', 'closing', '1200', 'other_assets', 540000],
        ['2026-04-30', 'CLOSE-3', 'closing', '3100', 'capital', 800000],
    ]
    rows['cash'] = [['2026-04-30', 'none', '', '']]
    for month in range(1, 13):
        for code, amount in [('baas', 250000), ('it', 400000), ('maintenance', 150000),
                             ('implementation', 130000), ('baas_cost', 40000), ('development_cost', 60000),
                             ('rent', 50000), ('salary', 280000), ('employer_pension', 20000)]:
            rows['budget'].append([f'2026-{month:02d}-01', f'T-{month}-{code}', code, amount])
    rows['banks'] = [['2026-05-01', 'BAL-1', 'Operations', 1800000],
                     ['2026-05-01', 'BAL-2', 'Collections', 380000]]
    for i, (customer, *_) in enumerate(customers):
        rows['plan'].append([f'2026-0{5+i//2}-12', f'OPEN-{i}', 'in', (8, 10, 9, 12)[i],
                             'April collection', '', 0, customer, f'INV-04-{i+1}'])
    for month in range(5, 10):
        date = f'2026-{month:02d}-'
        rows['plan'].extend([
            [date+'08', f'NET-{month}', 'in', 3, 'New net service fees', 300000, 0, '', ''],
            [date+'25', f'STAFF-{month}', 'out', 17, 'Staff costs', 300000, 0, '', ''],
            [date+'27', f'OPS-{month}', 'out', 21, 'Suppliers and rent', 150000, 0, '', ''],
        ])
    for name, headings in fields.items():
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(['date', 'reference', *headings.split()])
        writer.writerows(rows[name])
        yield ('2026-05' if name in ('banks', 'plan') else '2026-04'), name, output.getvalue().encode()


if __name__ == '__main__':
    target = Path('synthetic-finance-april')
    target.mkdir()
    for period, source, data in extracts():
        (target / f'{period}-{source}.csv').write_bytes(data)

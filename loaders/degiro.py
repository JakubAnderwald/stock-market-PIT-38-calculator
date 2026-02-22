"""DEGIRO CSV loaders."""

import csv
from datetime import datetime
from .utils import parse_eu


def load_degiro_transactions(path):
    """Load DEGIRO Transactions.csv into list of dicts."""
    rows = []
    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.reader(f)
        next(reader)  # skip header
        for r in reader:
            if len(r) < 17 or not r[0].strip():
                continue
            rows.append({
                'date': datetime.strptime(r[0].strip(), '%d-%m-%Y'),
                'product': r[2].strip(),
                'isin': r[3].strip(),
                'qty': parse_eu(r[6]),
                'price': parse_eu(r[7]),
                'price_ccy': r[8].strip(),
                'local_val': parse_eu(r[9]),
                'local_ccy': r[10].strip(),
                'val_eur': parse_eu(r[11]),
                'fx_rate': parse_eu(r[12]),
                'autofx': parse_eu(r[13]),
                'fee': parse_eu(r[14]),
                'total_eur': parse_eu(r[15]),
                'source': 'DEGIRO',
            })
    return rows


def load_degiro_account(path):
    """Load DEGIRO Account.csv into list of dicts."""
    rows = []
    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.reader(f)
        next(reader)
        for r in reader:
            if len(r) < 11 or not r[0].strip():
                continue
            try:
                d1 = datetime.strptime(r[0].strip(), '%d-%m-%Y')
            except ValueError:
                continue
            try:
                vd = datetime.strptime(r[2].strip(), '%d-%m-%Y')
            except ValueError:
                vd = d1
            rows.append({
                'date': d1,
                'value_date': vd,
                'product': r[3].strip(),
                'isin': r[4].strip(),
                'desc': r[5].strip(),
                'rate': r[6].strip(),
                'ccy': r[7].strip(),
                'amount': parse_eu(r[8]) if len(r) > 8 else 0.0,
                'order_id': r[11].strip() if len(r) > 11 else '',
            })
    return rows

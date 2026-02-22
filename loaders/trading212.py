"""Trading 212 CSV loader."""

import csv
from datetime import datetime


def load_trading212_transactions(path):
    """Load Trading 212 CSV into list of dicts.

    CSV columns: Action, Time, ISIN, Ticker, Name, Notes, ID,
    No. of shares, Price/share, Currency (Price/share), Exchange rate,
    Total, Currency (Total), Currency conversion fee, Currency (conversion fee)
    """
    rows = []
    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.reader(f)
        next(reader)  # skip header
        for r in reader:
            if len(r) < 13:
                continue
            action = r[0].strip()
            if action.lower() == 'deposit':
                continue  # skip deposits
            try:
                date = datetime.strptime(r[1].strip()[:10], '%Y-%m-%d')
            except ValueError:
                continue
            try:
                qty = float(r[7].strip()) if r[7].strip() else 0.0
            except ValueError:
                qty = 0.0
            try:
                price = float(r[8].strip()) if r[8].strip() else 0.0
            except ValueError:
                price = 0.0
            price_ccy = r[9].strip() if len(r) > 9 else ''
            try:
                total = float(r[11].strip()) if r[11].strip() else 0.0
            except ValueError:
                total = 0.0
            total_ccy = r[12].strip() if len(r) > 12 else ''
            try:
                conv_fee = float(r[13].strip()) if len(r) > 13 and r[13].strip() else 0.0
            except ValueError:
                conv_fee = 0.0
            conv_fee_ccy = r[14].strip() if len(r) > 14 else ''

            is_buy = 'buy' in action.lower()
            rows.append({
                'date': date,
                'action': action,
                'isin': r[2].strip(),
                'ticker': r[3].strip(),
                'name': r[4].strip(),
                'qty': qty if is_buy else -qty,
                'price': price,
                'price_ccy': price_ccy,
                'total': total,
                'total_ccy': total_ccy,
                'conv_fee': conv_fee,
                'conv_fee_ccy': conv_fee_ccy,
                'source': 'Trading212',
            })
    return rows

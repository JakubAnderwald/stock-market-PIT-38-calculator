"""Revolut crypto CSV loader."""

import csv
from datetime import datetime
from .utils import parse_pln


def load_revolut_crypto(path):
    """Load Revolut krypto.csv (Polish locale) into list of dicts."""
    months = {'sty': 1, 'lut': 2, 'mar': 3, 'kwi': 4, 'maj': 5, 'cze': 6,
              'lip': 7, 'sie': 8, 'wrz': 9, 'lis': 11, 'gru': 12}
    rows = []
    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.reader(f)
        next(reader)
        for r in reader:
            if len(r) < 7:
                continue
            # Parse Polish-locale date: "25 maj 2025, 17:49:11"
            try:
                dp = r[6].strip().strip('"').split(',')[0].split()
                day, mon_s, year = int(dp[0]), dp[1].lower()[:3], int(dp[2])
                mon = months.get(mon_s, 0)
                if mon_s.startswith('pa'):
                    mon = 10  # encoding issue with "paź"
                date = datetime(year, mon, day)
            except Exception:
                continue
            rows.append({
                'symbol': r[0].strip(),
                'type': r[1].strip(),
                'value_pln': parse_pln(r[4]),
                'fees_pln': parse_pln(r[5]),
                'date': date,
            })
    return rows

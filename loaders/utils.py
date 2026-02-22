"""Shared helpers for data loaders."""

from datetime import timedelta
import re


def parse_eu(val):
    """European number: '1.234,56' -> 1234.56"""
    if val is None or str(val).strip() in ('', '-'):
        return 0.0
    s = str(val).strip().strip('"')
    s = s.replace('.', '').replace(',', '.')
    return float(s)


def parse_pln(val):
    """Parse '2 000,00 PLN' -> 2000.0"""
    if val is None or str(val).strip() == '':
        return 0.0
    s = str(val).strip().strip('"')
    s = s.replace(' PLN', '').replace('PLN', '').strip()
    s = s.replace('\xc2\xa0', '').replace('\xa0', '').replace(' ', '')
    s = s.replace('.', '').replace(',', '.')
    return float(s)


def add_business_days(start_date, days):
    """Add N business days (skipping weekends)."""
    current = start_date
    added = 0
    while added < days:
        current += timedelta(days=1)
        if current.weekday() < 5:  # Mon-Fri
            added += 1
    return current


def parse_usd_amount(s):
    """Parse 'US$44.20' or '-US$1.42' or '€0' -> float."""
    if not s or s.strip() in ('', '-'):
        return 0.0
    s = s.strip()
    negative = False
    if s.startswith('-'):
        negative = True
        s = s[1:]
    s = s.replace('US$', '').replace('€', '').replace(',', '')
    try:
        val = float(s)
    except ValueError:
        return 0.0
    return -val if negative else val

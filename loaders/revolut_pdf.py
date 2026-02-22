"""Revolut P&L PDF parser using pdfplumber."""

import re
import pdfplumber
from .utils import parse_usd_amount


def _detect_currency(page_text):
    """Detect currency from page header (USD or EUR)."""
    if 'USD Profit and Loss' in page_text:
        return 'usd'
    if 'EUR Profit and Loss' in page_text:
        return 'eur'
    return None


def _classify_settle_days(name, isin, config=None):
    """Determine settlement days for a Revolut sell.

    - Treasury/Bond/T-Bill: T+0
    - Config overrides by ISIN
    - Default stocks: T+1
    """
    # Check config overrides first
    if config:
        overrides = config.get('settlement_overrides', {})
        if overrides and isin in overrides:
            return overrides[isin]

    # Heuristic: government bonds settle T+0
    bond_keywords = ('treasury', 'bond', 't-bill', 'tbill')
    combined = (name + ' ' + isin).lower()
    for kw in bond_keywords:
        if kw in combined:
            return 0

    # US Treasury ISINs start with US912
    if isin.startswith('US912'):
        return 0

    # Name pattern: sovereign issuer + coupon rate (e.g. "United States of America 4.5% 11/25")
    if re.search(r'\d+\.?\d*%\s+\d{2}/\d{2}', name):
        return 0

    # Default: stocks T+1
    return 1


def load_revolut_sells(pdf_path, tax_year, config=None):
    """Parse sell transactions from Revolut P&L PDF.

    Returns list of dicts: {date_buy, date_sell, symbol, name, isin,
    cost_usd, proceeds_usd, fees_usd, settle_days, currency}
    """
    all_sells = []
    totals_expected = {}  # currency -> {cost, proceeds, fees}
    totals_parsed = {}

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if not text:
                continue

            currency = _detect_currency(text)
            if currency is None:
                continue

            # Only process pages with "Sells" header/section
            if 'Sells' not in text:
                continue

            lines = text.split('\n')
            _parse_sells_from_lines(lines, all_sells, currency, config,
                                    totals_expected, totals_parsed)

    # Validate totals (against ALL rows, before year filtering)
    for ccy in totals_expected:
        exp = totals_expected[ccy]
        got = totals_parsed.get(ccy, {'cost': 0, 'proceeds': 0, 'fees': 0})
        for field in ('cost', 'proceeds', 'fees'):
            if abs(exp.get(field, 0) - got.get(field, 0)) > 0.02:
                print(f"  WARNING: Revolut {ccy.upper()} sells total mismatch "
                      f"for {field}: expected {exp[field]:.2f}, "
                      f"parsed {got[field]:.2f}")

    # Filter by tax year
    return [s for s in all_sells if int(s['date_sell'][:4]) == tax_year]


def _parse_sells_from_lines(lines, sells, currency, config,
                            totals_expected, totals_parsed):
    """Parse sell rows from extracted text lines."""
    # Pattern for a sell data line:
    # 2025-07-28 2025-08-11 IONQ IonQ US46222L1089 US 0.9997738 US$44.20 US$44.38 US$0.18 US$0.01
    sell_pattern = re.compile(
        r'^(\d{4}-\d{2}-\d{2})\s+'   # date_acquired
        r'(\d{4}-\d{2}-\d{2})\s+'    # date_sold
        r'(\S+)\s+'                    # symbol
        r'(.+?)\s+'                    # security name (greedy but bounded)
        r'([A-Z]{2}\w{8,})\s+'        # ISIN
        r'([A-Z]{2})\s+'              # country
        r'([\d.,]+)\s+'               # quantity
        r'([US$€\d.,\-]+)\s+'         # cost basis
        r'([US$€\d.,\-]+)\s+'         # gross proceeds
        r'([US$€\d.,\-]+)\s+'         # gross PnL
        r'([US$€\d.,\-]+)'            # fees
    )

    # Total line pattern
    total_pattern = re.compile(
        r'^Total\s+'
        r'([US$€\d.,\-]+)\s+'         # total cost
        r'([US$€\d.,\-]+)\s+'         # total proceeds
        r'([US$€\d.,\-]+)\s+'         # total PnL
        r'([US$€\d.,\-]+)'            # total fees
    )

    if currency not in totals_parsed:
        totals_parsed[currency] = {'cost': 0.0, 'proceeds': 0.0, 'fees': 0.0}

    for line in lines:
        line = line.strip()

        # Try total line
        m_total = total_pattern.match(line)
        if m_total:
            totals_expected[currency] = {
                'cost': parse_usd_amount(m_total.group(1)),
                'proceeds': parse_usd_amount(m_total.group(2)),
                'fees': abs(parse_usd_amount(m_total.group(4))),
            }
            continue

        # Try sell data line
        m = sell_pattern.match(line)
        if not m:
            continue

        date_buy = m.group(1)
        date_sell = m.group(2)
        symbol = m.group(3)
        name = m.group(4).strip()
        isin = m.group(5)
        cost = parse_usd_amount(m.group(8))
        proceeds = parse_usd_amount(m.group(9))
        fees = abs(parse_usd_amount(m.group(11)))

        settle_days = _classify_settle_days(name, isin, config)

        sells.append({
            'date_buy': date_buy,
            'date_sell': date_sell,
            'symbol': symbol,
            'name': name,
            'isin': isin,
            'cost_usd': cost,
            'proceeds_usd': proceeds,
            'fees_usd': fees,
            'settle_days': settle_days,
            'currency': currency,
        })

        totals_parsed[currency]['cost'] += cost
        totals_parsed[currency]['proceeds'] += proceeds
        totals_parsed[currency]['fees'] += fees


def load_revolut_dividends(pdf_path, tax_year):
    """Parse dividend/coupon payments from Revolut P&L PDF.

    Returns list of dicts: {date, name, isin, currency, gross, wht}
    """
    all_dividends = []
    totals_expected = {}
    totals_parsed = {}

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if not text:
                continue

            currency = _detect_currency(text)
            if currency is None:
                continue

            if 'Other income & fees' not in text:
                continue

            # Only process pages with the dividend table header
            if 'Date Description Security name ISIN' not in text:
                continue

            lines = text.split('\n')
            _parse_dividends_from_lines(lines, all_dividends, currency,
                                        totals_expected, totals_parsed)

    # Validate totals (against ALL rows, before year filtering)
    for ccy in totals_expected:
        exp = totals_expected[ccy]
        got = totals_parsed.get(ccy, {'gross': 0, 'wht': 0})
        for field in ('gross', 'wht'):
            if abs(exp.get(field, 0) - got.get(field, 0)) > 0.02:
                print(f"  WARNING: Revolut {ccy.upper()} dividend total "
                      f"mismatch for {field}: expected {exp[field]:.2f}, "
                      f"parsed {got[field]:.2f}")

    # Filter by tax year
    return [d for d in all_dividends if int(d['date'][:4]) == tax_year]


def _parse_dividends_from_lines(lines, dividends, currency,
                                 totals_expected, totals_parsed):
    """Parse dividend rows from extracted text lines."""
    # Dividend line pattern:
    # 2025-05-16 US91282CFW64 United States of America 4.5% 11/25 dividend US91282CFW64 US US$2.25 - US$2.25
    div_pattern = re.compile(
        r'^(\d{4}-\d{2}-\d{2})\s+'       # date
        r'(\S+)\s+'                        # ISIN (in description)
        r'(.+?)\s+dividend\s+'             # security name + "dividend"
        r'([A-Z]{2}\w{8,})\s+'             # ISIN (column)
        r'([A-Z]{2})\s+'                   # country
        r'([US$€\d.,\-]+)\s+'              # gross amount
        r'([US$€\d.,\-]+)\s+'              # withholding tax (or "-")
        r'([US$€\d.,\-]+)'                 # net amount
    )

    # Total line
    total_pattern = re.compile(
        r'^Total\s+'
        r'([US$€\d.,\-]+)\s+'             # total gross
        r'([US$€\d.,\-]+)\s+'             # total WHT
        r'([US$€\d.,\-]+)'                # total net
    )

    if currency not in totals_parsed:
        totals_parsed[currency] = {'gross': 0.0, 'wht': 0.0}

    for line in lines:
        line = line.strip()

        # Try total line
        m_total = total_pattern.match(line)
        if m_total:
            totals_expected[currency] = {
                'gross': parse_usd_amount(m_total.group(1)),
                'wht': abs(parse_usd_amount(m_total.group(2))),
            }
            continue

        # Try dividend data line
        m = div_pattern.match(line)
        if not m:
            continue

        date = m.group(1)
        isin = m.group(4)
        name = m.group(3).strip()
        gross = parse_usd_amount(m.group(6))
        wht_raw = m.group(7).strip()
        wht = 0.0 if wht_raw == '-' else abs(parse_usd_amount(wht_raw))

        dividends.append({
            'date': date,
            'name': name,
            'isin': isin,
            'currency': currency,
            'gross_usd': gross,
            'wht_usd': wht,
        })

        totals_parsed[currency]['gross'] += gross
        totals_parsed[currency]['wht'] += wht

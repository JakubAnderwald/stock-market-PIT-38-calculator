#!/usr/bin/env python3
"""
tax_engine.py - PIT-38 Tax Engine (generic, year-agnostic)
Consolidates data from DEGIRO (CSV), Revolut (PDF/CSV) and Trading 212 (CSV).
Tax year and file paths are read from data/config.yaml.
"""

import os
import sys
import argparse
from datetime import datetime
from collections import defaultdict

import yaml

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from nbp_api import NBPConverter
from loaders import (load_degiro_transactions, load_degiro_account,
                     load_revolut_sells, load_revolut_dividends,
                     load_revolut_crypto, load_trading212_transactions,
                     add_business_days)


def load_config(data_dir):
    """Load config.yaml from data directory."""
    config_path = os.path.join(data_dir, 'config.yaml')
    with open(config_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def fmt(val):
    """Format number with 2 decimals and thousands sep."""
    return f"{val:,.2f}"


def main():
    parser = argparse.ArgumentParser(description='PIT-38 Tax Engine')
    parser.add_argument('--year', type=int, default=None,
                        help='Tax year (overrides config.yaml)')
    parser.add_argument('--data-dir', type=str, default=None,
                        help='Data directory (default: ./data)')
    args = parser.parse_args()

    data_dir = args.data_dir or os.path.join(BASE_DIR, 'data')
    config = load_config(data_dir)
    tax_year = args.year or config['tax_year']

    cache_file = os.path.join(data_dir, 'nbp_cache.json')
    nbp = NBPConverter(cache_file=cache_file)

    def t1(currency, date_str):
        return nbp.get_t_minus_1_rate(currency, date_str)

    files = config.get('data_files', {})

    print("=" * 70)
    print(f"  PIT-38 TAX REPORT FOR YEAR {tax_year}")
    print("=" * 70)

    # ---------------------------------------------------
    # Load data sources based on feature flags
    # ---------------------------------------------------
    degiro_txn = []
    degiro_acc = []
    if config.get('enable_degiro', True):
        degiro_txn = load_degiro_transactions(
            os.path.join(data_dir, files['degiro_transactions']))
        degiro_acc = load_degiro_account(
            os.path.join(data_dir, files['degiro_account']))

    revolut_sells = []
    revolut_divs = []
    if config.get('enable_revolut_stocks', True):
        pdf_path = os.path.join(data_dir, files['revolut_pnl'])
        revolut_sells = load_revolut_sells(pdf_path, tax_year, config)
        revolut_divs = load_revolut_dividends(pdf_path, tax_year)

    crypto = []
    if config.get('enable_revolut_crypto', True):
        crypto = load_revolut_crypto(
            os.path.join(data_dir, files['revolut_crypto']))

    t212_txn = []
    if config.get('enable_trading212', True):
        t212_txn = load_trading212_transactions(
            os.path.join(data_dir, files['trading212']))

    total_revenue = 0.0  # poz. 22
    total_cost = 0.0     # poz. 23

    # ==============================================
    # SEKCJA C - ODPŁATNE ZBYCIE PAPIERÓW WARTOŚCIOWYCH
    # ==============================================
    print("\n" + "-" * 70)
    print("  SEKCJA C - ODPŁATNE ZBYCIE PAPIERÓW WARTOŚCIOWYCH")
    print("-" * 70)

    settle_defaults = config.get('settlement_defaults', {})
    degiro_settle = settle_defaults.get('degiro', 2)

    # Build FIFO buy queues per ISIN (all years, all brokers)
    buys = defaultdict(list)
    for tx in sorted(degiro_txn, key=lambda x: x['date']):
        if tx['qty'] > 0:
            buys[tx['isin']].append({
                'date': tx['date'],
                'remaining': tx['qty'],
                'total_qty': tx['qty'],
                'local_val': abs(tx['local_val']),
                'local_ccy': tx['local_ccy'],
                'autofx': abs(tx['autofx']),
                'fee': abs(tx['fee']),
                'price': tx['price'],
                'price_ccy': tx['price_ccy'],
                'source': 'DEGIRO',
            })

    # Add Trading 212 buys to FIFO queues
    for tx in sorted(t212_txn, key=lambda x: x['date']):
        if tx['qty'] > 0:
            buys[tx['isin']].append({
                'date': tx['date'],
                'remaining': tx['qty'],
                'total_qty': tx['qty'],
                'local_val': abs(tx['total']),
                'local_ccy': tx['total_ccy'],
                'autofx': 0.0,
                'fee': abs(tx['conv_fee']),
                'price': tx['price'],
                'price_ccy': tx['price_ccy'],
                'source': 'Trading212',
            })

    # Process DEGIRO sells in tax year
    sells_year = [tx for tx in degiro_txn
                  if tx['qty'] < 0 and tx['date'].year == tax_year]

    print(f"\n  DEGIRO - Sales:\n")
    for sell in sorted(sells_year, key=lambda x: x['date']):
        sd = sell['date'].strftime('%Y-%m-%d')
        sq = abs(sell['qty'])
        sv = abs(sell['local_val'])
        sc = sell['local_ccy']

        # D-1 of T+2 settlement date
        sell_settle = add_business_days(sell['date'], degiro_settle).strftime('%Y-%m-%d')
        rate_sell = t1(sc, sell_settle)
        rev_pln = sv * rate_sell

        # Sell-side fees (transaction fee only, AutoFX excluded per reference)
        eur_rate_sell = t1('eur', sell_settle)
        sell_fees_pln = abs(sell['fee']) * eur_rate_sell

        print(f"  {sd}: SELL {sq:.0f} {sell['product'][:45]}")
        print(f"    Przychód: {sv:,.2f} {sc} × {rate_sell:.4f} = {rev_pln:,.2f} PLN")

        # FIFO matching
        to_match = sq
        cost_pln = 0.0
        buy_fees_pln = 0.0
        for b in buys.get(sell['isin'], []):
            if to_match <= 0:
                break
            if b['remaining'] <= 0:
                continue
            matched = min(to_match, b['remaining'])
            frac = matched / b['total_qty']
            bd = b['date'].strftime('%Y-%m-%d')

            # Settlement depends on source broker
            b_settle_days = degiro_settle if b['source'] == 'DEGIRO' else 1
            buy_settle = add_business_days(b['date'], b_settle_days).strftime('%Y-%m-%d')

            # Cost basis in local currency -> PLN
            cost_local = b['local_val'] * (matched / b['total_qty'])
            rate_buy = t1(b['local_ccy'], buy_settle)
            c = cost_local * rate_buy
            cost_pln += c

            # Buy-side fees (transaction fee only, proportional)
            if b['source'] == 'DEGIRO':
                eur_rate_buy = t1('eur', buy_settle)
                bf = b['fee'] * frac * eur_rate_buy
            else:
                # Trading 212: conv_fee already in total_ccy
                fee_rate = t1(b['local_ccy'], buy_settle)
                bf = b['fee'] * frac * fee_rate
            buy_fees_pln += bf

            print(f"    FIFO: {matched:.0f} units from {bd} "
                  f"@ {b['price']:.4f} {b['price_ccy']} → {c:,.2f} PLN")

            b['remaining'] -= matched
            to_match -= matched

        total_this_cost = cost_pln + buy_fees_pln + sell_fees_pln
        pnl = rev_pln - total_this_cost
        print(f"    Acquisition cost:    {cost_pln:,.2f} PLN")
        print(f"    Fees (buy):          {buy_fees_pln:,.2f} PLN")
        print(f"    Fees (sell):         {sell_fees_pln:,.2f} PLN")
        print(f"    Total cost:          {total_this_cost:,.2f} PLN")
        print(f"    Profit/Loss:         {pnl:,.2f} PLN\n")

        total_revenue += rev_pln
        total_cost += total_this_cost

    # ==============================================
    # SEKCJA C - REVOLUT SELLS
    # ==============================================
    print(f"  REVOLUT - Sales:\n")
    for s in revolut_sells:
        ds = s['date_sell']
        db = s['date_buy']
        ccy = s.get('currency', 'usd')
        # D-1 of settlement date (T+1 for stocks, T+0 for bonds)
        settle_sell = add_business_days(datetime.strptime(ds, '%Y-%m-%d'), s['settle_days']).strftime('%Y-%m-%d')
        settle_buy = add_business_days(datetime.strptime(db, '%Y-%m-%d'), s['settle_days']).strftime('%Y-%m-%d')
        rate_s = t1(ccy, settle_sell)
        rate_b = t1(ccy, settle_buy)

        rev = s['proceeds_usd'] * rate_s
        cost = s['cost_usd'] * rate_b
        fees = s['fees_usd'] * rate_s  # fees use sell settlement rate
        pnl = rev - cost - fees

        print(f"  {ds}: SELL {s['symbol']} ({s['name']})")
        print(f"    Przychód:  {s['proceeds_usd']:>8.2f} {ccy.upper()} × {rate_s:.4f} = {rev:>10,.2f} PLN")
        print(f"    Koszty:    {s['cost_usd']:>8.2f} {ccy.upper()} × {rate_b:.4f} = {cost:>10,.2f} PLN")
        print(f"    Fees:      {s['fees_usd']:>8.2f} {ccy.upper()} × {rate_s:.4f} = {fees:>10,.2f} PLN")
        print(f"    Profit/Loss: {pnl:>10,.2f} PLN\n")

        total_revenue += rev
        total_cost += cost + fees

    # ==============================================
    # SEKCJA C - DEGIRO ADDITIONAL COSTS
    # ==============================================
    print(f"  DEGIRO - Additional costs {tax_year}:\n")

    # Connection Fees
    conn_pln = 0.0
    for e in degiro_acc:
        if f'Exchange Connection Fee {tax_year}' in e['desc']:
            fee = abs(e['amount'])
            fd = e['date'].strftime('%Y-%m-%d')
            r = t1('eur', fd)
            fp = fee * r
            conn_pln += fp
            print(f"    {fd}: {e['desc'][:55]}")
            print(f"      {fee:.2f} EUR × {r:.4f} = {fp:.2f} PLN")
    print(f"    Total Connection Fees: {conn_pln:.2f} PLN\n")

    # Negative interest (Odsetki)
    interest_pln = 0.0
    for e in degiro_acc:
        if e['desc'] in ('Odsetki', 'Flatex Interest') \
                and e['date'].year == tax_year and e['amount'] < 0:
            fee = abs(e['amount'])
            fd = e['date'].strftime('%Y-%m-%d')
            r = t1('eur', fd)
            fp = fee * r
            interest_pln += fp
            print(f"    {fd}: Odsetki {fee:.2f} EUR × {r:.4f} = {fp:.2f} PLN")
    print(f"    Total Interest: {interest_pln:.2f} PLN\n")

    # ADR/GDR Pass-Through Fees
    adr_pln = 0.0
    for e in degiro_acc:
        if 'Pass-Through Fee' in e['desc'] and e['date'].year == tax_year:
            fee = abs(e['amount'])
            fd = e['date'].strftime('%Y-%m-%d')
            r = t1(e['ccy'], fd)
            fp = fee * r
            adr_pln += fp
            print(f"    {fd}: ADR/GDR Fee {fee:.2f} {e['ccy']} × {r:.4f} = {fp:.2f} PLN")
    print(f"    Total ADR/GDR Fees: {adr_pln:.2f} PLN\n")

    extra_costs = conn_pln + interest_pln + adr_pln
    total_cost += extra_costs

    print("=" * 70)
    print("  SEKCJA C - PODSUMOWANIE")
    print(f"  Poz. 22 (Przychód):    {fmt(total_revenue):>14} PLN  →  {round(total_revenue):>10,} PLN")
    print(f"  Poz. 23 (Koszty):      {fmt(total_cost):>14} PLN  →  {round(total_cost):>10,} PLN")
    dochod_c = total_revenue - total_cost
    print(f"  Dochód/Strata:         {fmt(dochod_c):>14} PLN  →  {round(dochod_c):>10,} PLN")
    print("=" * 70)

    # ==============================================
    # SEKCJA E - KRYPTOWALUTY (poz. 34-37)
    # ==============================================
    print("\n" + "-" * 70)
    print("  SEKCJA E - KRYPTOWALUTY")
    print("-" * 70 + "\n")

    crypto_cost = 0.0
    crypto_rev = 0.0
    for c in crypto:
        if c['date'].year != tax_year:
            continue
        tp = c['type'].lower()
        if 'kupno' in tp or 'buy' in tp:
            cost = c['value_pln'] + c['fees_pln']
            crypto_cost += cost
            print(f"  {c['date'].strftime('%Y-%m-%d')}: Buy {c['symbol']}")
            print(f"    Value: {c['value_pln']:,.2f} + Fees: {c['fees_pln']:,.2f}"
                  f" = {cost:,.2f} PLN")
        elif 'sprzeda' in tp or 'sell' in tp:
            crypto_rev += c['value_pln']
            print(f"  {c['date'].strftime('%Y-%m-%d')}: Sell {c['symbol']}")
            print(f"    Przychód: {c['value_pln']:,.2f} PLN")

    print(f"\n  Poz. 34 (Przychód):  {round(crypto_rev):>10,} PLN")
    print(f"  Poz. 35 (Koszty):    {round(crypto_cost):>10,} PLN")
    print(f"  Dochód/Strata:       {round(crypto_rev - crypto_cost):>10,} PLN")

    # ==============================================
    # SEKCJA G - DYWIDENDY I INNE PRZYCHODY Z UDZIAŁU W ZYSKACH
    # ==============================================
    print("\n" + "-" * 70)
    print("  SEKCJA G - DYWIDENDY I INNE PRZYCHODY Z UDZIAŁU W ZYSKACH")
    print("-" * 70 + "\n")

    div_gross_pln = 0.0
    div_wht_pln = 0.0

    # DEGIRO dividends
    print("  DEGIRO:\n")
    for e in degiro_acc:
        if 'Dywidenda' in e['desc'] and e['date'].year == tax_year:
            amt = e['amount']
            fd = e['date'].strftime('%Y-%m-%d')
            r = t1(e['ccy'], fd)
            gpln = amt * r
            div_gross_pln += gpln
            print(f"    {fd}: {e['product'][:45]}")
            print(f"      {amt:.2f} {e['ccy']} × {r:.4f} = {gpln:.2f} PLN"
                  f"  (WHT: 0.00 PLN)")

    # Revolut dividends
    print("\n  REVOLUT:\n")
    for d in revolut_divs:
        dd = d['date']
        ccy = d.get('currency', 'usd')
        r = t1(ccy, dd)
        gpln = d['gross_usd'] * r
        wpln = d['wht_usd'] * r
        div_gross_pln += gpln
        div_wht_pln += wpln
        print(f"    {dd}: {d['name']}")
        print(f"      {d['gross_usd']:.2f} {ccy.upper()} × {r:.4f} = {gpln:.2f} PLN"
              f"  (WHT: {wpln:.2f} PLN)")

    tax_19 = div_gross_pln * 0.19
    credit = min(div_wht_pln, tax_19)
    to_pay_g = tax_19 - credit

    print(f"\n  Dywidendy brutto:       {fmt(div_gross_pln):>12} PLN  →  {round(div_gross_pln):>8,} PLN")
    print(f"  Podatek 19%:            {fmt(tax_19):>12} PLN  →  {round(tax_19):>8,} PLN")
    print(f"  WHT zapłacony:          {fmt(div_wht_pln):>12} PLN  →  {round(div_wht_pln):>8,} PLN")
    print(f"  WHT odliczenie:         {fmt(credit):>12} PLN  →  {round(credit):>8,} PLN")
    print(f"  Do dopłaty w PL:        {fmt(to_pay_g):>12} PLN  →  {round(to_pay_g):>8,} PLN")

    # ==============================================
    # FINAL SUMMARY
    # ==============================================
    print("\n" + "=" * 70)
    print(f"  PODSUMOWANIE PIT-38 ZA ROK {tax_year}")
    print("=" * 70 + "\n")

    dc = round(dochod_c)
    de = round(crypto_rev - crypto_cost)

    print(f"  SEKCJA C (Akcje/ETF):")
    print(f"    Poz. 22 - Przychód:     {round(total_revenue):>10,} PLN")
    print(f"    Poz. 23 - Koszty:       {round(total_cost):>10,} PLN")
    print(f"    Dochód/Strata:          {dc:>10,} PLN")

    print(f"\n  SEKCJA E (Kryptowaluty):")
    print(f"    Poz. 34 - Przychód:     {round(crypto_rev):>10,} PLN")
    print(f"    Poz. 35 - Koszty:       {round(crypto_cost):>10,} PLN")
    print(f"    Dochód/Strata:          {de:>10,} PLN")

    print(f"\n  SEKCJA G (Dywidendy):")
    print(f"    Przychód brutto:        {round(div_gross_pln):>10,} PLN")
    print(f"    Podatek 19%:            {round(tax_19):>10,} PLN")
    print(f"    WHT odliczenie:         {round(div_wht_pln):>10,} PLN")
    print(f"    Do zapłaty:             {round(to_pay_g):>10,} PLN")

    tax_c = round(max(0, dc) * 0.19)
    tax_e = round(max(0, de) * 0.19)
    tax_g = round(to_pay_g)
    total_tax = tax_c + tax_e + tax_g

    print(f"\n  {'─' * 50}")
    print(f"  ŁĄCZNY PODATEK:")
    print(f"    Sekcja C (19%):         {tax_c:>10,} PLN")
    print(f"    Sekcja E (19%):         {tax_e:>10,} PLN")
    print(f"    Sekcja G:               {tax_g:>10,} PLN")
    print(f"    RAZEM DO ZAPŁATY:       {total_tax:>10,} PLN")
    print("=" * 70)


if __name__ == '__main__':
    main()

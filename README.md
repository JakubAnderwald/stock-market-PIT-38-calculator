# PIT-38 Stock Market Tax Calculator

A Python tool for calculating the Polish **PIT-38** tax declaration from stock market, ETF, bond, cryptocurrency, and dividend income. Consolidates data from three brokers: **DEGIRO** (CSV), **Revolut** (PDF + CSV), and **Trading 212** (CSV).

## Features

- Automatic NBP exchange rate lookups (T-1 rule) via the NBP public API
- FIFO cost matching across brokers and years
- Three PIT-38 sections: **C** (stocks/ETF/bonds), **E** (crypto), **G** (dividends)
- Settlement date handling (T+0, T+1, T+2) per broker and asset type
- Persistent NBP rate cache to avoid redundant API calls

## Requirements

- Python 3.8+
- [PyYAML](https://pypi.org/project/PyYAML/)
- [pdfplumber](https://pypi.org/project/pdfplumber/)

Install dependencies:

```bash
pip install -r requirements.txt
```

## Usage

1. Place your data files (CSV, PDF) in the `data/` directory.
2. Copy `data/config.example.yaml` to `data/config.yaml` and set the tax year and file names.
3. Run:

```bash
python tax_engine.py
```

Or override the tax year from the command line:

```bash
python tax_engine.py --year 2025
```

## Overview

The script produces three sections of the PIT-38 tax form:

- **Sekcja C** (poz. 22/23) — Capital gains from stocks, ETFs, and bonds
- **Sekcja E** (poz. 34-37) — Cryptocurrency costs and revenue
- **Sekcja G** (poz. 47-49) — Foreign dividends

---

## Configuration

All year-specific settings live in `data/config.yaml`:

```yaml
tax_year: 2025          # Which tax year to compute
data_files:             # Paths relative to data/ directory
  degiro_transactions: "Transactions.csv"
  degiro_account: "Account.csv"
  revolut_pnl: "revolut_profit_and_loss.pdf"
  revolut_crypto: "revolut_crypto.csv"
  trading212: "trading212.csv"
settlement_defaults:    # Settlement cycle per broker/asset
  us_stocks: 1          # T+1
  eu_stocks: 1          # T+1
  us_treasury: 0        # T+0
  degiro: 2             # T+2
enable_degiro: true     # Feature flags to skip brokers
enable_revolut_stocks: true
enable_revolut_crypto: true
enable_trading212: true
```

CLI usage: `python tax_engine.py` (reads config), `python tax_engine.py --year 2026` (override year).

---

## Data Sources

| Source | File | Format | What it provides |
|--------|------|--------|------------------|
| DEGIRO trades | `data/Transactions.csv` | CSV, European numbers (`1.234,56`), dates `DD-MM-YYYY` | Buy/sell transactions with prices, fees |
| DEGIRO account | `data/Account.csv` | CSV, European numbers | Dividends, connection fees, interest, ADR fees |
| Revolut stocks/bonds | `data/*.pdf` | PDF (parsed via pdfplumber) | Sell transactions, dividend payments |
| Revolut crypto | `data/*.csv` | CSV, Polish locale (`2 000,00 PLN`, dates like `25 maj 2025`) | Crypto buys/sells |
| Trading 212 | `data/*.csv` | CSV | Buy/sell transactions |

---

## Currency Conversion — The NBP T-1 Rule

Every foreign currency amount must be converted to PLN using the **NBP mid rate from the last business day before the relevant date**. The `nbp_api.py` module fetches these rates from the NBP public API, searching backwards up to 10 days to skip weekends and holidays. Rates are cached to a JSON file (`data/nbp_cache.json`) for persistence across runs.

**Critical caveat — "relevant date" differs by context:**

| Context | Relevant date for NBP lookup | Example |
|---------|------------------------------|---------|
| DEGIRO buy/sell | **Settlement date** (trade + T+2 business days) | Trade Fri 2025-03-21 → settle Tue 2025-03-25 → NBP rate from Mon 2025-03-24 |
| Revolut US stocks | **Settlement date** (trade + T+1 business day) | Trade Mon 2025-07-28 → settle Tue 2025-07-29 → NBP rate from Mon 2025-07-28 |
| Revolut US Treasury | **Trade date** (T+0 settlement) | Trade 2025-11-18 → NBP rate from Mon 2025-11-17 |
| Account entries (fees, dividends, interest) | **Posting date** (column 0 of Account.csv) | Posted 2025-05-30 → NBP rate from 2025-05-29 |
| Revolut dividends | **Payment date** (as stated in PDF) | Date 2025-05-16 → NBP rate from 2025-05-15 |

**Why settlement date, not trade date?** Polish tax law requires the NBP rate from the day before the transaction "settles" (ownership transfers). For equities, settlement lags the trade by T+2 (DEGIRO/LSE) or T+1 (Revolut/US stocks). This was confirmed by cross-referencing with PodatekGieldowy.pl output.

**Why posting date, not value date?** Account.csv has two date columns: posting date (col 0, when DEGIRO booked it) and value date (col 2, when it economically applies). The reference tool uses posting date. This matters for year boundaries.

---

## Sekcja C — Stocks/ETF/Bonds (FIFO Method)

### Step 1: Build FIFO buy queues

All buy transactions from DEGIRO and Trading 212 (from all years) are sorted by date and grouped by ISIN into queues. Each queue entry tracks:
- Original quantity, remaining quantity
- Local value in trade currency
- Transaction fee (DEGIRO: EUR, Trading 212: conversion fee currency)

### Step 2: Process DEGIRO sells (tax year only)

For each sell transaction:

1. **Revenue** = `local_value × NBP_rate(D-1 of T+2 settlement)`
2. **FIFO matching**: consume shares from the oldest buy lots for this ISIN
   - For each matched lot: `cost = proportional_share_of_buy_value × NBP_rate(D-1 of buy settlement)`
   - Buy fees (proportional): `buy_txn_fee × (matched/total) × NBP_rate(D-1 of buy settlement)`
3. **Sell fees**: `sell_txn_fee × NBP_EUR_rate(D-1 of sell settlement)`
4. **Total cost** = cost basis + buy fees + sell fees

**AutoFX fees are excluded.** DEGIRO charges two types of fees: the transaction fee (`Opłata transakcyjna`) and the AutoFX currency conversion fee (`Opłaty AutoFX`). Only the transaction fee is included in costs. The AutoFX fee is treated as an exchange spread, not a deductible trading cost.

### Step 3: Process Revolut sells

Sell transactions are parsed from the Revolut P&L PDF using `pdfplumber`. Settlement days are determined by heuristic:
- **US stocks**: `settle_days=1` (T+1)
- **US Treasury/bonds**: `settle_days=0` (T+0) — detected by ISIN prefix US912 or bond coupon notation in name
- Can be overridden per ISIN via `settlement_overrides` in config

For each:
1. **Revenue** = `proceeds × NBP_rate(D-1 of settlement)`
2. **Cost** = `cost_basis × NBP_rate(D-1 of buy settlement)`
3. **Fees** go to the **cost side**: `fees × sell_rate`

### Step 4: DEGIRO additional costs

Scanned from `Account.csv` using posting date (col 0) for both year filtering and NBP rate lookups:

- **Connection Fees**: Entries containing `"Exchange Connection Fee {year}"`. Annual platform access fees per exchange (EUR).
- **Negative interest**: Entries with description `"Odsetki"` or `"Flatex Interest"`, negative amounts only. Cash balance interest charges (EUR).
- **ADR/GDR Pass-Through Fees**: Entries containing `"Pass-Through Fee"`. Administrative fees on depositary receipts.

All added to Sekcja C costs.

---

## Sekcja E — Cryptocurrency

Parsed from Revolut crypto CSV (Polish locale with month names like `maj`, `sie`, `gru`).

- Only tax year transactions
- **Buy cost** = value + fees (both already in PLN)
- Costs are declared in the year incurred, even without any sells
- Unmatched costs carry forward as "koszty niepotrącone" (undeducted costs) to future years

---

## Sekcja G — Foreign Dividends

Two sources:

1. **DEGIRO dividends** from `Account.csv`: entries with `"Dywidenda"` in description, **posting date** in tax year. Converted at `NBP_rate(D-1 of posting_date)`.

2. **Revolut dividends** from P&L PDF: parsed via `pdfplumber`. Converted at `NBP_rate(D-1 of payment_date)`.

Tax calculation:
- 19% of gross dividend in PLN
- Minus withholding tax paid abroad (capped at 19%)
- Result = difference to pay in Poland

---

## Final Tax Computation

| Section | Formula |
|---------|---------|
| C (19% of income) | `max(0, revenue - cost) × 0.19` → rounded to full zlotys |
| E (19% of income) | `max(0, crypto_revenue - crypto_cost) × 0.19` → rounded |
| G (difference) | `gross × 0.19 - WHT_credit` → rounded |
| **Total** | Sum of all three |

All final PIT-38 amounts are rounded to full zlotys (standard rounding).

---

## Architecture

```
tax_engine.py          Main engine: config loading, FIFO matching, tax computation
nbp_api.py             NBP currency converter with persistent JSON cache
loaders/
  __init__.py           Re-exports all loaders
  utils.py              Shared helpers: parse_eu(), parse_pln(), add_business_days()
  degiro.py             DEGIRO CSV parsers (Transactions.csv, Account.csv)
  revolut_pdf.py        Revolut P&L PDF parser (pdfplumber)
  revolut_crypto.py     Revolut crypto CSV parser (Polish locale)
  trading212.py         Trading 212 CSV parser
data/
  config.yaml           Year-specific configuration (not committed — see config.example.yaml)
  *.csv, *.pdf          Source data files (not committed)
  nbp_cache.json        Persistent NBP rate cache (auto-generated, not committed)
```

---

## Known Caveats and Edge Cases

1. **The `add_business_days()` function skips weekends but not Polish/foreign holidays.** In practice, NBP publishes rates on all weekdays, and the `t1()` function searches backwards if a rate is missing, so this hasn't caused issues.

2. **DEGIRO's Account.csv has two date columns** that differ by 1-3 days. Using the wrong one shifts NBP rates and can change which tax year an item falls into.

3. **AutoFX fees (DEGIRO) are intentionally excluded** from deductible costs, matching the PodatekGieldowy.pl reference. This is a conservative interpretation; some tax advisors might argue they are deductible.

4. **Crypto costs carry forward**: costs from years with no sells become "koszty niepotrącone" (undeducted costs) that carry to future years when the crypto is eventually sold.

5. **Revolut PDF parsing** depends on the standard Revolut Securities Europe UAB P&L format. If Revolut changes their PDF layout, the regex patterns in `loaders/revolut_pdf.py` may need updating. The parser validates parsed row totals against the PDF's Total row and prints warnings on mismatch.

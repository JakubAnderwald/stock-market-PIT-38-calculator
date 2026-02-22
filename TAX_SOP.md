# Operational Objective
You are a tax agent. Write and execute a Python script that consolidates data from CSV files (DEGIRO, Trading 212, Revolut) and PDF (Revolut Profit and Loss) to fill out the PIT-38 tax declaration for a given tax year.

# 1. Data Sources
- CSV (Transactions): Primary source of buy/sell operations.
- CSV (Account/Cash): Critical source of ancillary costs (DEGIRO).
- PDF (Revolut): Source of dividend and stock data for Revolut (parsed automatically via pdfplumber).
- CSV (Revolut crypto): Source of cryptocurrency data.
- Configuration: `data/config.yaml` — tax year, file paths, feature flags.

# 2. Iron Tax Rules (Apply in code)
- T-1 RULE: Every foreign currency amount (USD, EUR, GBP) MUST be converted to PLN using the NBP mid rate from the last business day before the transaction settlement date. Use the `nbp_api.py` module for this.
- FIFO METHOD: Match sells to the oldest buys by ISIN (across all years and brokers).
- COSTS (Always include):
    * Transaction commissions.
    * "Connection Fee" (Exchange access fee — look in Account.csv).
    * "Pass-Through Fee" (ADR/GDR fees).
    * Negative interest on cash balance.
- EXCLUDED COSTS:
    * AutoFX fees (currency conversion) — treated as spread, not a deductible cost.

# 3. Instrument-Specific Rules
- STOCKS/ETF: Result (Przychód - Koszty) goes to Sekcja C (poz. 22 i 23).
- CRYPTOCURRENCY:
    * Load data from Revolut crypto CSV.
    * Declare purchase costs in the year incurred (Sekcja E, poz. 35/37), even if there are no sells.
- DIVIDENDS (Sekcja G):
    * Calculate gross income in PLN (using T-1 rule).
    * Compute tax due in Poland (19% of gross).
    * Subtract tax paid abroad (Withholding Tax), capped at 19%.
    * Result is the "difference to pay in Poland".

# 4. Workflow
1. Place data files (CSV, PDF) in the `data/` directory.
2. Update `data/config.yaml` — set the tax year and file names.
3. Run: `python tax_engine.py` (or `python tax_engine.py --year XXXX` to override the year).
4. The script will automatically parse the Revolut PDF, extracting transactions and dividends.
5. Output: final report with amounts rounded to full zlotys.

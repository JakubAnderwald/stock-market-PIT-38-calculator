"""Loaders package — data parsers for PIT-38 tax engine."""

from .degiro import load_degiro_transactions, load_degiro_account
from .revolut_pdf import load_revolut_sells, load_revolut_dividends
from .revolut_crypto import load_revolut_crypto
from .trading212 import load_trading212_transactions
from .utils import parse_eu, parse_pln, add_business_days

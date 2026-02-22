import urllib.request
import json
import os
from datetime import datetime, timedelta

class NBPConverter:
    def __init__(self, cache_file=None):
        self.cache = {}
        self.cache_file = cache_file
        if cache_file and os.path.exists(cache_file):
            try:
                with open(cache_file, 'r') as f:
                    self.cache = json.load(f)
            except (json.JSONDecodeError, IOError):
                self.cache = {}

    def _save_cache(self):
        if self.cache_file:
            with open(self.cache_file, 'w') as f:
                json.dump(self.cache, f, indent=2, sort_keys=True)

    def get_t_minus_1_rate(self, currency: str, transaction_date_str: str) -> float:
        """Get NBP mid rate from the last business day before the transaction date."""
        currency = currency.lower()
        if currency == 'pln':
            return 1.0

        trans_date = datetime.strptime(transaction_date_str, '%Y-%m-%d')

        for i in range(1, 10):
            target_date = trans_date - timedelta(days=i)
            target_date_str = target_date.strftime('%Y-%m-%d')

            cache_key = f"{currency}_{target_date_str}"
            if cache_key in self.cache:
                return self.cache[cache_key]

            url = f"http://api.nbp.pl/api/exchangerates/rates/a/{currency}/{target_date_str}/?format=json"

            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req) as response:
                    data = json.loads(response.read().decode())
                    rate = data['rates'][0]['mid']
                    self.cache[cache_key] = rate
                    self._save_cache()
                    return rate
            except urllib.error.HTTPError as e:
                if e.code == 404:  # No rate for this day (weekend/holiday), searching further back
                    continue
                raise Exception(f"NBP API error: {e}")
            except Exception as e:
                raise Exception(f"Network error: {e}")

        raise ValueError(f"Could not find NBP rate for {currency} before {transaction_date_str}")

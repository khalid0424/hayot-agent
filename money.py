"""Multi-currency helper for HayotBot.

Base currency is configurable (default RUB) and stored in settings.
FX rates are stored as RUB-per-1-unit, so converting anything to the base
currency is: amount * rate[cur] / rate[base].
"""
import json

import database as db

import config

CURRENCIES = ["TRY", "RUB", "USD", "TJS"]
SYMBOL = {"TRY": "₺", "RUB": "₽", "USD": "$", "TJS": "смн"}
NAME_TJ = {"TRY": "лира", "RUB": "рубль", "USD": "доллар", "TJS": "сомони"}

# RUB per 1 unit of currency (sane defaults; user tunes with /setrate)
DEFAULT_RATES = {"TRY": 2.4, "RUB": 1.0, "USD": 80.0, "TJS": 7.5}

# accept many ways the user might type a currency
_ALIASES = {
    "try": "TRY", "лира": "TRY", "лир": "TRY", "tl": "TRY", "₺": "TRY", "лиры": "TRY",
    "rub": "RUB", "руб": "RUB", "рубл": "RUB", "рубль": "RUB", "р": "RUB", "₽": "RUB", "rur": "RUB",
    "usd": "USD", "доллар": "USD", "долл": "USD", "$": "USD", "бакс": "USD",
    "tjs": "TJS", "сомони": "TJS", "сомонӣ": "TJS", "смн": "TJS", "tj": "TJS", "сом": "TJS",
}


def base_currency():
    return db.get_setting("base_currency", config.CURRENCY_DEFAULT)


def set_base_currency(cur):
    cur = normalize(cur) or config.CURRENCY_DEFAULT
    db.set_setting("base_currency", cur)
    return cur


def rates():
    raw = db.get_setting("fx_rates")
    r = dict(DEFAULT_RATES)
    if raw:
        try:
            r.update(json.loads(raw))
        except Exception:
            pass
    return r


def set_rate(cur, rub_per_unit):
    cur = normalize(cur)
    if not cur:
        return None
    r = rates()
    r[cur] = float(rub_per_unit)
    db.set_setting("fx_rates", json.dumps(r))
    return cur


def normalize(token):
    """Map a free-text currency token to a canonical code, or None."""
    if not token:
        return None
    t = token.strip().lower()
    if t.upper() in CURRENCIES:
        return t.upper()
    return _ALIASES.get(t)


def to_base(amount, currency):
    r = rates()
    base = base_currency()
    rub = amount * r.get(currency, 1.0)
    return rub / r.get(base, 1.0)


def convert(amount, from_cur, to_cur):
    r = rates()
    rub = amount * r.get(from_cur, 1.0)
    return rub / r.get(to_cur, 1.0)


def fmt(amount, currency=None):
    cur = currency or base_currency()
    return f"{amount:,.0f} {SYMBOL.get(cur, cur)}".replace(",", " ")


def fmt_base(amount):
    return fmt(amount, base_currency())


def account_balance(account_id, in_currency=None):
    """Net balance of an account, converted to `in_currency` (default base)."""
    target = in_currency or base_currency()
    total = 0.0
    for row in db.account_ledger(account_id):
        total += convert(row["amount"], row["currency"], target)
    return total


def account_balances(in_currency=None):
    """[(account_row, balance)] for all active accounts."""
    out = []
    for acc in db.list_accounts():
        out.append((acc, account_balance(acc["id"], in_currency)))
    return out

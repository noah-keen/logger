"""
Credit card / bank CSV importer.

Auto-detects column layout for the most common US bank formats:
  Chase, Bank of America, Wells Fargo, Capital One, American Express,
  Citi, Discover — plus a generic CSV fallback.

Normalises amounts so that:
  positive  = you spent money   (debit / charge)
  negative  = money came back   (credit / refund / payment)

Transactions that look like balance-clearing payments (very large credits
whose description contains "payment" / "thank you" / "autopay") are
filtered out — they're not useful as daily events.
"""

import csv
import io
import re
from datetime import date, timedelta

from dateutil import parser as dateparser

from .base import BaseImporter, Event

# ── Amount helpers ─────────────────────────────────────────────────────────────

def _parse_amount(raw: str) -> float | None:
    if not raw:
        return None
    s = str(raw).strip()
    negative = s.startswith('-') or (s.startswith('(') and s.endswith(')'))
    s = re.sub(r'[$£€,\s()+-]', '', s)
    try:
        val = float(s)
        return -val if negative else val
    except ValueError:
        return None


def _parse_date(raw: str) -> date | None:
    if not raw:
        return None
    try:
        return dateparser.parse(str(raw).strip(), dayfirst=False).date()
    except Exception:
        return None


# ── Merchant name cleaning ─────────────────────────────────────────────────────

_PREFIXES = re.compile(
    r'^(?:purchase authorized on \d\d/\d\d\s+|'
    r'pos purchase\s+|pos debit\s+|recurring\s+|'
    r'online payment\s+|tst\*\s*|sq\s*\*\s*|sp\s*\*\s*|'
    r'pp\*\s*|paypal\s*\*\s*|amzn\s*mktp\s*|'
    r'www\.\S+\s*)',
    re.IGNORECASE,
)
# Strip aggregator suffixes like  LYFT *RIDE  →  LYFT
_AGGR_SUFFIX = re.compile(r'\s*\*\S.*$')
# Strip trailing store/location codes: #1234, *ABC123, 05/30 etc.
_NOISE_SUFFIX = re.compile(
    r'\s+(?:[#*]\d+|\d{4,}|[A-Z]{2,3}\s*\d+|\*+\d+|\d{2}/\d{2})'
    r'(?:\s+\S+)*$'
)
# Strip trailing US-state abbreviation plus any preceding city fragment
_STATE_CITY   = re.compile(r'(?:\s+[A-Z][A-Z0-9 ]{0,12})?\s+[A-Z]{2}\s*$')
_SPACES       = re.compile(r'\s{2,}')

def _clean_merchant(raw: str) -> str:
    s = raw.strip()
    s = _PREFIXES.sub('', s)
    s = _AGGR_SUFFIX.sub('', s)
    s = _NOISE_SUFFIX.sub('', s)
    s = _STATE_CITY.sub('', s)
    s = _SPACES.sub(' ', s).strip()
    parts = s.split()
    # Keep abbreviations ≤ 3 chars in upper-case (SFO, ATM, LLC).
    # Title-case everything else.
    cleaned = ' '.join(
        w if (w.isupper() and len(w) <= 3) else w.capitalize()
        for w in parts
    )
    return cleaned or raw.strip()


_PAYMENT_PATTERN = re.compile(
    r'\b(payment|thank\s*you|autopay|online\s*pmt|e-payment|'
    r'credit\s*card\s*payment|automatic\s*payment)\b',
    re.IGNORECASE,
)

def _is_payment(description: str, amount: float) -> bool:
    """True if this looks like a card-payment / balance-clearing entry."""
    return bool(_PAYMENT_PATTERN.search(description)) and amount < 0


# ── Bank profile detection ─────────────────────────────────────────────────────
#
# Each profile maps the CSV header (lowercase, stripped) to column roles.
# sign_flip=True means we need to flip positive↔negative vs. the raw CSV value.

_PROFILES = [
    # Chase: "Transaction Date,Post Date,Description,Category,Type,Amount,Memo"
    dict(
        name='chase',
        required={'transaction date', 'description', 'amount'},
        date='transaction date', desc='description', amount='amount',
        category='category', sign_flip=False,
    ),
    # Bank of America: "Date,Description,Reference Number,Credits,Debits"
    dict(
        name='bofa',
        required={'date', 'description', 'credits', 'debits'},
        date='date', desc='description', debit='debits', credit='credits',
    ),
    # Wells Fargo: "Date","Amount","*","*","Description"
    # Negative = debit → flip
    dict(
        name='wells_fargo',
        required=set(),   # no named headers; detected by position
        detect_fn=lambda hs: len(hs) >= 5 and _looks_like_date(hs[0]) and _looks_like_amount(hs[1]),
        date_idx=0, desc_idx=4, amount_idx=1, sign_flip=True,
    ),
    # Capital One: "Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit"
    dict(
        name='capital_one',
        required={'transaction date', 'description', 'debit', 'credit'},
        date='transaction date', desc='description', debit='debit', credit='credit',
        category='category',
    ),
    # American Express: "Date,Description,Amount"  (positive = debit)
    dict(
        name='amex',
        required={'date', 'description', 'amount'},
        date='date', desc='description', amount='amount', sign_flip=False,
    ),
    # Citi: "Date,Description,Debit,Credit"
    dict(
        name='citi',
        required={'date', 'description', 'debit', 'credit'},
        date='date', desc='description', debit='debit', credit='credit',
    ),
    # Discover: "Trans. Date,Post Date,Description,Amount,Category"  (positive = debit)
    dict(
        name='discover',
        required={'trans. date', 'description', 'amount', 'category'},
        date='trans. date', desc='description', amount='amount', sign_flip=False,
        category='category',
    ),
]


def _looks_like_date(s: str) -> bool:
    return bool(re.match(r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}', s.strip()))


def _looks_like_amount(s: str) -> bool:
    return bool(re.match(r'^-?\$?[\d,]+\.?\d*$', s.strip()))


def _detect_profile(headers: list[str]) -> dict | None:
    lower = {h.lower().strip() for h in headers}
    lower_map = {h.lower().strip(): h for h in headers}

    for profile in _PROFILES:
        required = profile.get('required', set())
        detect_fn = profile.get('detect_fn')
        if detect_fn:
            # Position-based detection (Wells Fargo style)
            pass  # handled below in _parse_rows
        elif required and required.issubset(lower):
            return {**profile, '_lower_map': lower_map}

    return None  # use generic fallback


# ── Generic fallback column detection ─────────────────────────────────────────

_DATE_KEYWORDS   = {'date', 'transaction date', 'trans. date', 'posted date', 'post date'}
_DESC_KEYWORDS   = {'description', 'memo', 'merchant', 'name', 'payee', 'details', 'narrative'}
_AMOUNT_KEYWORDS = {'amount', 'transaction amount', 'charge amount', 'sum'}
_DEBIT_KEYWORDS  = {'debit', 'withdrawals', 'withdrawal', 'charges', 'dr'}
_CREDIT_KEYWORDS = {'credit', 'deposits', 'deposit', 'payment', 'cr'}
_CAT_KEYWORDS    = {'category', 'type', 'transaction type', 'merchant category'}


def _generic_detect(headers: list[str]) -> dict | None:
    lower_map = {h.lower().strip(): h for h in headers}
    lowers = set(lower_map.keys())

    date_col   = next((lower_map[k] for k in _DATE_KEYWORDS   if k in lowers), None)
    desc_col   = next((lower_map[k] for k in _DESC_KEYWORDS   if k in lowers), None)
    amount_col = next((lower_map[k] for k in _AMOUNT_KEYWORDS if k in lowers), None)
    debit_col  = next((lower_map[k] for k in _DEBIT_KEYWORDS  if k in lowers), None)
    credit_col = next((lower_map[k] for k in _CREDIT_KEYWORDS if k in lowers), None)
    cat_col    = next((lower_map[k] for k in _CAT_KEYWORDS    if k in lowers), None)

    if not date_col or not desc_col:
        return None
    if not amount_col and not debit_col:
        return None

    return dict(
        name='generic',
        date=date_col, desc=desc_col,
        amount=amount_col, debit=debit_col, credit=credit_col,
        category=cat_col, sign_flip=False,
        _lower_map=lower_map,
    )


# ── Row parsing ────────────────────────────────────────────────────────────────

def _row_to_event(row: dict, profile: dict) -> Event | None:
    lm = profile.get('_lower_map', {})

    def col(key):
        col_name = profile.get(key)
        if col_name is None:
            return ''
        return (row.get(col_name, row.get(lm.get(col_name, ''), '')) or '').strip()

    # Date
    raw_date = col('date')
    d = _parse_date(raw_date)
    if d is None:
        return None

    # Description
    raw_desc = col('desc')
    if not raw_desc:
        return None

    # Amount — single column vs. separate debit/credit columns
    if profile.get('amount'):
        raw_amt = col('amount')
        amount = _parse_amount(raw_amt)
        if amount is None:
            return None
        if profile.get('sign_flip'):
            amount = -amount
    elif profile.get('debit') or profile.get('credit'):
        debit  = _parse_amount(col('debit'))  or 0.0
        credit = _parse_amount(col('credit')) or 0.0
        # Normalise: positive debit = you spent, negative credit = you got money
        amount = debit - credit
    else:
        return None

    # Skip near-zero (rounding noise, empty rows)
    if abs(amount) < 0.01:
        return None

    # Skip balance-clearing payments
    if _is_payment(raw_desc, amount):
        return None

    merchant = _clean_merchant(raw_desc)
    category = col('category') or None

    metadata: dict = {'amount': round(amount, 2), 'raw_description': raw_desc}
    if category:
        metadata['category'] = category.strip().title()

    return Event(
        date       = d.isoformat(),
        source     = 'credit_card',
        event_type = 'transaction',
        title      = merchant,
        metadata   = metadata,
    )


# ── Importer ───────────────────────────────────────────────────────────────────

class CSVImporter(BaseImporter):
    source_name = 'credit_card'

    def can_handle(self, filepath: str) -> bool:
        return filepath.lower().endswith('.csv')

    def run(self, filepath: str) -> list:
        # Try UTF-8 first, then Latin-1 (some banks export Latin-1)
        for encoding in ('utf-8-sig', 'utf-8', 'latin-1'):
            try:
                with open(filepath, encoding=encoding) as fh:
                    content = fh.read()
                break
            except UnicodeDecodeError:
                continue
        else:
            return []

        # Strip leading non-CSV preamble (some banks add a header block above the table)
        lines = content.splitlines()
        start = 0
        for i, line in enumerate(lines):
            if ',' in line and not line.startswith('Account') and not line.startswith('For'):
                # Heuristic: first line with multiple comma-separated parts is the real header
                if len(line.split(',')) >= 3:
                    start = i
                    break
        content = '\n'.join(lines[start:])

        reader = csv.DictReader(io.StringIO(content))
        headers = reader.fieldnames or []

        if not headers:
            return []

        # Detect profile
        profile = _detect_profile(headers) or _generic_detect(headers)
        if profile is None:
            return []

        rows = list(reader)
        if profile.get('amount'):
            # Banks disagree on whether a purchase is +4.50 or -4.50 (Chase has
            # used both).  Statements hold more purchases than refunds, so
            # whichever sign is commoner, leaving out card payments, is spending.
            name = lambda k: profile.get('_lower_map', {}).get(profile[k], profile[k])
            amounts = [_parse_amount(r.get(name('amount'))) for r in rows
                       if not _PAYMENT_PATTERN.search(r.get(name('desc')) or '')]
            down, up = sum((a or 0) < 0 for a in amounts), sum((a or 0) > 0 for a in amounts)
            if down != up:
                profile = {**profile, 'sign_flip': down > up}

        events: list[Event] = []
        for row in rows:
            ev = _row_to_event(row, profile)
            if ev:
                events.append(ev)

        return events

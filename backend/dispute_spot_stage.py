# dispute_spot_stage.py
# Bulletproof transaction spotting with:
# - Local parsing first (no false merchant/amount)
# - Optional LLM extraction (no response_format usage)
# - Robust filtering + "already disputed" handling
# - Always returns consistent output for Streamlit

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

TXN_CSV = DATA_DIR / "transactions.csv"
DISPUTES_JSON = DATA_DIR / "disputes.json"

# If you want to constrain merchants to known ones in the data
STOPWORDS = {
    "transaction", "transactions", "txn", "txns", "charge", "charges",
    "dispute", "disputes", "past", "all", "show", "me", "only", "just",
    "last", "month", "months", "week", "weeks", "today", "yesterday",
    "jan", "january", "feb", "february", "mar", "march", "apr", "april",
    "may", "jun", "june", "jul", "july", "aug", "august", "sep", "sept",
    "september", "oct", "october", "nov", "november", "dec", "december",
    "around", "approx", "approximately", "near", "about", "on", "in", "for"
}

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


@dataclass
class ParsedQuery:
    merchant: Optional[str] = None
    amount: Optional[float] = None
    amount_tolerance: float = 15.0
    txn_id: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    wants_list_only: bool = False  # e.g., "last 3 months", "Jan 2025"
    raw: str = ""


def _safe_float(x: Any) -> Optional[float]:
    try:
        if x is None:
            return None
        return float(x)
    except Exception:
        return None


def _load_transactions_df() -> pd.DataFrame:
    if not TXN_CSV.exists():
        raise FileNotFoundError(f"Missing transactions file: {TXN_CSV}")
    df = pd.read_csv(TXN_CSV)
    # Normalize expected columns
    # Required: txn_id, date, merchant, amount
    # Optional: account_number
    for col in ["txn_id", "date", "merchant", "amount"]:
        if col not in df.columns:
            raise ValueError(f"transactions.csv missing required column '{col}'")

    df["txn_id"] = df["txn_id"].astype(str)
    df["merchant"] = df["merchant"].astype(str)
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.date
    df = df.dropna(subset=["date", "amount"])
    return df


def _load_disputes_store() -> Dict[str, Any]:
    # disputes.json format expectation:
    # { "active_disputes": { "<txn_id>": { "status": "...", ... } }, "cases": [ ... ] }
    if not DISPUTES_JSON.exists():
        return {"active_disputes": {}, "cases": []}
    try:
        with open(DISPUTES_JSON, "r", encoding="utf-8") as f:
            obj = json.load(f)
        if not isinstance(obj, dict):
            return {"active_disputes": {}, "cases": []}
        obj.setdefault("active_disputes", {})
        obj.setdefault("cases", [])
        if not isinstance(obj["active_disputes"], dict):
            obj["active_disputes"] = {}
        if not isinstance(obj["cases"], list):
            obj["cases"] = []
        return obj
    except Exception:
        return {"active_disputes": {}, "cases": []}


def lookup_active_dispute(txn_id: str, disputes_store: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    active = (disputes_store or {}).get("active_disputes", {}) or {}
    info = active.get(str(txn_id))
    return info if isinstance(info, dict) else None


def _normalize_text(q: str) -> str:
    q = (q or "").strip()
    q = re.sub(r"\s+", " ", q)
    return q


def _extract_txn_id(q: str) -> Optional[str]:
    # txn 101280 / TXN101280 / 101280
    m = re.search(r"\btxn[\s\-_:]*([0-9]{4,})\b", q, flags=re.I)
    if m:
        return m.group(1)
    m = re.search(r"\b([0-9]{5,})\b", q)  # fallback: any 5+ digit number
    if m:
        return m.group(1)
    return None


def _extract_amount(q: str) -> Optional[float]:
    # Only treat as amount if preceded by $ or words like around/about/near/for OR looks like currency
    # Prevent "last 3 months" -> 3.0 by requiring context if number < 20
    ql = q.lower()

    # $742.10 or usd 742
    m = re.search(r"\$\s*([0-9]{1,6}(?:\.[0-9]{1,2})?)", ql)
    if m:
        return float(m.group(1))

    # "around 742" / "about 700" / "near 200" / "for 120"
    m = re.search(r"\b(around|about|approx|approximately|near|for)\s+\$?\s*([0-9]{1,6}(?:\.[0-9]{1,2})?)\b", ql)
    if m:
        return float(m.group(2))

    # Bare number: accept only if >= 20 (avoid capturing "3 months")
    m = re.search(r"\b([0-9]{2,6}(?:\.[0-9]{1,2})?)\b", ql)
    if m:
        val = float(m.group(1))
        if val >= 20:
            return val

    return None


def _parse_month_year(q: str) -> Optional[Tuple[date, date]]:
    ql = q.lower()
    # "Jan 2025" or "January 2025"
    m = re.search(r"\b(jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug|august|sep|sept|september|oct|october|nov|november|dec|december)\s+(20\d{2})\b", ql)
    if not m:
        return None
    mon = MONTH_MAP[m.group(1)]
    year = int(m.group(2))
    start = date(year, mon, 1)
    # end: last day of month
    if mon == 12:
        end = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(year, mon + 1, 1) - timedelta(days=1)
    return start, end


def _parse_relative_window(q: str, today: Optional[date] = None) -> Optional[Tuple[date, date]]:
    today = today or date.today()
    ql = q.lower()

    if re.search(r"\blast\s+month\b", ql) or re.search(r"\blast\s+1\s+month\b", ql):
        start = today - timedelta(days=30)
        return start, today

    m = re.search(r"\blast\s+(\d{1,2})\s+months\b", ql)
    if m:
        n = int(m.group(1))
        start = today - timedelta(days=30 * n)
        return start, today

    if re.search(r"\blast\s+week\b", ql) or re.search(r"\blast\s+1\s+week\b", ql):
        start = today - timedelta(days=7)
        return start, today

    m = re.search(r"\blast\s+(\d{1,2})\s+weeks\b", ql)
    if m:
        n = int(m.group(1))
        start = today - timedelta(days=7 * n)
        return start, today

    if re.search(r"\btoday\b", ql):
        return today, today

    if re.search(r"\byesterday\b", ql):
        y = today - timedelta(days=1)
        return y, y

    return None


def _extract_merchant_guess(q: str, known_merchants: Optional[List[str]] = None) -> Optional[str]:
    """
    Tries to find a merchant token/phrase.
    - If known_merchants is provided, picks the best substring match.
    - Otherwise uses heuristic: first meaningful word(s) that are not stopwords.
    """
    q_norm = _normalize_text(q)
    ql = q_norm.lower()

    # If known merchants, do robust substring matching (best hit wins)
    if known_merchants:
        best = None
        best_len = 0
        for m in known_merchants:
            ml = str(m).strip().lower()
            if not ml:
                continue
            if ml in ql:
                if len(ml) > best_len:
                    best = m
                    best_len = len(ml)
        if best:
            return str(best)

    # Heuristic: remove numbers/keywords and pick remaining words
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9&\-']*", q_norm.lower())
    tokens = [t for t in tokens if t not in STOPWORDS]
    if not tokens:
        return None

    # Join first 1-3 tokens as merchant phrase
    return " ".join(tokens[:3]).strip() or None


def _looks_like_list_request_only(q: str) -> bool:
    ql = q.lower()
    # If user says only time window and no merchant/amount/txn id keywords
    if re.search(r"\blast\s+\d+\s+months\b", ql) or "last month" in ql or re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", ql):
        # But if they also wrote a merchant-like token, not list-only
        if re.search(r"\b(amazon|walmart|target|fuelup|uber|lyft|apple|google|netflix)\b", ql):
            return False
        # If contains "around/about/$/txn" then not list-only
        if re.search(r"\b(around|about|near|\$|txn)\b", ql):
            return False
        return True
    if "show me all" in ql or "all transactions" in ql or "all past" in ql:
        return True
    return False


def _try_llm_parse(query: str, known_merchants: List[str]) -> Optional[ParsedQuery]:
    """
    Optional LLM extraction:
    - Uses OPENAI_API_KEY if available
    - Avoids response_format to prevent your error
    - If anything fails -> returns None
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None

    try:
        # Compatible with OpenAI python SDK v1 style (chat.completions)
        from openai import OpenAI  # type: ignore
        client = OpenAI(api_key=api_key)

        merchant_list = ", ".join(sorted(set([str(m) for m in known_merchants if str(m).strip()])))
        system = (
            "You extract transaction search filters from a user sentence.\n"
            "Return ONLY valid JSON (no markdown, no commentary) with keys:\n"
            "{"
            "\"merchant\": string|null,"
            "\"amount\": number|null,"
            "\"txn_id\": string|null,"
            "\"time_window\": {\"type\": \"last_n_months\"|\"last_n_weeks\"|\"last_month\"|\"month_year\"|\"none\", "
            "\"n\": number|null, \"month\": number|null, \"year\": number|null}"
            "}\n"
            "Rules:\n"
            "- If user says 'last 3 months' and nothing else, set time_window accordingly and leave merchant/amount null.\n"
            "- NEVER treat the number in 'last 3 months' as amount.\n"
            "- Merchant should be one of known merchants if possible: " + merchant_list + "\n"
        )
        user = f"User text: {query}"

        resp = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0,
        )
        content = resp.choices[0].message.content or ""
        content = content.strip()

        # Extract JSON safely
        m = re.search(r"\{.*\}", content, flags=re.S)
        if not m:
            return None
        obj = json.loads(m.group(0))

        pq = ParsedQuery(raw=query)
        if isinstance(obj.get("merchant"), str) and obj["merchant"].strip():
            pq.merchant = obj["merchant"].strip()
        pq.amount = _safe_float(obj.get("amount"))
        if isinstance(obj.get("txn_id"), str) and obj["txn_id"].strip():
            pq.txn_id = obj["txn_id"].strip()

        tw = obj.get("time_window") or {}
        if isinstance(tw, dict):
            ttype = str(tw.get("type") or "none").lower()
            today = date.today()
            if ttype == "last_month":
                pq.start_date = today - timedelta(days=30)
                pq.end_date = today
                pq.wants_list_only = (pq.merchant is None and pq.amount is None and pq.txn_id is None)
            elif ttype == "last_n_months":
                n = int(tw.get("n") or 3)
                pq.start_date = today - timedelta(days=30 * n)
                pq.end_date = today
                pq.wants_list_only = (pq.merchant is None and pq.amount is None and pq.txn_id is None)
            elif ttype == "last_n_weeks":
                n = int(tw.get("n") or 2)
                pq.start_date = today - timedelta(days=7 * n)
                pq.end_date = today
                pq.wants_list_only = (pq.merchant is None and pq.amount is None and pq.txn_id is None)
            elif ttype == "month_year":
                mon = int(tw.get("month") or 1)
                yr = int(tw.get("year") or today.year)
                start = date(yr, mon, 1)
                end = (date(yr + 1, 1, 1) - timedelta(days=1)) if mon == 12 else (date(yr, mon + 1, 1) - timedelta(days=1))
                pq.start_date = start
                pq.end_date = end
                pq.wants_list_only = (pq.merchant is None and pq.amount is None and pq.txn_id is None)

        return pq
    except Exception:
        return None


def _local_parse(query: str, known_merchants: List[str]) -> ParsedQuery:
    q = _normalize_text(query)
    pq = ParsedQuery(raw=q)

    pq.txn_id = _extract_txn_id(q)
    pq.amount = _extract_amount(q)

    # Time window
    my = _parse_month_year(q)
    if my:
        pq.start_date, pq.end_date = my
    else:
        rel = _parse_relative_window(q)
        if rel:
            pq.start_date, pq.end_date = rel

    # Merchant
    pq.merchant = _extract_merchant_guess(q, known_merchants=known_merchants)

    # List-only intent (avoid treating month/last-n as merchant)
    pq.wants_list_only = _looks_like_list_request_only(q) and (pq.txn_id is None and pq.amount is None)

    # If it was list-only, do NOT force a merchant guess like "transactions"
    if pq.wants_list_only:
        pq.merchant = None
        pq.amount = None
        pq.txn_id = None

    return pq


def _apply_filters(df: pd.DataFrame, pq: ParsedQuery, account_number: Optional[str]) -> pd.DataFrame:
    out = df.copy()

    if account_number and "account_number" in out.columns:
        out["account_number"] = out["account_number"].astype(str)
        out = out[out["account_number"] == str(account_number)]

    if pq.start_date and pq.end_date:
        out = out[(out["date"] >= pq.start_date) & (out["date"] <= pq.end_date)]

    if pq.txn_id:
        out = out[out["txn_id"].astype(str).str.contains(str(pq.txn_id), regex=False)]

    if pq.merchant:
        # substring match, case-insensitive
        patt = re.escape(str(pq.merchant).strip())
        out = out[out["merchant"].astype(str).str.contains(patt, case=False, na=False)]

    if pq.amount is not None:
        tol = pq.amount_tolerance
        out = out[(out["amount"] >= (pq.amount - tol)) & (out["amount"] <= (pq.amount + tol))]

    # Prefer newest first
    out = out.sort_values(["date", "txn_id"], ascending=[False, False])
    return out


def run_dispute_spotting(query: str, account_number: Optional[str] = None) -> Dict[str, Any]:
    """
    Returns dict for Streamlit to render.

    Output keys:
      - ok: bool
      - message: str
      - likely_matches: List[dict]  (ONLY when found)
      - already_disputed: List[dict] (ONLY when relevant)
      - need_more_info: bool
      - parsed: dict (debug-friendly; can hide in UI)
    """
    query = _normalize_text(query or "")
    if not query:
        return {
            "ok": False,
            "message": "Please describe the charge (merchant/date/amount or TXN ID).",
            "likely_matches": [],
            "already_disputed": [],
            "need_more_info": True,
            "parsed": {},
        }

    df = _load_transactions_df()
    disputes_store = _load_disputes_store()

    # Known merchants from this account scope (reduces dumb merchant guesses)
    scope_df = df.copy()
    if account_number and "account_number" in scope_df.columns:
        scope_df["account_number"] = scope_df["account_number"].astype(str)
        scope_df = scope_df[scope_df["account_number"] == str(account_number)]
    known_merchants = sorted(scope_df["merchant"].dropna().astype(str).unique().tolist())

    # Parse with LLM if available; fallback local
    pq = _try_llm_parse(query, known_merchants) or _local_parse(query, known_merchants)

    filtered = _apply_filters(df, pq, account_number=account_number)

    # If list-only request: show recent window results (if time window exists)
    if pq.wants_list_only:
        if pq.start_date and pq.end_date:
            if filtered.empty:
                return {
                    "ok": False,
                    "message": f"No transactions found in the selected window ({pq.start_date} to {pq.end_date}).",
                    "likely_matches": [],
                    "already_disputed": [],
                    "need_more_info": True,
                    "parsed": {
                        "merchant": pq.merchant, "amount": pq.amount, "txn_id": pq.txn_id,
                        "start_date": str(pq.start_date), "end_date": str(pq.end_date),
                        "wants_list_only": pq.wants_list_only
                    },
                }
            return {
                "ok": True,
                "message": f"Transactions found for {pq.start_date} to {pq.end_date}. Select what you want to dispute.",
                "likely_matches": filtered.head(50)[["txn_id", "date", "merchant", "amount"]].to_dict("records"),
                "already_disputed": [],
                "need_more_info": False,
                "parsed": {
                    "merchant": pq.merchant, "amount": pq.amount, "txn_id": pq.txn_id,
                    "start_date": str(pq.start_date), "end_date": str(pq.end_date),
                    "wants_list_only": pq.wants_list_only
                },
            }

        # list-only but no time window -> ask for window
        return {
            "ok": False,
            "message": "Do you want last month, last 3 months, or a specific month like Jan 2025?",
            "likely_matches": [],
            "already_disputed": [],
            "need_more_info": True,
            "parsed": {
                "merchant": pq.merchant, "amount": pq.amount, "txn_id": pq.txn_id,
                "start_date": None, "end_date": None,
                "wants_list_only": pq.wants_list_only
            },
        }

    # If nothing matched, ask for more info intelligently
    if filtered.empty:
        # Build a good “what to add next” prompt
        missing_bits = []
        if not pq.merchant:
            missing_bits.append("merchant (e.g., Amazon/Walmart/FuelUp)")
        if pq.amount is None:
            missing_bits.append("amount (e.g., around 700)")
        if not (pq.start_date and pq.end_date):
            missing_bits.append("time window (e.g., last month / last 3 months / Jan 2025)")
        if not pq.txn_id:
            missing_bits.append("TXN ID (e.g., txn 101280)")

        hint = "Please add one more detail: " + " • ".join(missing_bits[:3]) if missing_bits else "Please refine your search."
        msg = "No transactions match the provided criteria. " + hint
        if pq.merchant:
            msg = f"No transactions match merchant '{pq.merchant}' with the provided criteria. " + hint

        return {
            "ok": False,
            "message": msg,
            "likely_matches": [],
            "already_disputed": [],
            "need_more_info": True,
            "parsed": {
                "merchant": pq.merchant,
                "amount": pq.amount,
                "txn_id": pq.txn_id,
                "start_date": str(pq.start_date) if pq.start_date else None,
                "end_date": str(pq.end_date) if pq.end_date else None,
                "wants_list_only": pq.wants_list_only
            },
        }

    # Separate already disputed from eligible
    already = []
    eligible = []
    for row in filtered.head(50).to_dict("records"):
        info = lookup_active_dispute(str(row["txn_id"]), disputes_store)
        if info:
            already.append({**row, **{"dispute_status": info.get("status", "ACTIVE")}})
        else:
            eligible.append(row)

    # If everything is already disputed
    if not eligible and already:
        return {
            "ok": False,
            "message": "All matching transactions already have an active dispute. Try another charge or provide different details.",
            "likely_matches": [],
            "already_disputed": already,
            "need_more_info": True,
            "parsed": {
                "merchant": pq.merchant,
                "amount": pq.amount,
                "txn_id": pq.txn_id,
                "start_date": str(pq.start_date) if pq.start_date else None,
                "end_date": str(pq.end_date) if pq.end_date else None,
                "wants_list_only": pq.wants_list_only
            },
        }

    # Normal success: show eligible matches, and also show already disputed if any
    return {
        "ok": True,
        "message": "Likely matches found. Select the transaction(s) you want to dispute and add to basket.",
        "likely_matches": eligible,
        "already_disputed": already,
        "need_more_info": False,
        "parsed": {
            "merchant": pq.merchant,
            "amount": pq.amount,
            "txn_id": pq.txn_id,
            "start_date": str(pq.start_date) if pq.start_date else None,
            "end_date": str(pq.end_date) if pq.end_date else None,
            "wants_list_only": pq.wants_list_only
        },
    }

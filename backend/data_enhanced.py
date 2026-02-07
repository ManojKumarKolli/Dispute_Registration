"""
Enhanced data.py with reason field support for dispute registration
Drop-in replacement or merge with your existing data.py
"""

import json
import re
from datetime import datetime, date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

CUSTOMERS_AUTH_JSON = DATA_DIR / "customers_auth.json"
DEMO_USERS_JSON = DATA_DIR / "demo_users.json"
DISPUTES_JSON = DATA_DIR / "disputes.json"
TXN_CSV = DATA_DIR / "transactions.csv"


def _read_json(path: Path, default: Any):
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path: Path, obj: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)


def normalize_mobile(mobile: str) -> str:
    """
    Normalize to last 10 digits (demo-friendly).
    Accepts country code, spaces, dashes, etc.
    """
    s = re.sub(r"\D", "", str(mobile or ""))
    if len(s) > 10:
        s = s[-10:]
    return s


def parse_dob(dob: str) -> Optional[str]:
    """
    Accept DOB in multiple formats and return ISO yyyy-mm-dd string.
    Examples:
      1987-06-10
      Jun 10 1987
      06/10/1987
      10-06-1987
    """
    if not dob:
        return None
    try:
        dt = pd.to_datetime(dob, errors="coerce")
        if pd.isna(dt):
            return None
        return dt.date().isoformat()
    except Exception:
        return None


def mask_account_number(acct: str) -> str:
    s = str(acct or "")
    if len(s) <= 4:
        return "****"
    return "*" * (len(s) - 4) + s[-4:]


def load_customers_auth() -> Dict[str, Any]:
    """
    Expected customers_auth.json format (example):
    {
      "customers": [
        {
          "full_name": "Kristina Robinson",
          "dob": "1987-06-10",
          "mobile": "4825557602",
          "customer_id": "5567...",
          "account_number": "4652751679142736",
          "available_credit": 1200.00
        }
      ]
    }
    """
    obj = _read_json(CUSTOMERS_AUTH_JSON, {"customers": []})
    if not isinstance(obj, dict):
        return {"customers": []}
    if "customers" not in obj or not isinstance(obj["customers"], list):
        obj["customers"] = []
    return obj


def verify_customer(full_name: str, dob: str, mobile: str) -> Tuple[bool, Any]:
    """
    Returns (True, customer_dict) if match else (False, message).
    Safe demo: we keep message generic.
    """
    full_name_in = (full_name or "").strip().lower()
    dob_iso = parse_dob(dob)
    mob = normalize_mobile(mobile)

    if not full_name_in or not dob_iso or not mob:
        return False, "Please provide Full Name, DOB, and Mobile."

    store = load_customers_auth()
    customers = store.get("customers", [])

    for c in customers:
        try:
            c_name = str(c.get("full_name", "")).strip().lower()
            c_dob = str(c.get("dob", "")).strip()
            c_mobile = normalize_mobile(c.get("mobile", ""))

            if c_name == full_name_in and c_dob == dob_iso and c_mobile == mob:
                return True, c
        except Exception:
            continue

    return False, "Verification failed. Please check your details."


def verify_demo_login(username: str, password: str) -> Tuple[bool, Any]:
    """
    demo_users.json format:
    {
      "users": [{"username":"admin","password":"admin123","role":"demo_admin"}, ...],
      "demo_login_bypass": false
    }
    """
    obj = _read_json(DEMO_USERS_JSON, {"users": [], "demo_login_bypass": False})
    if not isinstance(obj, dict):
        return False, "demo_users.json is invalid."

    if bool(obj.get("demo_login_bypass")):
        return True, {"username": "bypass", "role": "demo_bypass"}

    users = obj.get("users", [])
    if not isinstance(users, list):
        return False, "demo_users.json users[] is invalid."

    u_in = str(username or "").strip()
    p_in = str(password or "").strip()

    for u in users:
        if not isinstance(u, dict):
            continue
        if str(u.get("username", "")).strip() == u_in and str(u.get("password", "")).strip() == p_in:
            return True, u

    return False, "Invalid username or password."


def load_transactions_df() -> pd.DataFrame:
    if not TXN_CSV.exists():
        raise FileNotFoundError(f"Missing transactions file: {TXN_CSV}")

    df = pd.read_csv(TXN_CSV)
    required = {"txn_id", "date", "merchant", "amount"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"transactions.csv missing required columns: {sorted(missing)}")

    df["txn_id"] = df["txn_id"].astype(str)
    df["merchant"] = df["merchant"].astype(str)
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.date
    df = df.dropna(subset=["date", "amount"])
    return df


def load_disputes_store() -> Dict[str, Any]:
    obj = _read_json(DISPUTES_JSON, {"active_disputes": {}, "cases": []})
    if not isinstance(obj, dict):
        obj = {"active_disputes": {}, "cases": []}
    obj.setdefault("active_disputes", {})
    obj.setdefault("cases", [])
    if not isinstance(obj["active_disputes"], dict):
        obj["active_disputes"] = {}
    if not isinstance(obj["cases"], list):
        obj["cases"] = []
    return obj


def _now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def register_dispute_cases(
    customer: Dict[str, Any],
    txns: List[Dict[str, Any]],
    reason: Optional[str] = None  # ✅ NEW: Accept reason parameter
) -> Dict[str, Any]:
    """
    Creates dispute cases for transactions that do NOT already have an active dispute.
    Writes to disputes.json:
      - active_disputes[txn_id] = {status, case_id, created_at}
      - cases append detailed record (including reason)
    
    Returns:
      {case_ids, provisional_credit, open_to_buy, message}
    """
    disputes = load_disputes_store()
    active = disputes.get("active_disputes", {})
    cases = disputes.get("cases", [])

    new_case_ids: List[str] = []
    provisional_credit = 0.0

    cust_id = str(customer.get("customer_id", ""))
    acct = str(customer.get("account_number", ""))
    available_credit = float(customer.get("available_credit", 0.0) or 0.0)

    # ✅ Validate reason
    reason_text = (reason or "").strip()
    if not reason_text:
        reason_text = "No reason provided"

    for t in (txns or []):
        txn_id = str(t.get("txn_id", "")).strip()
        if not txn_id:
            continue

        # already disputed?
        if txn_id in active:
            continue

        amount = float(t.get("amount", 0.0) or 0.0)
        provisional_credit += amount

        case_id = f"CASE-{txn_id}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
        new_case_ids.append(case_id)

        active[txn_id] = {
            "status": "ACTIVE",
            "case_id": case_id,
            "created_at": _now_iso(),
        }

        # ✅ Store reason in case record
        cases.append({
            "case_id": case_id,
            "customer_id": cust_id,
            "account_number": acct,
            "txn_id": txn_id,
            "merchant": t.get("merchant"),
            "amount": amount,
            "date": str(t.get("date")),
            "status": "ACTIVE",
            "reason": reason_text,  # ✅ NEW: Store the reason
            "created_at": _now_iso(),
        })

    disputes["active_disputes"] = active
    disputes["cases"] = cases
    _write_json(DISPUTES_JSON, disputes)

    if not new_case_ids:
        return {
            "case_ids": [],
            "provisional_credit": 0.0,
            "open_to_buy": available_credit,
            "message": "No new disputes were created (all selected transactions already have active disputes)."
        }

    open_to_buy = available_credit + provisional_credit
    return {
        "case_ids": new_case_ids,
        "provisional_credit": float(provisional_credit),
        "open_to_buy": float(open_to_buy),
        "message": "Dispute(s) registered successfully."
    }
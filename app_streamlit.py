# app_streamlit.py
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

from backend.data import (
    verify_demo_login,
    verify_customer,
    mask_account_number,
    register_dispute_cases,
    load_transactions_df,
)
from backend.dispute_spot_stage import run_dispute_spotting


st.set_page_config(page_title="Dispute Creation Agent", layout="wide")

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def _init_session():
    st.session_state.setdefault("logged_in", False)
    st.session_state.setdefault("login_user", None)

    st.session_state.setdefault("verified_customer", None)   # dict
    st.session_state.setdefault("basket", [])                # list of txn dicts
    st.session_state.setdefault("last_spotting_out", None)   # dict from run_dispute_spotting
    st.session_state.setdefault("last_likely_matches", [])   # list of txn dicts (eligible only)
    st.session_state.setdefault("last_already_disputed", []) # list of txn dicts (already disputed)
    st.session_state.setdefault("last_query", "")


def login_page():
    st.title("Dispute Creation Agent")
    st.subheader("Login")

    col1, col2 = st.columns(2)
    with col1:
        username = st.text_input("Username", value="", key="login_username")
    with col2:
        password = st.text_input("Password", value="", type="password", key="login_password")

    if st.button("Login"):
        ok, user_obj_or_msg = verify_demo_login(username=username, password=password)
        if ok:
            st.session_state["logged_in"] = True
            st.session_state["login_user"] = user_obj_or_msg
            st.success("Login successful.")
            st.rerun()
        else:
            st.error(str(user_obj_or_msg))


def _render_customer_card(cust: Dict[str, Any]):
    masked_acct = mask_account_number(str(cust.get("account_number", "")))
    st.success(f"✅ Verified. Welcome {cust.get('full_name')} (Account: {masked_acct}).")


def intake_tab():
    st.caption("Assistant: Intake Agent")
    st.header("Verify Customer")

    c1, c2, c3 = st.columns(3)
    with c1:
        full_name = st.text_input("Full Name", value="", key="cust_full_name")
    with c2:
        dob = st.text_input("DOB", value="", help="Accepts multiple formats (e.g., 1987-06-10, Jun 10 1987, 06/10/1987)", key="cust_dob")
    with c3:
        mobile = st.text_input("Mobile", value="", help="Country code is OK; we normalize automatically.", key="cust_mobile")

    if st.button("Verify Customer"):
        ok, result = verify_customer(full_name=full_name, dob=dob, mobile=mobile)
        if ok:
            st.session_state["verified_customer"] = result
            _render_customer_card(result)
        else:
            st.error(str(result))

    cust = st.session_state.get("verified_customer")
    if not cust:
        st.divider()
        st.info("Verify the customer to enable transaction matching.")
        return

    st.divider()
    st.header("Transaction Matching")

    query = st.text_input(
        "Describe the charge to dispute (merchant/date/amount or TXN ID)",
        value=st.session_state.get("last_query", ""),
        key="free_text_query",
    )

    if st.button("Find Matching Transactions"):
        st.session_state["last_query"] = query
        out = run_dispute_spotting(query=query, account_number=cust.get("account_number"))

        st.session_state["last_spotting_out"] = out
        st.session_state["last_likely_matches"] = out.get("likely_matches") or []
        st.session_state["last_already_disputed"] = out.get("already_disputed") or []

        # Always show exactly one message
        if out.get("ok"):
            st.success(out.get("message", "Likely matches found."))
        else:
            st.warning(out.get("message", "No transactions match your request."))

    likely = st.session_state.get("last_likely_matches") or []
    already = st.session_state.get("last_already_disputed") or []

    # Only show tables if there are rows (NO empty output ever)
    if likely:
        st.subheader("Likely Matches")
        df_likely = pd.DataFrame(likely)[["txn_id", "date", "merchant", "amount"]]
        st.dataframe(df_likely, use_container_width=True, hide_index=True)

        txn_options = df_likely["txn_id"].astype(str).tolist()
        selected_ids = st.multiselect("Select transaction(s) to add to basket", options=txn_options, key="txn_multiselect")

        if st.button("Add to Basket"):
            basket: List[Dict[str, Any]] = st.session_state.get("basket", [])
            existing = set(str(x.get("txn_id")) for x in basket)

            for tid in selected_ids:
                if str(tid) in existing:
                    continue
                row = df_likely[df_likely["txn_id"].astype(str) == str(tid)].iloc[0].to_dict()
                basket.append(row)

            st.session_state["basket"] = basket
            if selected_ids:
                st.success("Added selected transaction(s) to basket.")
            else:
                st.info("No transactions selected. Please select at least one TXN.")

    if already:
        with st.expander("Already Disputed (info)"):
            df_alr = pd.DataFrame(already)[["txn_id", "date", "merchant", "amount", "dispute_status"]]
            st.dataframe(df_alr, use_container_width=True, hide_index=True)

    # Optional helper: show basket summary in intake
    basket = st.session_state.get("basket") or []
    if basket:
        st.divider()
        st.subheader("Basket (Selected Disputes)")
        st.dataframe(pd.DataFrame(basket)[["txn_id", "date", "merchant", "amount"]], use_container_width=True, hide_index=True)
        if st.button("Clear Basket"):
            st.session_state["basket"] = []
            st.success("Basket cleared.")


def register_tab():
    st.caption("Assistant: Intake Agent")
    st.header("Register Disputes")

    cust = st.session_state.get("verified_customer")
    if not cust:
        st.info("Verify customer first in the Intake tab.")
        return

    basket: List[Dict[str, Any]] = st.session_state.get("basket") or []
    last_matches: List[Dict[str, Any]] = st.session_state.get("last_likely_matches") or []

    if not basket and not last_matches:
        st.info("No transactions selected yet. Use Intake tab to find matches and add to basket.")
        return

    st.subheader("Selected Disputes (Basket)")
    if basket:
        st.dataframe(pd.DataFrame(basket)[["txn_id", "date", "merchant", "amount"]], use_container_width=True, hide_index=True)
    else:
        st.warning("Basket is empty. You can still register 'All shown' if you have matches from last search.")

    # ✅ Order required: Selected first, All shown second
    mode = st.radio(
        "Dispute Mode",
        options=["Dispute only selected TXN IDs", "Dispute ALL shown"],
        index=0,
        horizontal=True,
        key="dispute_mode",
    )

    if st.button("Register"):
        if mode == "Dispute only selected TXN IDs":
            if not basket:
                st.warning("Basket is empty. Please add at least one transaction from Intake tab.")
                return
            txns_to_register = basket
        else:
            if not last_matches:
                st.warning("No 'shown' matches available. Please run transaction matching first.")
                return
            txns_to_register = last_matches

        # register disputes (handles already-disputed internally)
        result = register_dispute_cases(
            customer=cust,
            txns=txns_to_register,
        )

        if not result.get("case_ids"):
            # Either all were already disputed or nothing eligible
            st.warning(result.get("message", "No new disputes were created."))
        else:
            st.success(result.get("message", "Dispute(s) registered successfully."))
            st.write("**Case IDs:** " + ", ".join(result["case_ids"]))

            # ✅ wording: Open To Buy / Available Credit (no "Credit Limit")
            st.info(f"**Provisional Credit Issued:** ${result.get('provisional_credit', 0):,.2f}")
            st.info(f"**Open To Buy:** ${result.get('open_to_buy', 0):,.2f}")

            st.info("Do you have any other transactions you want to dispute? Go back to **Intake** and search again.")

            # Clear basket after success
            st.session_state["basket"] = []


def main():
    _init_session()

    if not st.session_state.get("logged_in"):
        login_page()
        return

    st.title("Dispute Creation Agent")
    st.caption("Assistant: Intake Agent")

    tab_intake, tab_register = st.tabs(["Intake", "Register Disputes"])
    with tab_intake:
        intake_tab()
    with tab_register:
        register_tab()


if __name__ == "__main__":
    main()

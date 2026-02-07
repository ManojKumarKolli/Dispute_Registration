# Dispute Creation Agent (Demo)

## Run
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app_streamlit.py
```

## Demo login
- admin / admin123
- agent / agent123

## Demo customers
1) Kristina Robinson | 1987-06-10 | 4825557602 (has an ACTIVE dispute on an Amazon txn)
2) Neha Patel | 1992-09-22 | 6465551212
3) Amit Sharma | 1989-01-14 | 9876543210
4) John Miller | 1984-03-05 | 2015557777
5) Sara Khan | 1990-12-30 | 9175553333 (no Uber -> tests no-match flow)

## What the UI does (per your UX)
**Intake tab**
- Verify customer
- One free-text box + Find Matching Transactions
- Show Likely Matches table only if found
- If not found: show a single message asking for more info (no other tables)

**Register tab**
- Selected disputes table only
- Dispute mode options (Selected first, All shown second)
- Register -> provisional credit + Open To Buy

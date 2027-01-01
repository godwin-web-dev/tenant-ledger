# Tenant Ledger
Run: `python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`
Start: `uvicorn app.main:app --reload` (interactive API docs at `http://127.0.0.1:8000/docs`).
Test: `pytest -q`
Send `X-Firm-ID` with every tenant-scoped request; amounts are integer minor units (e.g. paise/cents).

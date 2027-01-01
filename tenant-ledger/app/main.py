from datetime import datetime, timezone
from fastapi import FastAPI, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from .database import Base, engine, get_db
from .models import Transaction, AuditEvent
from .schemas import TransactionCreate, TransactionOut, BulkImport, CorrectionCreate

Base.metadata.create_all(bind=engine)
app = FastAPI(title="Tenant Ledger API", version="1.0.0",
              description="Multi-tenant transaction ledger. Demo tenant identity is supplied via X-Firm-ID.")

def tenant_id(x_firm_id: str = Header(..., alias="X-Firm-ID")):
    if not x_firm_id.strip():
        raise HTTPException(400, "X-Firm-ID cannot be empty")
    return x_firm_id.strip()

def write_audit(db: Session, firm_id: str, tx_id: int, action: str, details: str):
    db.add(AuditEvent(firm_id=firm_id, transaction_id=tx_id, action=action, details=details))

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/transactions", response_model=TransactionOut, status_code=201)
def create_transaction(payload: TransactionCreate, firm_id: str = Depends(tenant_id), db: Session = Depends(get_db)):
    existing = db.scalar(select(Transaction).where(
        Transaction.firm_id == firm_id, Transaction.external_id == payload.external_id))
    if existing:
        raise HTTPException(409, "duplicate external_id for this firm")
    tx = Transaction(firm_id=firm_id, **payload.model_dump())
    db.add(tx)
    try:
        db.flush()
        write_audit(db, firm_id, tx.id, "created", f"Created {tx.transaction_type} {tx.amount_minor} {tx.currency}")
        db.commit()
        db.refresh(tx)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "duplicate external_id for this firm")
    return tx

@app.get("/transactions", response_model=list[TransactionOut])
def list_transactions(client_ref: str | None = None, limit: int = Query(100, ge=1, le=500),
                      firm_id: str = Depends(tenant_id), db: Session = Depends(get_db)):
    stmt = select(Transaction).where(Transaction.firm_id == firm_id)
    if client_ref:
        stmt = stmt.where(Transaction.client_ref == client_ref)
    return list(db.scalars(stmt.order_by(Transaction.occurred_at.desc()).limit(limit)))

@app.get("/clients/{client_ref}/balance")
def client_balance(client_ref: str, firm_id: str = Depends(tenant_id), db: Session = Depends(get_db)):
    rows = db.scalars(select(Transaction).where(
        Transaction.firm_id == firm_id, Transaction.client_ref == client_ref)).all()
    totals = {}
    for tx in rows:
        sign = 1 if tx.transaction_type in ("deposit", "transfer") else -1
        totals[tx.currency] = totals.get(tx.currency, 0) + sign * tx.amount_minor
    return {"client_ref": client_ref, "balances_minor": totals}

@app.get("/reports/monthly")
def monthly_report(year: int = Query(..., ge=2000, le=2100), month: int = Query(..., ge=1, le=12),
                   firm_id: str = Depends(tenant_id), db: Session = Depends(get_db)):
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    end = datetime(year + (month == 12), (month % 12) + 1, 1, tzinfo=timezone.utc)
    rows = db.scalars(select(Transaction).where(
        Transaction.firm_id == firm_id, Transaction.occurred_at >= start, Transaction.occurred_at < end)).all()
    report = {}
    for tx in rows:
        item = report.setdefault(tx.currency, {"inflows_minor": 0, "outflows_minor": 0, "fees_minor": 0, "net_change_minor": 0})
        if tx.transaction_type == "deposit" or tx.transaction_type == "transfer":
            item["inflows_minor"] += tx.amount_minor
            item["net_change_minor"] += tx.amount_minor
        elif tx.transaction_type == "fee":
            item["fees_minor"] += tx.amount_minor
            item["outflows_minor"] += tx.amount_minor
            item["net_change_minor"] -= tx.amount_minor
        else:
            item["outflows_minor"] += tx.amount_minor
            item["net_change_minor"] -= tx.amount_minor
    return {"year": year, "month": month, "currencies": report}

@app.post("/transactions/{transaction_id}/reverse", response_model=TransactionOut, status_code=201)
def reverse_transaction(transaction_id: int, payload: CorrectionCreate,
                        firm_id: str = Depends(tenant_id), db: Session = Depends(get_db)):
    original = db.scalar(select(Transaction).where(
        Transaction.id == transaction_id, Transaction.firm_id == firm_id))
    if not original:
        raise HTTPException(404, "transaction not found")
    if original.reversal_of_id is not None:
        raise HTTPException(400, "a reversal cannot itself be reversed")
    already_reversed = db.scalar(select(Transaction.id).where(
        Transaction.firm_id == firm_id, Transaction.reversal_of_id == original.id))
    if already_reversed:
        raise HTTPException(409, "transaction already reversed")
    reverse_type = "withdrawal" if original.transaction_type in ("deposit", "transfer") else "deposit"
    reversal = Transaction(firm_id=firm_id, client_ref=original.client_ref,
        external_id=payload.external_id, transaction_type=reverse_type,
        amount_minor=original.amount_minor, currency=original.currency,
        occurred_at=datetime.now(timezone.utc), reversal_of_id=original.id)
    db.add(reversal)
    try:
        db.flush()
        write_audit(db, firm_id, reversal.id, "reversed", f"Reversed transaction {original.id}: {payload.reason}")
        db.commit()
        db.refresh(reversal)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "duplicate external_id for this firm")
    return reversal

@app.get("/audit")
def audit_log(transaction_id: int | None = None, firm_id: str = Depends(tenant_id), db: Session = Depends(get_db)):
    stmt = select(AuditEvent).where(AuditEvent.firm_id == firm_id)
    if transaction_id is not None:
        stmt = stmt.where(AuditEvent.transaction_id == transaction_id)
    events = db.scalars(stmt.order_by(AuditEvent.created_at.desc()).limit(500)).all()
    return [{"id": e.id, "transaction_id": e.transaction_id, "action": e.action,
             "details": e.details, "created_at": e.created_at} for e in events]

@app.post("/transactions/import")
def bulk_import(payload: BulkImport, firm_id: str = Depends(tenant_id), db: Session = Depends(get_db)):
    accepted, rejected = [], []
    for index, raw_row in enumerate(payload.rows):
        try:
            row = TransactionCreate.model_validate(raw_row)
        except Exception as exc:
            rejected.append({"row": index, "reason": str(exc)})
            continue
        duplicate = db.scalar(select(Transaction.id).where(
            Transaction.firm_id == firm_id, Transaction.external_id == row.external_id))
        if duplicate:
            rejected.append({"row": index, "external_id": row.external_id, "reason": "duplicate"})
            continue
        tx = Transaction(firm_id=firm_id, **row.model_dump())
        db.add(tx)
        try:
            db.flush()
            write_audit(db, firm_id, tx.id, "created", f"Bulk imported {tx.transaction_type}")
            accepted.append(tx.id)
        except IntegrityError:
            db.rollback()
            rejected.append({"row": index, "external_id": row.external_id, "reason": "duplicate"})
    db.commit()
    return {"accepted_ids": accepted, "rejected": rejected}

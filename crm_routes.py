"""
Sanatan Drishti - the admin CRM and B2B API management (pre-Stage-5).

Every route needs the admin token (deps.require_admin, the same check as the rest of
/admin). Everything is stored in the Supabase database (docs/supabase_stage4_access.sql),
so it survives restarts and redeploys.

    GET   /admin/crm/overview                       B2C and B2B numbers
    GET   /admin/crm/leads?status=&q=               enquiries + meeting bookings, searchable
    POST  /admin/crm/leads/{kind}/{id}/status       new | contacted | interested | converted | closed
    GET   /admin/crm/leads/{kind}/{id}/notes
    POST  /admin/crm/leads/{kind}/{id}/notes        a note or a follow-up (with a due date)
    POST  /admin/crm/notes/{note_id}/done
    POST  /admin/crm/leads/{kind}/{id}/convert      turn a lead into a B2B client
    GET   /admin/crm/clients?q=
    POST  /admin/crm/clients                        create
    GET   /admin/crm/clients/{id}                   details, keys, recent requests, billing, notes
    POST  /admin/crm/clients/{id}                   update
    POST  /admin/crm/clients/{id}/keys              issue an API key (shown ONCE)
    POST  /admin/crm/clients/{id}/keys/{key_id}/rotate   new key, old one revoked (new one shown once)
    POST  /admin/crm/clients/{id}/keys/{key_id}/revoke
    POST  /admin/crm/clients/{id}/billing           record an invoice / payment
    GET   /admin/crm/orders?status=                 B2C subscription orders
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import deps
import durable
import store

logger = logging.getLogger("sanatan_drishti.crm")

router = APIRouter(dependencies=[Depends(deps.require_admin)])

LEAD_STATUSES = ("new", "contacted", "interested", "converted", "closed")
LEAD_KINDS = ("enquiry", "booking", "client")


def _rpc(function: str, args: Dict[str, Any]) -> Any:
    if not durable.configured():
        raise HTTPException(status_code=503, detail="The database is not connected (SUPABASE_URL / "
                                                    "SUPABASE_SERVICE_KEY). Nothing was saved.")
    try:
        return durable.rpc(function, args)
    except durable.DurableError as error:
        logger.error("%s failed: %s", function, error)
        raise HTTPException(status_code=503, detail="The database did not answer. Nothing was changed; "
                                                    "please try again.") from None


def _kind(kind: str) -> str:
    if kind not in LEAD_KINDS:
        raise HTTPException(status_code=404, detail="Unknown lead type.")
    return kind


def _matches(row: Dict[str, Any], q: str) -> bool:
    q = q.lower()
    return any(q in str(row.get(k) or "").lower() for k in
               ("name", "email", "company", "phone", "website", "category", "topic", "message",
                "business_name", "contact_name"))


@router.get("/admin/crm/overview", tags=["admin"])
def crm_overview():
    return _rpc("sd_admin_overview", {})


@router.get("/admin/crm/leads", tags=["admin"])
def crm_leads(status: Optional[str] = None, q: Optional[str] = None, limit: int = 300):
    if status and status not in LEAD_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    rows = _rpc("sd_crm_leads", {"p_status": status, "p_limit": max(1, min(limit, 1000))}) or []
    if q and q.strip():
        rows = [r for r in rows if _matches(r, q.strip()[:80])]
    return {"leads": rows, "count": len(rows), "statuses": LEAD_STATUSES}


class LeadStatus(BaseModel):
    status: str = Field(max_length=20)
    follow_up_at: Optional[datetime] = None


@router.post("/admin/crm/leads/{kind}/{lead_id}/status", tags=["admin"])
def crm_set_status(kind: str, lead_id: int, body: LeadStatus):
    if body.status not in LEAD_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    out = _rpc("sd_crm_set_status", {"p_kind": _kind(kind), "p_id": lead_id, "p_status": body.status,
                                     "p_follow_up_at": body.follow_up_at.isoformat() if body.follow_up_at else None})
    if (out or {}).get("status") != "ok":
        raise HTTPException(status_code=404, detail="No such lead.")
    return {"ok": True, "status": body.status}


class Note(BaseModel):
    kind: str = Field(default="note", max_length=20)
    body: str = Field(min_length=1, max_length=4000)
    due_at: Optional[datetime] = None


@router.get("/admin/crm/leads/{kind}/{lead_id}/notes", tags=["admin"])
def crm_notes(kind: str, lead_id: int):
    return {"notes": _rpc("sd_crm_notes_for", {"p_kind": _kind(kind), "p_id": lead_id}) or []}


@router.post("/admin/crm/leads/{kind}/{lead_id}/notes", tags=["admin"])
def crm_add_note(kind: str, lead_id: int, body: Note):
    if body.kind not in ("note", "follow_up", "call", "email"):
        raise HTTPException(status_code=400, detail="Unknown note type.")
    return _rpc("sd_crm_add_note", {"p_kind": _kind(kind), "p_id": lead_id, "p_note_kind": body.kind,
                                    "p_body": body.body, "p_due_at": body.due_at.isoformat() if body.due_at else None})


@router.post("/admin/crm/notes/{note_id}/done", tags=["admin"])
def crm_note_done(note_id: int):
    return _rpc("sd_crm_note_done", {"p_note_id": note_id})


class Convert(BaseModel):
    client_id: Optional[int] = None


@router.post("/admin/crm/leads/{kind}/{lead_id}/convert", tags=["admin"])
def crm_convert(kind: str, lead_id: int, body: Convert):
    if kind not in ("enquiry", "booking"):
        raise HTTPException(status_code=404, detail="Unknown lead type.")
    out = _rpc("sd_crm_convert", {"p_kind": kind, "p_id": lead_id, "p_client_id": body.client_id})
    if (out or {}).get("status") != "ok":
        raise HTTPException(status_code=404, detail="No such lead.")
    return out


class Client(BaseModel):
    business_name: Optional[str] = Field(default=None, max_length=120)
    contact_name: Optional[str] = Field(default=None, max_length=120)
    email: Optional[str] = Field(default=None, max_length=254)
    phone: Optional[str] = Field(default=None, max_length=40)
    company: Optional[str] = Field(default=None, max_length=120)
    category: Optional[str] = Field(default=None, max_length=80)
    website: Optional[str] = Field(default=None, max_length=200)
    api_plan: Optional[str] = Field(default=None, max_length=40)
    api_monthly_limit: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    api_rate_per_minute: Optional[int] = Field(default=None, ge=1, le=6000)
    integration_status: Optional[str] = Field(default=None, max_length=20)
    billing_status: Optional[str] = Field(default=None, max_length=20)


def _client_fields(body: Client) -> Dict[str, Any]:
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if fields.get("integration_status") not in (None, "not_started", "in_progress", "live", "paused"):
        raise HTTPException(status_code=400, detail="Unknown integration status.")
    if fields.get("billing_status") not in (None, "none", "trial", "active", "overdue", "cancelled"):
        raise HTTPException(status_code=400, detail="Unknown billing status.")
    return fields


@router.get("/admin/crm/clients", tags=["admin"])
def crm_clients(q: Optional[str] = None):
    rows = _rpc("sd_b2b_clients_list", {"p_limit": 1000}) or []
    if q and q.strip():
        rows = [r for r in rows if _matches(r, q.strip()[:80])]
    return {"clients": rows, "count": len(rows)}


@router.post("/admin/crm/clients", tags=["admin"])
def crm_client_create(body: Client):
    if not (body.business_name or "").strip():
        raise HTTPException(status_code=400, detail="A business name is required.")
    return _rpc("sd_b2b_client_save", {"p_id": None, "p_fields": _client_fields(body)})


@router.get("/admin/crm/clients/{client_id}", tags=["admin"])
def crm_client(client_id: int):
    out = _rpc("sd_b2b_client_get", {"p_id": client_id}) or {}
    if not out.get("client"):
        raise HTTPException(status_code=404, detail="No such client.")
    return out


@router.post("/admin/crm/clients/{client_id}", tags=["admin"])
def crm_client_update(client_id: int, body: Client):
    out = _rpc("sd_b2b_client_save", {"p_id": client_id, "p_fields": _client_fields(body)})
    if (out or {}).get("status") != "ok":
        raise HTTPException(status_code=404, detail="No such client.")
    return out


class NewClientKey(BaseModel):
    label: Optional[str] = Field(default=None, max_length=80)
    plan: str = Field(default="business", max_length=40)
    monthly_limit: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    rate_per_minute: Optional[int] = Field(default=None, ge=1, le=6000)


def _issue_key(client: Dict[str, Any], label: str, plan: str, monthly_limit: int, rate: int) -> Dict[str, Any]:
    try:
        key = store.create_api_key(label, plan, monthly_limit)
    except Exception as error:
        logger.error("API key could not be created: %s", type(error).__name__)
        raise HTTPException(status_code=503, detail="The key could not be saved. No key was issued.") from None
    _rpc("sd_b2b_key_link", {"p_key_id": int(key["id"]), "p_client_id": int(client["id"]),
                             "p_rate_per_minute": rate})
    return key


@router.post("/admin/crm/clients/{client_id}/keys", tags=["admin"])
def crm_issue_key(client_id: int, body: NewClientKey):
    client = (crm_client(client_id) or {}).get("client")
    key = _issue_key(client, body.label or client.get("business_name") or f"client {client_id}", body.plan,
                     body.monthly_limit if body.monthly_limit is not None else int(client.get("api_monthly_limit") or 0),
                     body.rate_per_minute or int(client.get("api_rate_per_minute") or 60))
    return {**key, "client_id": client_id}


@router.post("/admin/crm/clients/{client_id}/keys/{key_id}/rotate", tags=["admin"])
def crm_rotate_key(client_id: int, key_id: int):
    detail = crm_client(client_id)
    old = next((k for k in detail.get("keys") or [] if int(k.get("id")) == key_id), None)
    if old is None:
        raise HTTPException(status_code=404, detail="That key does not belong to this client.")
    key = _issue_key(detail["client"], old.get("label") or "rotated key", old.get("plan") or "business",
                     int(old.get("monthly_limit") or 0),
                     int(old.get("rate_per_minute") or detail["client"].get("api_rate_per_minute") or 60))
    store.revoke_api_key(key_id)
    return {**key, "client_id": client_id, "replaced_key_id": key_id}


@router.post("/admin/crm/clients/{client_id}/keys/{key_id}/revoke", tags=["admin"])
def crm_revoke_key(client_id: int, key_id: int):
    detail = crm_client(client_id)
    if not any(int(k.get("id")) == key_id for k in detail.get("keys") or []):
        raise HTTPException(status_code=404, detail="That key does not belong to this client.")
    if not store.revoke_api_key(key_id):
        raise HTTPException(status_code=404, detail="No such key.")
    return {"revoked": key_id}


class Billing(BaseModel):
    amount_inr: float = Field(ge=0, le=100_000_000)
    reference: Optional[str] = Field(default=None, max_length=120)
    status: str = Field(default="pending", max_length=20)
    period: Optional[str] = Field(default=None, max_length=40)
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/admin/crm/clients/{client_id}/billing", tags=["admin"])
def crm_billing(client_id: int, body: Billing):
    if body.status not in ("pending", "paid", "failed", "refunded"):
        raise HTTPException(status_code=400, detail="Unknown billing status.")
    crm_client(client_id)
    return _rpc("sd_b2b_billing_add", {"p_client_id": client_id, "p_amount_inr": body.amount_inr,
                                       "p_reference": body.reference, "p_status": body.status,
                                       "p_period": body.period, "p_note": body.note})


@router.get("/admin/crm/orders", tags=["admin"])
def crm_orders(status: Optional[str] = None, limit: int = 200):
    if status and status not in ("created", "paid", "failed"):
        raise HTTPException(status_code=400, detail="Unknown status.")
    return {"orders": _rpc("sd_admin_orders", {"p_status": status, "p_limit": max(1, min(limit, 500))}) or []}


# ---------------------------------------------------------------------------------------------
# Stage 5: accounts, suspension, the business view and failed generations
# (docs/supabase_stage5_admin.sql)
# ---------------------------------------------------------------------------------------------

class AccountStatus(BaseModel):
    status: str = Field(..., pattern="^(active|suspended)$")


@router.get("/admin/crm/users", tags=["admin"])
def crm_users(q: Optional[str] = None, limit: int = 100):
    """Accounts with their e-mail, status, last seen, premium end and reports generated."""
    q = (q or "").strip()[:120] or None
    return {"users": _rpc("sd_admin_users", {"p_q": q, "p_limit": max(1, min(limit, 500))}) or []}


@router.post("/admin/crm/users/{user_id}/status", tags=["admin"])
def crm_user_status(user_id: int, body: AccountStatus):
    """Suspend (signs the account out everywhere at once) or reactivate an account."""
    out = _rpc("sd_admin_user_set_status", {"p_user_id": user_id, "p_status": body.status}) or {}
    if out.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="No such account.")
    if out.get("status") != "ok":
        raise HTTPException(status_code=400, detail="The status could not be changed.")
    try:
        import accounts
        accounts.reset_memory()          # cached sessions stop working now, not in a few seconds
    except Exception:
        logger.exception("session cache could not be cleared")
    logger.info("account %s status %s -> %s", user_id, out.get("from"), out.get("to"))
    return out


def _model_prices() -> Dict[str, float]:
    import config
    return {"input_usd_per_million": config.MODEL_INPUT_USD_PER_M,
            "output_usd_per_million": config.MODEL_OUTPUT_USD_PER_M}


@router.get("/admin/crm/business", tags=["admin"])
def crm_business(days: int = 30):
    """Revenue, subscriptions, reports generated and failed, model calls, tokens and their cost."""
    data = _rpc("sd_admin_business", {"p_days": max(1, min(days, 3650))}) or {}
    model = data.get("model") or {}
    prices = _model_prices()
    tokens_in = int(model.get("input_tokens") or 0) + int(model.get("api_key_input_tokens") or 0)
    tokens_out = int(model.get("output_tokens") or 0) + int(model.get("api_key_output_tokens") or 0)
    model["estimated_cost_usd"] = round(tokens_in / 1e6 * prices["input_usd_per_million"]
                                        + tokens_out / 1e6 * prices["output_usd_per_million"], 4)
    model["prices"] = prices
    data["model"] = model
    return data


@router.get("/admin/crm/failures", tags=["admin"])
def crm_failures(limit: int = 30):
    """The latest report generations that failed (the customer's allowance was given back)."""
    return {"failures": _rpc("sd_admin_failures", {"p_limit": max(1, min(limit, 200))}) or []}

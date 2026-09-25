"""
Sanatan Drishti - request-scoped dependencies.

Identity, plan and quota for every request, in one place.

Today there are three kinds of caller:

  anonymous   a visitor on the demo site        -> Demo plan
  api key     a business with a key we issued   -> that key's plan
  admin       whoever holds ADMIN_TOKEN         -> the admin panel

Customer accounts are a seam rather than a feature: get_principal() is
where a session cookie or bearer token would be verified, and
enforce_quota() is where an account lookup would replace the plan
attached to the key.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass, field
from typing import Dict, Optional

from fastapi import Depends, Header, HTTPException, Request, status

import config
import plans
import store


# ======================================================================
# IDENTITY
# ======================================================================

@dataclass
class Principal:
    id: str
    kind: str = "anonymous"           # anonymous | api_key | admin
    plan_id: str = "demo"
    key_id: Optional[int] = None
    label: Optional[str] = None
    # A business supplying its own Gemini key would land here; it is
    # passed straight through to llm_provider.get_llm(api_key=...).
    api_key: Optional[str] = None
    # Set when a paying individual presented a valid subscription token.
    subscription_id: Optional[int] = None
    email: Optional[str] = None
    expires_at: Optional[str] = None
    claims: Dict[str, str] = field(default_factory=dict)

    @property
    def plan(self) -> plans.Plan:
        return plans.get(self.plan_id)


def _client_id(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    return f"anon:{host}"


_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _is_local_dev_request(request: Request) -> bool:
    """
    True only for a request that both (a) originates from this same
    machine and (b) is not a public deployment.

    On Render, PUBLIC_BASE_URL/PUBLIC_DEPLOYMENT is set, so this is
    False there regardless of the client address. Locally, neither is
    set, and a request from anywhere but this machine still fails the
    host check. So this can never quietly widen who gets an unlimited
    plan on a real deployment.
    """

    if config.is_public_deployment():
        return False

    host = request.client.host if request.client else ""
    return host in _LOCAL_HOSTS


async def get_principal(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_subscription_token: str | None = Header(
        default=None, alias="X-Subscription-Token"
    ),
    authorization: str | None = Header(default=None),
) -> Principal:
    """
    Resolve who is calling, and therefore what they are entitled to.

    Three kinds of caller:

      * a business, presenting `X-API-Key: sd_live_...` (or the same
        value as `Authorization: Bearer ...`)
      * everyone else, who gets the demo plan

    The plan comes from the database on every request. A browser cannot
    ask for a better one: sending plan_id="premium" in the body changes
    nothing, because nothing here reads it.
    """

    presented = x_api_key

    if not presented and authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer":
            presented = value.strip()

    if presented:

        record = store.lookup_api_key(presented)

        if record is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked API key.",
            )

        return Principal(
            id=f"key:{record['id']}",
            kind="api_key",
            plan_id=record["plan"],
            key_id=record["id"],
            label=record["label"],
        )

    # Subscription tokens belonged to the payment flow, which this
    # product no longer has. The header is still accepted and ignored so
    # that an old integration gets the free plan rather than a 401.

    # Running your own local copy on your own machine is development,
    # not usage - nothing here is billed to anyone, so it should not
    # be metered against the public demo's quota. Scoped tightly: only
    # when this is not a public deployment AND the request is coming
    # from this same machine.
    if _is_local_dev_request(request):
        return Principal(
            id=f"local-dev:{request.client.host}",
            kind="anonymous",
            plan_id="business",
        )

    return Principal(id=_client_id(request), kind="anonymous", plan_id="demo")


# ======================================================================
# QUOTA
# ======================================================================

async def enforce_quota(
    principal: Principal = Depends(get_principal),
) -> Principal:
    """
    Reports allowed per calendar month, from the caller's plan.
    0 means unlimited.

    """

    plan = principal.plan

    limit = plan.reports_per_month

    if principal.kind == "api_key":
        # A per-key override set by the admin wins over the plan.
        record_limit = None
        for row in store.list_api_keys():
            if row["id"] == principal.key_id:
                record_limit = row["monthly_limit"]
                break
        if record_limit:
            limit = record_limit

    if limit and store.usage_this_month(principal.id) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"You have used all {limit} reports included in the "
                f"{plan.name} plan this month."
            ),
        )

    # A daily ceiling on top of the monthly one, for anonymous visitors
    # only. On a public site every report is billed to whoever runs the
    # server, and one determined visitor with a script should not be
    # able to spend the month's model budget before lunch. Off by
    # default; set FREE_DAILY_REPORT_LIMIT to switch it on.
    daily = config.FREE_DAILY_REPORT_LIMIT

    if (
        daily
        and principal.kind == "anonymous"
        and store.usage_today(principal.id) >= daily
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"That is {daily} reports from this connection today. "
                f"The daily limit resets at midnight UTC. A business API "
                f"key is not subject to it."
            ),
        )

    return principal


async def enforce_chat_quota(
    principal: Principal = Depends(get_principal),
) -> Principal:
    """
    The chat endpoint's own quota - separate from enforce_quota.

    A conversation is not a report. Gating /chat on the monthly report
    quota meant three chat messages - or even one report plus two chat
    messages - permanently exhausted a demo visitor's month and made
    the agent look broken. Chat gets its own, much larger daily
    allowance instead (Plan.chat_messages_per_day; 0 = unlimited), and
    an api_key's admin-set monthly_limit override still applies on top
    of it, same as enforce_quota.
    """

    plan = principal.plan

    if principal.kind == "api_key":
        record_limit = None
        for row in store.list_api_keys():
            if row["id"] == principal.key_id:
                record_limit = row["monthly_limit"]
                break
        if record_limit and store.usage_this_month(principal.id) >= record_limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"You have used all {record_limit} calls included in "
                    f"this key's monthly limit."
                ),
            )

    limit = plan.chat_messages_per_day

    if limit and store.chat_usage_today(principal.id) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"You have used all {limit} chat messages included in "
                f"the {plan.name} plan today. This resets at midnight "
                f"UTC - full reports are unaffected and still have "
                f"their own monthly allowance."
            ),
        )

    return principal


async def require_api_key(
    principal: Principal = Depends(get_principal),
) -> Principal:
    """
    A business endpoint, for business keys only.

    This runs BEFORE the quota check, and the order matters. Quota first
    meant a developer calling /v1/chart with no key at all was told
    "you have used all 3 reports included in the Free plan this month" -
    an answer about a plan they are not on, for a problem they do not
    have. The useful answer is "send your key".
    """

    if principal.kind != "api_key":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "This endpoint needs a business API key. Send it as the "
                "X-API-Key header, or as Authorization: Bearer <key>."
            ),
        )

    return principal


async def enforce_api_quota(
    principal: Principal = Depends(require_api_key),
) -> Principal:
    """The business endpoints: key first, then the monthly limit."""
    return await enforce_quota(principal)


# ======================================================================
# ADMIN
# ======================================================================

async def require_admin(
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> Principal:

    if not config.ADMIN_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The admin panel is closed because ADMIN_TOKEN is not "
                "set in .env."
            ),
        )

    # On a public address the admin panel is one guess away from issuing
    # API keys and approving payments. A token a person could invent is
    # not enough there, so it fails closed rather than quietly holding
    # the door. On localhost a short token stays usable.
    if config.admin_token_is_weak():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The admin panel is closed because ADMIN_TOKEN is too "
                "short for a public site. Set it to at least "
                f"{config.ADMIN_TOKEN_MIN_LENGTH} random characters and "
                "restart."
            ),
        )

    if not x_admin_token or not hmac.compare_digest(
        x_admin_token, config.ADMIN_TOKEN
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin token missing or incorrect.",
        )

    return Principal(id="admin", kind="admin", plan_id="business")


# ======================================================================
# KNOWLEDGE RETRIEVAL (RAG) - placeholder
# ======================================================================

def retrieve_context(query: str, top_k: int = 5) -> list[str]:
    """
    TODO (RAG): query a vector store of classical Jyotish texts and
    return passages to append to the report prompt. Empty list keeps
    today's behaviour - no retrieved sources.
    """

    return []

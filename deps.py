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
import os
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Dict, Optional

from fastapi import Depends, Header, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

import accounts
import clientip
import config
import passes
import plans
import ratelimit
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


def client_ip(request: Request) -> str:
    """The visitor's address; see clientip.client_ip (forgery-resistant)."""
    return clientip.client_ip(request)


def _client_id(request: Request) -> str:
    return clientip.client_id(request)


_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _is_local_dev_request(request: Request) -> bool:
    """
    True only for same-machine development on a non-public deployment,
    with no forwarding headers. See clientip.is_local_dev_request.
    """
    return clientip.is_local_dev_request(request)


async def get_principal(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_subscription_token: str | None = Header(
        default=None, alias="X-Subscription-Token"
    ),
    authorization: str | None = Header(default=None),
    x_report_pass: str | None = Header(default=None, alias="X-Report-Pass"),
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

        # Per-key rate limit (requests per minute), set per client in the admin CRM; the
        # monthly quota is enforced separately (enforce_quota).
        per_minute = record.get("rate_per_minute") or config.API_KEY_RATE_PER_MINUTE
        allowed, retry = _WINDOWS.hit(f"apikey:{record['id']}", int(per_minute), 60.0)
        # Read by api.py's request-ID middleware: X-RateLimit-Limit / X-RateLimit-Remaining.
        request.state.sd_rate = (int(per_minute),
                                 max(0, int(per_minute) - _WINDOWS.count(f"apikey:{record['id']}", 60.0)))
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit: {int(per_minute)} requests per minute for this API key.",
                headers={"Retry-After": str(int(retry) + 1), "X-SD-Reason": "rate_limited"},
            )

        return Principal(
            id=f"key:{record['id']}",
            kind="api_key",
            plan_id=record["plan"],
            key_id=record["id"],
            label=record["label"],
        )

    # A pass bought with a Razorpay payment (see passes.py). Only its
    # signature and expiry are checked here, with no lookup; whether the
    # order was removed or already used is checked where it matters.
    # A bad or expired pass is treated as no pass at all (the caller is then an
    # ordinary visitor), so a stale pass left in a browser can never break the
    # rest of the site; the report endpoint then asks for payment.
    if x_report_pass:
        try:
            claims = passes.read_pass(x_report_pass)
        except passes.PassInvalid:
            claims = None

        # A pass belongs to the account that paid (its signed claims name it). With accounts
        # required, a pass that does not match the signed-in session is ignored, exactly like a
        # stale one: another account's pass, or one carried to a browser that is not signed in,
        # opens nothing.
        if claims and config.accounts_are_required() and not _is_local_dev_request(request):
            member = await _member_principal(request)
            owner = claims.get("user")

            if member is None or not owner or owner != member.claims["user_id"]:
                claims = None

        if claims:
            return Principal(
                id=f"pass:{claims['order']}",
                kind="pass",
                plan_id="single_report",
                claims={"order": claims["order"], "user": claims.get("user") or ""},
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
# RATE AND CONCURRENCY LIMITS  (Stage 2, Batch A)
# ======================================================================

_WINDOWS = ratelimit.SlidingWindow()


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, "").strip() or default))
    except ValueError:
        return default


# Simultaneous model calls: per caller, and for the whole process. This is
# what closes the check-then-record race in the monthly quota (N parallel
# requests all see "2 used of 3" before any of them records its use).
_LLM_GATE = ratelimit.ConcurrencyGate(
    per_key=_env_int("SD_LLM_PER_CALLER", 2),
    overall=_env_int("SD_LLM_MAX_CONCURRENT", 8),
)


def rate_limit(bucket: str, limit: int, window_seconds: float):
    """
    A dependency allowing `limit` calls per `window_seconds` per visitor in
    one named bucket. Same-machine development is not limited.
    """

    async def dependency(request: Request) -> None:
        if _is_local_dev_request(request):
            return

        allowed, retry = _WINDOWS.hit(
            f"{bucket}:{_client_id(request)}", limit, window_seconds
        )

        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "Too many requests from this connection. "
                    "Please wait a moment and try again."
                ),
                headers={"Retry-After": str(int(retry) + 1)},
            )

    return dependency


# Named limits, one per kind of endpoint.
limit_engine = rate_limit("engine", 20, 60)        # /api/chart, /api/guna-milan
limit_form = rate_limit("form", 5, 600)            # enquiry, meeting, feedback
limit_trait_feedback = rate_limit("trait", 10, 600)
limit_chat_burst = rate_limit("chat", 15, 60)      # on top of the daily quota
limit_pay = rate_limit("pay", 10, 600)             # starting a checkout / claiming a pass


@contextmanager
def llm_slot(principal: "Principal"):
    """Hold one in-flight model-call slot, or answer 429/503 immediately."""

    try:
        with _LLM_GATE.slot(principal.id):
            yield
    except ratelimit.Busy as busy:
        if busy.scope == "caller":
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "A request from this connection is already being "
                    "written. Please wait for it to finish."
                ),
                headers={"Retry-After": "10"},
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The server is busy writing other readings. Try again in a minute.",
            headers={"Retry-After": "30"},
        )


# ======================================================================
# PASSES (pay first)
# ======================================================================

async def check_pass(principal: Principal, *, for_report: bool) -> None:
    """Ask Razorpay (cached for a few seconds) whether this pass's order may still be
    used: not removed by the admin and, for a report, not already delivered."""

    try:
        await run_in_threadpool(
            passes.check_entitlement, principal.claims["order"], for_report=for_report
        )
    except passes.PassRevoked as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=error.public)
    except passes.PaymentUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=("We could not confirm your payment with Razorpay just now. "
                    "Nothing was used. Please try again in a minute."),
            headers={"Retry-After": "15"},
        )


limit_report = rate_limit("report", 20, 600)       # reports asked for by one connection


# ======================================================================
# ACCOUNTS: who may use what (Stage 3, Loop 5)
# ======================================================================
#
# When accounts are configured, an ordinary visitor (not a business key, not a paid pass,
# not same-machine development) must be signed in with a verified e-mail:
#
#   Kundli, today's / this month's horoscope, free readings   a verified account
#   everything else (compatibility, chat, yearly horoscope,
#   the complete reading, full chart data)                     a payment (a pass)
#
# The answers carry X-SD-Reason so the page can say the right thing: login_required (401)
# or premium_required (402). With accounts off nothing here changes the old behaviour.

def _accounts_gate_applies(principal: Principal) -> bool:
    """
    True for an ordinary visitor who must sign in. It is true whenever accounts are REQUIRED
    (always on a public deployment), not only when they are configured: if the sign-in setup
    is missing, the visitor is refused (503, accounts_unavailable) and never let through
    anonymously.
    """
    return bool(
        config.accounts_are_required()
        and principal.kind == "anonymous"
        and not principal.id.startswith("local-dev:")
    )


def _accounts_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Sign-in is being set up and is not available yet, so reports cannot be created right now. "
               "Please try again later.",
        headers={"X-SD-Reason": "accounts_unavailable", "Retry-After": "300"},
    )


def _login_required() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Please sign in with your e-mail to continue. It is free and takes a minute.",
        headers={"X-SD-Reason": "login_required"},
    )


def _premium_required(what: str = "This") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        detail=f"{what} is part of the paid unlock. One payment opens it.",
        headers={"X-SD-Reason": "premium_required"},
    )


async def _member_principal(request: Request) -> Optional[Principal]:
    if not config.accounts_are_configured():
        return None

    user = await run_in_threadpool(accounts.user_from_request, request)

    if user is None:
        return None

    return Principal(
        id=f"user:{int(user['user_id'])}",
        kind="member",
        plan_id=plans.MEMBER.id,
        email=user.get("email"),
        claims={"user_id": str(int(user["user_id"]))},
    )


async def enforce_account_access(
    request: Request,
    principal: Principal = Depends(get_principal),
) -> Principal:
    """
    Kundli (the chart): a verified account gets the chart a free account may see; a pass,
    a business key and same-machine development are unaffected.
    """

    if not _accounts_gate_applies(principal):
        return principal

    member = await _member_principal(request)

    if member is None:
        raise _login_required() if config.accounts_are_configured() else _accounts_unavailable()

    return member


async def enforce_horoscope_access(
    request: Request,
    principal: Principal = Depends(get_principal),
) -> Principal:
    """
    Horoscopes: a verified account (daily and monthly only, a daily cap because each one
    uses the language model). Anyone else is metered as before.
    """

    if not _accounts_gate_applies(principal):
        return await enforce_quota(principal)

    member = await _member_principal(request)

    if member is None:
        raise _login_required() if config.accounts_are_configured() else _accounts_unavailable()

    cap = config.MEMBER_HOROSCOPES_PER_DAY

    if store.usage_today_endpoint(member.id, "/api/horoscope") >= cap:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(f"You have asked for {cap} horoscopes today. The limit resets at midnight UTC."),
            headers={"X-SD-Reason": "horoscope_daily_limit"},
        )

    return member


def require_free_horoscope_period(principal: Principal, period: str) -> None:
    """A free account may not ask for the yearly horoscope (that one is paid)."""

    if principal.kind == "member" and (period or "").strip().lower() not in plans.FREE_HOROSCOPE_PERIODS:
        raise _premium_required("The yearly horoscope")


async def enforce_premium_access(
    request: Request,
    principal: Principal = Depends(get_principal),
) -> Principal:
    """
    A paid feature (compatibility matching, the chat agent). Needs a pass; a verified account
    without one is told it is part of the paid unlock, a visitor without one is asked to sign in.
    """

    if principal.kind == "pass":
        await check_pass(principal, for_report=False)    # a used-up report does not end the pass

    if _accounts_gate_applies(principal):
        if await _member_principal(request) is None:
            raise _login_required() if config.accounts_are_configured() else _accounts_unavailable()

        raise _premium_required()

    return principal


async def require_account_to_pay(request: Request) -> Optional[Principal]:
    """
    Starting a payment needs a verified account when accounts are required, so every payment belongs
    to an e-mail address that has been checked. Returns that account (or None where accounts are not
    required). The payment is made out to this account: see passes.start_checkout.
    """

    if not config.accounts_are_required():
        return None

    member = await _member_principal(request)

    if member is None:
        raise _login_required() if config.accounts_are_configured() else _accounts_unavailable()

    return member


async def enforce_chat_access(
    request: Request,
    principal: Principal = Depends(get_principal),
) -> Principal:
    """The chat endpoint: paid first, then its own daily allowance."""

    principal = await enforce_premium_access(request, principal)
    return await enforce_chat_quota(principal)


async def enforce_report_access(
    request: Request,
    principal: Principal = Depends(get_principal),
) -> Principal:
    """
    The public report endpoint.

    When accounts are switched on (config.accounts_are_configured), an ordinary
    visitor is either a signed-in member (a free allowance counted in the database)
    or a guest (one limited preview); see usage.py. A paid pass, a business key and
    same-machine development are unaffected, and a pass is the paid upgrade after
    the free reports are used. SD_REQUIRE_PAYMENT is for sites without accounts.

    With accounts off and SD_REQUIRE_PAYMENT on, an anonymous visitor must pay first:
    they get HTTP 402, and the page offers Razorpay. A paid pass is good for exactly
    one complete report.
    """

    if _accounts_gate_applies(principal):
        await limit_report(request)

        member = await _member_principal(request)

        if member is None:                       # no reading without a verified account
            raise _login_required() if config.accounts_are_configured() else _accounts_unavailable()

        return member

    if (
        config.REQUIRE_PAYMENT_FOR_REPORT
        and principal.kind == "anonymous"
        and not principal.id.startswith("local-dev:")
    ):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Please pay for your report first. It takes a minute, and your report is shown right after.",
        )

    if principal.kind == "pass":
        await check_pass(principal, for_report=True)

    return await enforce_quota(principal)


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

    if principal.kind == "pass":
        await check_pass(principal, for_report=False)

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

    # Chat messages are metered by enforce_chat_quota. Counting them here
    # too let three chat turns exhaust a demo visitor's three monthly
    # reports (Stage 1 finding). API keys keep a combined count, since
    # their admin-set monthly_limit is a limit on all calls.
    chat_free = principal.kind != "api_key"

    if limit and store.usage_this_month(
        principal.id, exclude_chat=chat_free
    ) >= limit:
        if principal.kind == "api_key" and record_limit:
            detail = (f"This API key has used all {limit} calls allowed this month. "
                      f"Ask your Sanatan Drishti contact to raise the limit.")
        else:
            detail = f"You have used all {limit} reports included in the {plan.name} plan this month."
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=detail)

    # A daily ceiling on top of the monthly one, for anonymous visitors
    # only. On a public site every report is billed to whoever runs the
    # server, and one determined visitor with a script should not be
    # able to spend the month's model budget before lunch. Off by
    # default; set FREE_DAILY_REPORT_LIMIT to switch it on.
    daily = config.FREE_DAILY_REPORT_LIMIT

    if (
        daily
        and principal.kind == "anonymous"
        and store.usage_today(principal.id, exclude_chat=True) >= daily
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

    if principal.kind == "pass":
        await check_pass(principal, for_report=False)    # chat is fine after the report was used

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

ADMIN_FAIL_LIMIT = 10          # wrong tokens ...
ADMIN_FAIL_WINDOW = 900.0      # ... per 15 minutes per connection
_ADMIN_FAILS = ratelimit.SlidingWindow()


async def require_admin(
    request: Request,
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

    fail_key = f"admin:{_client_id(request)}"

    if _ADMIN_FAILS.count(fail_key, ADMIN_FAIL_WINDOW) >= ADMIN_FAIL_LIMIT:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many wrong admin tokens from this connection. Try again later.",
            headers={"Retry-After": str(int(ADMIN_FAIL_WINDOW))},
        )

    # Compare as bytes: compare_digest raises TypeError on non-ASCII str,
    # which used to surface as a 500 instead of a clean 401.
    if not x_admin_token or not hmac.compare_digest(
        x_admin_token.encode("utf-8"), config.ADMIN_TOKEN.encode("utf-8")
    ):
        if x_admin_token:                 # a wrong guess, not just "no token yet"
            _ADMIN_FAILS.record(fail_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin token missing or incorrect.",
        )

    _ADMIN_FAILS.reset(fail_key)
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

"""
Sanatan Drishti - central configuration.

Everything secret is read from the environment (.env) here and NOWHERE else.
No other module reads os.getenv for secrets, and no secret is ever returned
by an API endpoint or rendered into the web page.
"""

import os

from dotenv import load_dotenv


load_dotenv()


# ----------------------------------------------------------------------
# Placeholder detection (Stage 2, security fix C3)
# ----------------------------------------------------------------------
#
# .env.example ships readable placeholder text. A copied example must
# never be accepted as a real credential: "change-me-to-something-long-
# and-random" is 38 characters, so a length check alone waved it through
# as a strong admin token.

_PLACEHOLDER_MARKERS = (
    "change-me", "changeme", "change_me", "your-", "your_", "yourdomain",
    "example", "replace-me", "replace_me", "placeholder", "paste-here",
    "xxxx", "<", ">", "...",
)
_WEAK_EXACT = {
    "admin", "password", "secret", "token", "test", "demo", "default",
    "12345678", "123456789", "1234567890", "qwerty", "letmein",
}


def is_placeholder(value) -> bool:
    """True for empty, template-looking or trivially weak values."""
    if value is None:
        return True
    text = str(value).strip().lower()
    if not text:
        return True
    if text in _WEAK_EXACT:
        return True
    return any(marker in text for marker in _PLACEHOLDER_MARKERS)


def _clean_secret(value):
    """Return the value, or None if it is only a template placeholder."""
    if value is None:
        return None
    value = value.strip()
    return None if is_placeholder(value) else value


def _env_number(name: str, default, cast, low=None, high=None):
    """A numeric env var that can never stop the server booting: junk or out-of-range -> default."""
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = cast(str(raw).strip())
    except (TypeError, ValueError):
        return default
    if (low is not None and value < low) or (high is not None and value > high):
        return default
    return value



# ----------------------------------------------------------------------
# Gemini
# ----------------------------------------------------------------------

# The project historically used GEMINI_API_KEY; GOOGLE_API_KEY is accepted
# as a fallback because langchain-google-genai also uses that name.
# A placeholder such as "your-google-ai-studio-key" counts as unset, so
# the app does not report "configured" and then fail on the first call.
GEMINI_API_KEY = (
    _clean_secret(os.getenv("GEMINI_API_KEY"))
    or _clean_secret(os.getenv("GOOGLE_API_KEY"))
)

# Keep the model the project was already using; override in .env if needed.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

GEMINI_TEMPERATURE = _env_number("GEMINI_TEMPERATURE", 0.4, float, 0.0, 2.0)

# Google returns 503 "this model is currently experiencing high demand"
# on popular models at busy times. Rather than hanging, try these next,
# in order. Comma-separated in .env to change them.
#
# gemini-2.5-flash and gemini-2.5-flash-lite were removed from this
# default chain: Google now rejects both outright for new callers with
# "is no longer available to new users" (HTTP 404), so they were pure
# dead weight - every request wasted a full round trip finding that out
# before ever reaching a model that could actually answer.
#
# gemini-2.0-flash and gemini-2.0-flash-lite are gone too: the live API answered
# "no longer available" (HTTP 404) for both on 16 Nov 2026 (Stage 2 live test),
# so they are removed from the default chain for the same reason.
GEMINI_FALLBACK_MODELS = [
    name.strip()
    for name in os.getenv(
        "GEMINI_FALLBACK_MODELS",
        "gemini-3.5-flash,gemini-3.5-flash-lite",
    ).split(",")
    if name.strip()
]

# Per-attempt ceiling, seconds. Keeps one busy model from holding a
# customer's request open indefinitely.
GEMINI_TIMEOUT_SECONDS = _env_number("GEMINI_TIMEOUT_SECONDS", 45.0, float, 1.0, 600.0)

# A full multi-section report is a much longer generation than a chat answer.
# The Stage 2 live test (16 Nov 2026) showed the primary model hitting the 45 s
# per-attempt ceiling above (HTTP 504 DEADLINE_EXCEEDED) on a 14-section
# reading, so reports get their own, longer per-attempt and total budgets.
# Chat and horoscopes keep the short ones.
#
# The report is now written as several smaller PARALLEL calls (see
# REPORT_PARALLEL_GROUPS), each about a third of the old output, so the budgets
# are per group. 50 s per attempt lets a healthy model finish a group while still
# leaving room to reach the fast fallback model; 150 s is the ceiling for a group
# across all models. If REPORT_PARALLEL_GROUPS is set to 1 (one big call) raise
# these to 100 / 220.
LLM_REPORT_ATTEMPT_SECONDS = _env_number("LLM_REPORT_ATTEMPT_SECONDS", 50.0, float, 10.0, 600.0)
LLM_REPORT_DEADLINE_SECONDS = _env_number("LLM_REPORT_DEADLINE_SECONDS", 150.0, float, 10.0, 900.0)

# How many parallel model calls one report is split into. Each call writes a
# slice of the sections (e.g. 5 + 5 + 4 of 14), so the customer waits for the
# slowest slice instead of the whole reading. 1 = the old single call. Plans with
# only a few sections (the free tier) are never split. Costs about N times the
# input tokens of one call, because each slice is sent the same chart facts.
REPORT_PARALLEL_GROUPS = _env_number("REPORT_PARALLEL_GROUPS", 3, int, 1, 6)

# Optional: how much "thinking" a Gemini 3.x model does before answering
# ("minimal", "low", "medium", "high"). Thinking is the usual reason a flash
# model takes tens of seconds; "low" or "minimal" is much faster and is plenty for
# interpreting facts that were already calculated. Empty = the provider default.
# Only applied to gemini-3.* models; an unsupported value is ignored, not fatal.
GEMINI_THINKING_LEVEL = (os.getenv("GEMINI_THINKING_LEVEL") or "").strip().lower()
if GEMINI_THINKING_LEVEL not in ("", "minimal", "low", "medium", "high"):
    GEMINI_THINKING_LEVEL = ""

# Output-token ceilings (Stage 2). Without an explicit limit each provider
# applies its own default - Anthropic's adapter silently uses a small one - and
# a long reading is cut off mid-sentence. 14 sections in Hindi or another Indic
# script can need several times the tokens of English, hence the generous
# report ceiling. Chat answers are short by design.
LLM_MAX_OUTPUT_TOKENS = _env_number("LLM_MAX_OUTPUT_TOKENS", 8192, int, 256, 65536)
# Model prices for the admin's cost estimate, US dollars per million tokens. Defaults are the
# listed paid-tier rates for gemini-3.6-flash as of Nov 2026; change them when the model or
# Google's price changes (the estimate is only as good as these two numbers).
MODEL_INPUT_USD_PER_M = _env_number("SD_MODEL_INPUT_USD_PER_M", 0.75, float, 0.0, 1000.0)
MODEL_OUTPUT_USD_PER_M = _env_number("SD_MODEL_OUTPUT_USD_PER_M", 3.75, float, 0.0, 1000.0)
CHAT_MAX_OUTPUT_TOKENS = _env_number("CHAT_MAX_OUTPUT_TOKENS", 1500, int, 64, 16384)

# AI Astrologer (astrologer.py) - the one place its model settings live.
#   SD_AI_TEMPERATURE   0.25: steady, low-speculation answers. Gemini 3.x models use fixed
#                       sampling and ignore it (the adapter warns); it applies to the fallbacks.
#   SD_AI_QUICK_TOKENS / SD_AI_DETAILED_TOKENS: output ceilings for the two answer modes.
#   SD_AI_ATTEMPT_SECONDS: one model attempt; a stalled model is abandoned for the next.
#   SD_AI_DEADLINE_SECONDS: the whole answer, across fallbacks and retries.
#   SD_AI_THINKING_LEVEL: "low" thinking on Gemini 3.x (faster for conversation).
AI_TEMPERATURE = _env_number("SD_AI_TEMPERATURE", 0.25, float, 0.0, 1.0)
AI_QUICK_TOKENS = _env_number("SD_AI_QUICK_TOKENS", 700, int, 200, 8192)
AI_DETAILED_TOKENS = _env_number("SD_AI_DETAILED_TOKENS", 1600, int, 300, 8192)
AI_ATTEMPT_SECONDS = _env_number("SD_AI_ATTEMPT_SECONDS", 16.0, float, 10.0, 60.0)
AI_DEADLINE_SECONDS = _env_number("SD_AI_DEADLINE_SECONDS", 45.0, float, 15.0, 120.0)
# SD_AI_QUICK_MODELS: models tried FIRST for a quick AI Astrologer answer (comma separated; only
# names already in the active provider's chain count; the rest stay as fallbacks). Measured on the
# live site 26 Nov 2026: gemini-3.6-flash and gemini-3.5-flash both hit Google's 504 deadline
# (~15 s each) while gemini-3.5-flash-lite answered in 3 s - 35 s in all for one quick answer.
AI_QUICK_MODELS = [m.strip() for m in (os.getenv("SD_AI_QUICK_MODELS") or
                                        "gemini-3.5-flash-lite").split(",") if m.strip()]
AI_THINKING_LEVEL = (os.getenv("SD_AI_THINKING_LEVEL") or "low").strip().lower()
if AI_THINKING_LEVEL not in ("", "minimal", "low", "medium", "high"):
    AI_THINKING_LEVEL = "low"

# Wall-clock budget for ONE report across every model and retry. Per-attempt
# timeouts alone allow models x passes x timeout (about 7 minutes by default).
LLM_TOTAL_DEADLINE_SECONDS = _env_number("LLM_TOTAL_DEADLINE_SECONDS", 150.0, float, 5.0, 900.0)

# Module 15: how many times the whole model chain is walked (with exponential backoff
# between passes: LLM_BACKOFF_SECONDS, then twice that ...). A rate-limited provider that
# says how long to wait gets that wait instead, up to LLM_MAX_BACKOFF_SECONDS. The time
# budget above always wins, so more passes never mean a longer request.
API_KEY_RATE_PER_MINUTE = _env_number("SD_API_KEY_RATE_PER_MINUTE", 60, int, 1, 6000)
LLM_PASSES = _env_number("LLM_PASSES", 3, int, 1, 5)
LLM_BACKOFF_SECONDS = _env_number("LLM_BACKOFF_SECONDS", 2.0, float, 0.0, 30.0)
LLM_MAX_BACKOFF_SECONDS = _env_number("LLM_MAX_BACKOFF_SECONDS", 50.0, float, 0.0, 120.0)

# How long an identical report request is answered from memory instead of
# being paid for again (double-click, refresh, retry after a dropped page).
REPORT_CACHE_SECONDS = _env_number("REPORT_CACHE_SECONDS", 900, int, 0, 86400)


# ----------------------------------------------------------------------
# Application
# ----------------------------------------------------------------------

APP_NAME = "Sanatan Drishti"

APP_VERSION = "2.0.0"

# Comma separated list, "*" for all.
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "*").split(",")
    if origin.strip()
]


# ----------------------------------------------------------------------
# Admin
# ----------------------------------------------------------------------

# Set ADMIN_TOKEN in .env to open the admin panel. If it is unset the
# admin API refuses every request, which is the safe default.
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "").strip() or None

DATABASE_PATH = os.getenv("DATABASE_PATH", "sanatan_drishti.db")

# On a public address the admin panel can issue API keys and approve
# payments, so the token guarding it has to be something nobody guesses.
# 24 random characters is far past brute force; a memorable phrase is
# not. This is only enforced once PUBLIC_BASE_URL is set - on localhost
# a short token stays convenient.
ADMIN_TOKEN_MIN_LENGTH = 24


# ----------------------------------------------------------------------
# Public site
# ----------------------------------------------------------------------

# The address the site is served from in production. Canonical URLs,
# Open Graph tags, the sitemap and robots.txt are all built from this,
# so nothing in the HTML has to hardcode localhost.
#
#   PUBLIC_BASE_URL=https://sanatandrishti.com
#
# Left unset, the app falls back to the host the request arrived on,
# which is what you want while developing.
#
# Render injects RENDER_EXTERNAL_URL itself, so a Render deploy knows its
# own address without anyone typing it. A template value such as
# "https://yourdomain.com" counts as unset.
PUBLIC_BASE_URL = _clean_secret(
    os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    or os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
) or None

# Set by whatever exposes this server to the internet - a host, or the
# tunnel started by _GO_PUBLIC.bat. It does not need to know the address,
# only that there now is one. See is_public_deployment() below.
PUBLIC_DEPLOYMENT = os.getenv("PUBLIC_DEPLOYMENT", "").strip().lower() in (
    "1", "true", "yes", "on"
)

# Render sets RENDER=true in every service it runs. A deploy there is
# public by definition, whether or not anyone remembered to say so
# (Stage 1 finding C1: a fresh Render deploy with neither variable set
# was treated as localhost).
ON_RENDER = os.getenv("RENDER", "").strip().lower() in ("1", "true", "yes", "on")

# How many reverse proxies sit between the internet and this process and
# append to X-Forwarded-For. The visitor's address is then the Nth entry
# FROM THE RIGHT: the right-hand entries were written by our own proxies,
# the left-hand ones can be forged by the visitor. 0 = trust nothing and
# use the socket address. Unset: 1 on a public deployment (one proxy, as
# on Render and on the Cloudflare tunnel), 0 on a laptop.
#
# If Render in fact puts two hops in front, every visitor shares one
# identity (over-limiting) - the safe direction to be wrong in. Raise it
# to 2 only after checking real headers.
def _proxy_hops() -> int:
    raw = os.getenv("SD_TRUSTED_PROXY_HOPS", "").strip()
    if raw:
        try:
            return max(0, min(5, int(raw)))
        except ValueError:
            return 0
    return 1 if (PUBLIC_DEPLOYMENT or ON_RENDER or PUBLIC_BASE_URL) else 0


TRUSTED_PROXY_HOPS = _proxy_hops()

SITE_TAGLINE = os.getenv(
    "SITE_TAGLINE",
    "Vedic birth charts calculated from real ephemeris data",
).strip()

CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "").strip() or None

# Shown on the Business page so companies know who they are dealing with.
BUSINESS_NAME = os.getenv("BUSINESS_NAME", "").strip() or None

# WhatsApp click-to-chat number for business inquiries. This is a
# code-level fallback only. The admin panel (Settings -> WhatsApp) is
# the normal way to set it, and always wins when set there - that is
# what lets a business we resell this product to plug in their own
# number with no code change. The default below is this deployment's
# own number (the same one already shown on the Contact page), so the
# button works out of the box; set WHATSAPP_NUMBER to override it, or
# clear it in the admin panel to hide the button entirely.
WHATSAPP_NUMBER = os.getenv("WHATSAPP_NUMBER", "+91 7454951900").strip() or None




def is_public_deployment() -> bool:
    """
    True once strangers can reach this server. Turns on the checks that
    only matter then.

    Two ways to be public, and the second one exists because of a real
    hole. A tunnel hands out a fresh address every time it starts, so
    PUBLIC_BASE_URL cannot be set in advance - and without it the server
    would have believed it was still sitting safely on localhost while
    the whole internet could reach the admin panel. PUBLIC_DEPLOYMENT is
    set by whatever makes the site reachable, regardless of whether the
    address is known yet.
    """
    return bool(PUBLIC_BASE_URL or PUBLIC_DEPLOYMENT or ON_RENDER)


def admin_token_is_weak() -> bool:
    """
    True when the admin panel should refuse to open. Never returns or
    logs the token itself - only the verdict.

    A template placeholder ("change-me-...") is refused everywhere, not
    just on public addresses: a copied .env.example must not open the
    panel. Length is enforced once the site is public.
    """
    if not ADMIN_TOKEN:
        return False
    if is_placeholder(ADMIN_TOKEN):
        return True
    if not is_public_deployment():
        return False
    return len(ADMIN_TOKEN) < ADMIN_TOKEN_MIN_LENGTH


def public_base_url(request_base: str | None = None) -> str:
    """
    The site's own address. PUBLIC_BASE_URL wins; otherwise fall back to
    whatever host the request came in on.
    """
    if PUBLIC_BASE_URL:
        return PUBLIC_BASE_URL
    if request_base:
        return request_base.rstrip("/")
    return "http://localhost:8000"


# ----------------------------------------------------------------------
# Durable storage for customer leads (optional)
# ----------------------------------------------------------------------
#
# The default database is a SQLite file on the server's own disk, and a free
# Render instance has no persistent disk: the file is empty again after every
# restart. When these two are set, meeting bookings, enquiries and feedback are
# kept in a free Supabase project instead (see durable.py and
# docs/supabase_setup.sql). Left unset, nothing changes.
#
#   SUPABASE_URL          https://<project-ref>.supabase.co
#   SUPABASE_SERVICE_KEY  the project's service_role / secret key (server-side only)
DURABLE_URL = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
# A Supabase key never contains whitespace, but a copy from the dashboard (which shows the key
# over two lines) can carry a line break into the middle of it - the live outage of 18-20 Nov 2026.
# Every whitespace character is removed, not just the ends.
DURABLE_KEY = _clean_secret("".join((os.getenv("SUPABASE_SERVICE_KEY") or "").split()) or None)
if not DURABLE_URL or is_placeholder(DURABLE_URL) or not DURABLE_KEY:
    DURABLE_URL, DURABLE_KEY = "", None


def durable_is_configured() -> bool:
    """True when leads go to the external store. Never returns the key."""
    return bool(DURABLE_URL and DURABLE_KEY)


# ----------------------------------------------------------------------
# Pay first, then get the report (Razorpay; no database)
# ----------------------------------------------------------------------
#
# A customer pays for one report on Razorpay. The server checks the payment
# with Razorpay and hands the browser a signed "pass" for that one order. We
# store no customer e-mail or phone number: Razorpay already holds them, and
# the "used" / "removed" marks for each order are written onto the Razorpay
# order itself. See passes.py and docs/PAY_FIRST.md.
#
#   RAZORPAY_KEY_ID       rzp_test_... while testing, rzp_live_... when selling
#   RAZORPAY_KEY_SECRET   the matching secret (server-side only)
#   SD_PASS_SECRET        32+ random characters; signs the passes
#   SD_REPORT_PRICE_INR   price of one report in whole rupees (no default on
#                         purpose: the price is your decision)
#   SD_PASS_HOURS         how long a pass stays valid (default 24)
#   SD_REQUIRE_PAYMENT    1 = /api/report needs a pass (default: off)
RAZORPAY_KEY_ID = _clean_secret(os.getenv("RAZORPAY_KEY_ID"))
RAZORPAY_KEY_SECRET = _clean_secret(os.getenv("RAZORPAY_KEY_SECRET"))
# The secret typed when the webhook is created in the Razorpay dashboard (Settings > Webhooks).
# A different value from the API key secret. Without it the webhook endpoint refuses every call
# (payments still activate through the browser's verified callback and the status check).
RAZORPAY_WEBHOOK_SECRET = _clean_secret(os.getenv("RAZORPAY_WEBHOOK_SECRET"))
PASS_SECRET_MIN_LENGTH = 32
PASS_SECRET = _clean_secret(os.getenv("SD_PASS_SECRET"))
if PASS_SECRET and len(PASS_SECRET) < PASS_SECRET_MIN_LENGTH:
    PASS_SECRET = None                     # too short to sign anything: treated as unset
REPORT_PRICE_INR = _env_number("SD_REPORT_PRICE_INR", 0, int, 0, 100000)
PASS_VALID_HOURS = _env_number("SD_PASS_HOURS", 24, int, 1, 168)
REQUIRE_PAYMENT_FOR_REPORT = os.getenv("SD_REQUIRE_PAYMENT", "").strip().lower() in (
    "1", "true", "yes", "on"
)


def payments_are_configured() -> bool:
    """True when a customer can be charged and a pass can be signed."""
    return bool(
        RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET and PASS_SECRET and REPORT_PRICE_INR > 0
    )


def payment_mode() -> str:
    """'test', 'live' or 'off' - taken from the key id's prefix. Never returns a key."""
    if not payments_are_configured():
        return "off"
    return "live" if (RAZORPAY_KEY_ID or "").startswith("rzp_live_") else "test"


# ----------------------------------------------------------------------
# Accounts: sign in with an e-mail code (Stage 3)
# ----------------------------------------------------------------------
#
#   RESEND_API_KEY      the mail provider's key (secret, host environment only)
#   SD_MAIL_FROM        the sender, on a domain verified with the provider,
#                       e.g.  Sanatan Drishti <login@yourdomain.com>
#   SD_SESSION_SECRET   32+ random characters. Signs every stored code and
#                       session token. A different value from every other secret.
#   SD_BLOCKED_EMAIL_DOMAINS   optional, comma-separated (throwaway-mail domains)
#
# The accounts live in the Supabase project (SUPABASE_URL / SUPABASE_SERVICE_KEY,
# tables from docs/supabase_stage3.sql). Not all set = sign-in is off and the
# site behaves exactly as before.
RESEND_API_KEY = _clean_secret(os.getenv("RESEND_API_KEY"))
MAIL_FROM = (os.getenv("SD_MAIL_FROM") or "").strip()
if is_placeholder(MAIL_FROM) or "@" not in MAIL_FROM or "\n" in MAIL_FROM or "\r" in MAIL_FROM:
    MAIL_FROM = ""

SESSION_SECRET_MIN_LENGTH = 32
SESSION_SECRET = _clean_secret(os.getenv("SD_SESSION_SECRET"))
if SESSION_SECRET and len(SESSION_SECRET) < SESSION_SECRET_MIN_LENGTH:
    SESSION_SECRET = None

OTP_TTL_SECONDS = _env_number("SD_OTP_TTL_SECONDS", 600, int, 120, 1800)
OTP_MAX_ATTEMPTS = _env_number("SD_OTP_MAX_ATTEMPTS", 5, int, 3, 10)
OTP_RESEND_SECONDS = _env_number("SD_OTP_RESEND_SECONDS", 60, int, 30, 600)
OTP_MAX_PER_HOUR = _env_number("SD_OTP_MAX_PER_HOUR", 5, int, 2, 20)
SESSION_DAYS = _env_number("SD_SESSION_DAYS", 30, int, 1, 90)
BLOCKED_EMAIL_DOMAINS = frozenset(
    d.strip().lower() for d in (os.getenv("SD_BLOCKED_EMAIL_DOMAINS") or "").split(",") if d.strip()
)

# Pre-Stage-5: e-mail and password accounts.
#
#   BREVO_API_KEY        a second mail provider (Brevo), usable without owning a domain: the
#                        sender is a single verified address. Either provider works; Resend wins
#                        when both are set.
#   SD_EMAIL_VERIFICATION  "required" (default): a new account must confirm its address with an
#                        e-mailed code before it can generate anything. "off": accounts work as soon
#                        as they are created - the temporary setting while no mail provider is set up
#                        (the custom domain is deferred). Turn it back to "required" once mail works.
#   SD_SIGNUPS_PER_NETWORK_DAY  new accounts one network (IP address) may create in 24 hours, so the
#                        free allowance cannot be multiplied by creating accounts in a loop.
#   SD_LOGIN_MAX_FAILURES / SD_LOGIN_LOCK_SECONDS  wrong passwords before an address is locked, and
#                        for how long.
BREVO_API_KEY = _clean_secret(os.getenv("BREVO_API_KEY"))
EMAIL_VERIFICATION = (os.getenv("SD_EMAIL_VERIFICATION") or "required").strip().lower()
if EMAIL_VERIFICATION not in ("required", "off"):
    EMAIL_VERIFICATION = "required"
SIGNUPS_PER_NETWORK_DAY = _env_number("SD_SIGNUPS_PER_NETWORK_DAY", 5, int, 1, 1000)
LOGIN_MAX_FAILURES = _env_number("SD_LOGIN_MAX_FAILURES", 8, int, 3, 50)
LOGIN_LOCK_SECONDS = _env_number("SD_LOGIN_LOCK_SECONDS", 900, int, 60, 86400)


# Free allowance (Stage 3, Loops 4 and 5). The business rules:
#   * everything starts with a verified e-mail account: a visitor without one is asked to
#     sign in, and gets no free reading, Kundli, horoscope or chat;
#   * a verified account gets its Kundli, today's and this month's horoscope, and
#     SD_FREE_REPORTS free readings, each showing the three free sections (plans.FREE_SECTIONS);
#     every other section and feature is shown locked until a payment unlocks it;
#   * SD_MEMBER_HOROSCOPES_PER_DAY caps the free horoscopes (they use the language model).
# SD_GUEST_REPORTS / SD_GUEST_IP_DAILY are left from Loop 4 and are not used while accounts are on:
# a guest preview does not exist any more.
FREE_REPORTS_PER_USER = _env_number("SD_FREE_REPORTS", 5, int, 0, 50)
MEMBER_HOROSCOPES_PER_DAY = _env_number("SD_MEMBER_HOROSCOPES_PER_DAY", 10, int, 1, 200)
GUEST_REPORTS = _env_number("SD_GUEST_REPORTS", 1, int, 0, 5)
GUEST_IP_DAILY_LIMIT = _env_number("SD_GUEST_IP_DAILY", 5, int, 0, 1000)    # 0 = no network limit
USAGE_HOLD_SECONDS = _env_number("SD_USAGE_HOLD_SECONDS", 900, int, 300, 7200)


def mail_is_configured() -> bool:
    """True when the site can send e-mail (sign-in codes, verification, password reset)."""
    return bool((RESEND_API_KEY or BREVO_API_KEY) and MAIL_FROM)


def email_verification_required() -> bool:
    return EMAIL_VERIFICATION != "off"


def accounts_are_configured() -> bool:
    """True when accounts can be created and stored: the database and the session secret, plus a
    mail provider unless e-mail verification is switched off (SD_EMAIL_VERIFICATION=off)."""
    return bool(durable_is_configured() and SESSION_SECRET
                and (mail_is_configured() or not email_verification_required()))


def accounts_are_required() -> bool:
    """
    True when nobody may use the account-gated features (a report, Kundli, horoscope, compatibility,
    chat) without a verified account. On a public deployment that is always the case, so a missing
    sign-in setup can only ever REFUSE requests, never let them through anonymously. Set
    SD_REQUIRE_ACCOUNTS=0 to switch this off on a public deployment (a temporary measure while sign-in
    is being set up); SD_REQUIRE_ACCOUNTS=1 turns it on anywhere. Same-machine development is exempt.
    """
    raw = os.getenv("SD_REQUIRE_ACCOUNTS", "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return accounts_are_configured()
    if raw in ("1", "true", "yes", "on"):
        return True
    return bool(is_public_deployment() or accounts_are_configured())


# ----------------------------------------------------------------------
# Future SaaS seams (deliberately NOT implemented yet)
# ----------------------------------------------------------------------

# When auth/subscriptions are added these become real values instead of
# the anonymous defaults in deps.py.
AUTH_ENABLED = os.getenv("AUTH_ENABLED", "false").lower() == "true"

# Reports allowed per identity per day. 0 = unlimited (current behaviour).
FREE_DAILY_REPORT_LIMIT = _env_number("FREE_DAILY_REPORT_LIMIT", 0, int, low=0, high=100000)


def gemini_is_configured() -> bool:
    """True when a Gemini key is present. Never returns the key itself."""
    return bool(GEMINI_API_KEY)


def require_gemini_key() -> str:
    if not GEMINI_API_KEY:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add it to the .env file next to "
            "this module (GEMINI_API_KEY=...)."
        )
    return GEMINI_API_KEY


def razorpay_mode() -> str:
    """'test' or 'live' for a Razorpay order (taken from the key id's prefix)."""
    return "live" if (RAZORPAY_KEY_ID or "").startswith("rzp_live_") else "test"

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
# Gemini
# ----------------------------------------------------------------------

# The project historically used GEMINI_API_KEY; GOOGLE_API_KEY is accepted
# as a fallback because langchain-google-genai also uses that name.
GEMINI_API_KEY = (
    os.getenv("GEMINI_API_KEY")
    or os.getenv("GOOGLE_API_KEY")
)

# Keep the model the project was already using; override in .env if needed.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

GEMINI_TEMPERATURE = float(os.getenv("GEMINI_TEMPERATURE", "0.4"))

# Google returns 503 "this model is currently experiencing high demand"
# on popular models at busy times. Rather than hanging, try these next,
# in order. Comma-separated in .env to change them.
#
# gemini-2.5-flash and gemini-2.5-flash-lite were removed from this
# default chain: Google now rejects both outright for new callers with
# "is no longer available to new users" (HTTP 404), so they were pure
# dead weight - every request wasted a full round trip finding that out
# before ever reaching a model that could actually answer.
GEMINI_FALLBACK_MODELS = [
    name.strip()
    for name in os.getenv(
        "GEMINI_FALLBACK_MODELS",
        "gemini-3.5-flash,gemini-3.5-flash-lite,gemini-2.0-flash,"
        "gemini-2.0-flash-lite",
    ).split(",")
    if name.strip()
]

# Per-attempt ceiling, seconds. Keeps one busy model from holding a
# customer's request open indefinitely.
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "45"))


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
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/") or None

# Set by whatever exposes this server to the internet - a host, or the
# tunnel started by _GO_PUBLIC.bat. It does not need to know the address,
# only that there now is one. See is_public_deployment() below.
PUBLIC_DEPLOYMENT = os.getenv("PUBLIC_DEPLOYMENT", "").strip().lower() in (
    "1", "true", "yes", "on"
)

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
    return bool(PUBLIC_BASE_URL or PUBLIC_DEPLOYMENT)


def admin_token_is_weak() -> bool:
    """
    True when the admin panel should refuse to open. Never returns or
    logs the token itself - only the verdict.
    """
    if not ADMIN_TOKEN:
        return False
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
# Future SaaS seams (deliberately NOT implemented yet)
# ----------------------------------------------------------------------

# When auth/subscriptions are added these become real values instead of
# the anonymous defaults in deps.py.
AUTH_ENABLED = os.getenv("AUTH_ENABLED", "false").lower() == "true"

# Reports allowed per identity per day. 0 = unlimited (current behaviour).
FREE_DAILY_REPORT_LIMIT = int(os.getenv("FREE_DAILY_REPORT_LIMIT", "0"))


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

"""
Sanatan Drishti - the web endpoints for sign-in with an e-mail code.

All the logic is in accounts.py; this module turns it into HTTP and sets the
session cookie. Kept apart from api.py so the sign-in surface can be reviewed
(and switched off, by not setting its variables) on its own.

    GET  /api/auth/config     is sign-in switched on
    POST /api/auth/request    send a code to an e-mail address
    POST /api/auth/verify     check the code, start a session (cookie)
    GET  /api/auth/me         who is signed in (never an error: {"authenticated": false})
    POST /api/auth/logout     end the session

The session lives in an HttpOnly, SameSite=Lax cookie that script cannot read.
Every POST must be same-origin JSON: a cross-site form cannot send either, which
is the CSRF protection. CORS is not opened to credentials (api.py).
"""

from __future__ import annotations

import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import accounts
import config
import deps
import payments
import usage

def _post_guard(request: Request) -> None:
    """Every POST here is JSON from this site. Runs as a router dependency, so it answers 415/403
    before the body is even parsed (a form post gets 415, not a validation error)."""
    if request.method == "POST":
        _json_same_origin(request)


router = APIRouter(dependencies=[Depends(_post_guard)])

NO_STORE = {"Cache-Control": "no-store"}

CODE_REJECTED = "That code is not correct or has expired. Please request a new one."
CODE_REQUESTED = (
    "If that address can receive mail, a six-digit code is on its way. "
    "It works for {minutes} minutes."
)


class RequestCode(BaseModel):
    email: str = Field(max_length=254)


class VerifyCode(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=16)


def _off() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Sign-in is not switched on yet.",
    )


def _unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="We could not complete that just now. Nothing was changed. Please try again in a minute.",
        headers={"Retry-After": "30"},
    )


def _json_same_origin(request: Request) -> None:
    """CSRF guard for the cookie: JSON content type, and an Origin (if the browser
    sent one) that is this site."""

    if not (request.headers.get("content-type") or "").lower().startswith("application/json"):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            detail="Send JSON.")

    origin = request.headers.get("origin")

    if origin is None:
        return

    allowed = {(request.headers.get("host") or "").lower()}

    if config.PUBLIC_BASE_URL:
        allowed.add(urllib.parse.urlparse(config.PUBLIC_BASE_URL).netloc.lower())

    if urllib.parse.urlparse(origin).netloc.lower() not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-site request refused.")


def _set_cookie(response: JSONResponse, request: Request, token: str, max_age: int) -> None:
    response.set_cookie(
        accounts.COOKIE_NAME, token, max_age=max_age, path="/",
        httponly=True, samesite="lax",
        secure=not deps._is_local_dev_request(request),
    )


@router.get("/api/auth/config", tags=["auth"])
def auth_config():
    return JSONResponse({"enabled": config.accounts_are_configured(),
                         "methods": ["email"],
                         "code_minutes": config.OTP_TTL_SECONDS // 60,
                         "resend_seconds": config.OTP_RESEND_SECONDS}, headers=NO_STORE)


@router.post("/api/auth/request", tags=["auth"], status_code=status.HTTP_202_ACCEPTED,
             dependencies=[Depends(deps.rate_limit("otp-request", 6, 600))])
def auth_request(body: RequestCode, request: Request):
    """Send a sign-in code. The answer is the same for every well-formed address."""

    _json_same_origin(request)

    if not config.accounts_are_configured():
        raise _off()

    try:
        accounts.request_login_code(body.email, deps._client_id(request))
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthUnavailable:
        raise _unavailable()

    return JSONResponse(
        {"ok": True, "message": CODE_REQUESTED.format(minutes=config.OTP_TTL_SECONDS // 60),
         "resend_seconds": config.OTP_RESEND_SECONDS},
        status_code=status.HTTP_202_ACCEPTED, headers=NO_STORE,
    )


@router.post("/api/auth/verify", tags=["auth"],
             dependencies=[Depends(deps.rate_limit("otp-verify", 20, 600))])
def auth_verify(body: VerifyCode, request: Request):
    """Check the code and start a session."""

    _json_same_origin(request)

    if not config.accounts_are_configured():
        raise _off()

    try:
        result = accounts.verify_login_code(body.email, body.code)
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthRejected as rejected:
        if rejected.reason == "suspended":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="This account is not available. Please contact us.")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=CODE_REJECTED)
    except accounts.AuthUnavailable:
        raise _unavailable()

    response = JSONResponse({"ok": True, "is_new": result["is_new"]}, headers=NO_STORE)
    _set_cookie(response, request, result["token"], result["max_age"])
    return response


@router.get("/api/auth/me", tags=["auth"])
def auth_me(request: Request):
    """Who is signed in. Never an error status, so the page can call it freely."""

    user = accounts.user_from_request(request)

    if not user:
        return JSONResponse({"authenticated": False, "user": None}, headers=NO_STORE)

    return JSONResponse({
        "authenticated": True,
        "user": {"email": user.get("email"), "member_since": user.get("created_at")},
    }, headers=NO_STORE)


@router.get("/api/account/usage", tags=["auth"])
def account_usage(request: Request):
    """
    The signed-in member's free-report counter and their own report history (newest
    first). Only their own rows: the owner is taken from the session, never from the
    request.
    """

    user = accounts.user_from_request(request)

    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in.",
                            headers=NO_STORE)

    user_id = int(user["user_id"])

    try:
        counter = usage.summary(user_id)
        reports = usage.history(user_id, 20)
    except usage.UsageUnavailable:
        raise _unavailable()

    return JSONResponse({**counter, "reports": reports}, headers=NO_STORE)


@router.get("/api/account/plan", tags=["auth"])
def account_plan(request: Request):
    """
    The signed-in account's plan status (is a paid unlock active, until when, is a paid report
    waiting) and its payment history, newest first. Only this account's rows: the owner comes
    from the session, never from the request. Amounts are what Razorpay confirmed was paid.
    """

    user = accounts.user_from_request(request)

    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in.",
                            headers=NO_STORE)

    user_id = int(user["user_id"])

    try:
        plan = payments.status(user_id)
        rows = payments.history(user_id, 20)
    except payments.PaymentsUnavailable:
        raise _unavailable()

    return JSONResponse({
        **plan,
        "payments": [
            {
                "order_id": row.get("order_id"),
                "amount_inr": round(int(row.get("amount_paise") or 0) / 100, 2),
                "mode": row.get("mode"),
                "paid_at": row.get("paid_at"),
                "expires_at": row.get("expires_at"),
                "active": bool(row.get("active")),
                "report_used": bool(row.get("report_used")),
            }
            for row in rows
        ],
        "payment_count": plan["payments"],
    }, headers=NO_STORE)


@router.post("/api/auth/logout", tags=["auth"])
def auth_logout(request: Request):
    """End the session here and in the store. Always succeeds."""

    _json_same_origin(request)

    accounts.end_session(request.cookies.get(accounts.COOKIE_NAME))

    response = JSONResponse({"ok": True}, headers=NO_STORE)
    response.delete_cookie(accounts.COOKIE_NAME, path="/", httponly=True, samesite="lax",
                           secure=not deps._is_local_dev_request(request))
    return response


# ======================================================================
# Pre-Stage-5: e-mail + password
# ======================================================================

import passwords  # noqa: E402

LOGIN_REJECTED = "That e-mail address and password do not match. Please try again."


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class EmailOnly(BaseModel):
    email: str = Field(max_length=254)


class CodeOnly(BaseModel):
    code: str = Field(max_length=16)


class ResetPassword(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=16)
    password: str = Field(max_length=200)


class ChangePassword(BaseModel):
    current_password: str = Field(default="", max_length=200)
    new_password: str = Field(max_length=200)


class Profile(BaseModel):
    full_name: str = Field(default="", max_length=80)
    birth_date: str = Field(default="", max_length=20)
    birth_time: str = Field(default="", max_length=20)
    birth_place: str = Field(default="", max_length=120)
    language: str = Field(default="en", max_length=16)


def _signed_in(request: Request):
    user = accounts.user_from_request(request)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in.",
                            headers={**NO_STORE, "X-SD-Reason": "login_required"})
    return user


@router.get("/api/auth/options", tags=["auth"])
def auth_options():
    """What the login page offers: password sign-in always; codes, verification and password reset
    only while a mail provider is set up."""
    return JSONResponse({
        "enabled": config.accounts_are_configured(),
        "password": True,
        "email_codes": config.mail_is_configured(),
        "verification_required": config.email_verification_required(),
        "password_reset": config.mail_is_configured(),
        "min_password_length": passwords.MIN_LENGTH,
    }, headers=NO_STORE)


@router.post("/api/auth/signup", tags=["auth"],
             dependencies=[Depends(deps.rate_limit("signup", 10, 3600))])
def auth_signup(body: Credentials, request: Request):
    if not config.accounts_are_configured():
        raise _off()
    try:
        result = accounts.signup_with_password(body.email, body.password, deps._client_id(request))
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except passwords.PasswordRejected as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthExists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="An account with this e-mail address already exists. Please sign in.")
    except accounts.AuthRejected:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Too many new accounts from this network today. Please try again tomorrow.")
    except accounts.AuthUnavailable:
        raise _unavailable()
    response = JSONResponse({"ok": True, "verified": result["verified"], "code_sent": result["code_sent"]},
                            status_code=status.HTTP_201_CREATED, headers=NO_STORE)
    _set_cookie(response, request, result["token"], result["max_age"])
    return response


@router.post("/api/auth/login", tags=["auth"],
             dependencies=[Depends(deps.rate_limit("password-login", 20, 600))])
def auth_login(body: Credentials, request: Request):
    if not config.accounts_are_configured():
        raise _off()
    try:
        result = accounts.login_with_password(body.email, body.password)
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthRejected as rejected:
        if rejected.reason == "locked":
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                                detail="Too many wrong passwords. Please wait 15 minutes, or reset your password.")
        if rejected.reason == "suspended":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="This account is not available. Please contact us.")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=LOGIN_REJECTED)
    except accounts.AuthUnavailable:
        raise _unavailable()
    response = JSONResponse({"ok": True}, headers=NO_STORE)
    _set_cookie(response, request, result["token"], result["max_age"])
    return response


@router.post("/api/auth/password/forgot", tags=["auth"], status_code=status.HTTP_202_ACCEPTED,
             dependencies=[Depends(deps.rate_limit("password-forgot", 6, 600))])
def auth_forgot(body: EmailOnly, request: Request):
    try:
        accounts.request_password_reset(body.email, deps._client_id(request))
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthUnavailable as error:
        if str(error) == "mail":
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail="Password reset by e-mail is not available yet. Please contact us "
                                       "from your registered address and we will help you.",
                                headers={"X-SD-Reason": "mail_unavailable"})
        raise _unavailable()
    return JSONResponse({"ok": True, "message": CODE_REQUESTED.format(minutes=config.OTP_TTL_SECONDS // 60)},
                        status_code=status.HTTP_202_ACCEPTED, headers=NO_STORE)


@router.post("/api/auth/password/reset", tags=["auth"],
             dependencies=[Depends(deps.rate_limit("password-reset", 20, 600))])
def auth_reset(body: ResetPassword, request: Request):
    try:
        result = accounts.reset_password(body.email, body.code, body.password)
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except passwords.PasswordRejected as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthRejected:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=CODE_REJECTED)
    except accounts.AuthUnavailable:
        raise _unavailable()
    response = JSONResponse({"ok": True}, headers=NO_STORE)
    _set_cookie(response, request, result["token"], result["max_age"])
    return response


@router.post("/api/auth/email/verify", tags=["auth"],
             dependencies=[Depends(deps.rate_limit("email-verify", 20, 600))])
def auth_email_verify(body: CodeOnly, request: Request):
    user = _signed_in(request)
    try:
        accounts.confirm_email(user, body.code)
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthRejected:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=CODE_REJECTED)
    except accounts.AuthUnavailable:
        raise _unavailable()
    return JSONResponse({"ok": True, "verified": True}, headers=NO_STORE)


@router.post("/api/auth/email/resend", tags=["auth"], status_code=status.HTTP_202_ACCEPTED,
             dependencies=[Depends(deps.rate_limit("email-resend", 6, 600))])
def auth_email_resend(request: Request):
    user = _signed_in(request)
    try:
        accounts.send_verification_code(user.get("email"), deps._client_id(request))
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthUnavailable as error:
        if str(error) == "mail":
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail="E-mail is not available yet.", headers={"X-SD-Reason": "mail_unavailable"})
        raise _unavailable()
    return JSONResponse({"ok": True}, status_code=status.HTTP_202_ACCEPTED, headers=NO_STORE)


@router.post("/api/auth/password/change", tags=["auth"],
             dependencies=[Depends(deps.rate_limit("password-change", 10, 600))])
def auth_change_password(body: ChangePassword, request: Request):
    user = _signed_in(request)
    try:
        accounts.change_password(user, request.cookies.get(accounts.COOKIE_NAME) or "",
                                 body.current_password, body.new_password)
    except passwords.PasswordRejected as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except accounts.AuthRejected:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The current password is not correct.")
    except accounts.AuthUnavailable:
        raise _unavailable()
    return JSONResponse({"ok": True}, headers=NO_STORE)


@router.get("/api/account/profile", tags=["auth"])
def account_profile(request: Request):
    user = _signed_in(request)
    info = accounts.account_info(int(user["user_id"]))
    if info is None:
        raise _unavailable()
    return JSONResponse({"email": user.get("email"), "member_since": user.get("created_at"),
                         "email_verified": bool(info.get("email_verified")),
                         "verification_required": config.email_verification_required(),
                         "has_password": bool(info.get("has_password")),
                         "profile": info.get("profile") or {}}, headers=NO_STORE)


@router.post("/api/account/profile", tags=["auth"],
             dependencies=[Depends(deps.rate_limit("profile", 30, 600))])
def account_profile_save(body: Profile, request: Request):
    user = _signed_in(request)
    try:
        accounts.save_profile(int(user["user_id"]), body.model_dump())
    except accounts.AuthUnavailable:
        raise _unavailable()
    return JSONResponse({"ok": True}, headers=NO_STORE)

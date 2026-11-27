"""/auth/* routes: password accounts, email verification, password reset,
sessions, and Google/GitHub/ORCID sign-in and linking.

Responses never reveal whether an email has an account (signup, resend and
forgot-password answer identically either way; failed sign-ins say only
"invalid email or password").
"""

import os
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, EmailStr, Field

import mailer
from accounts import (
    AccountError,
    authenticate,
    find_by_email,
    issue_token,
    oauth_login,
    reset_password,
    signup,
    unlink,
    user_view,
    verify_email,
)
from db import SessionLocal
from models import User
from oauth_providers import enabled_providers, fetch_identity, redirect_to_provider
from security import (
    SESSION_COOKIE,
    Principal,
    check_login_throttle,
    clear_auth_cookies,
    clear_login_failures,
    create_session,
    delete_session,
    get_principal,
    get_session,
    record_login_failure,
    require_user,
    set_auth_cookies,
)


def frontend_url() -> str:
    return os.environ.get("FRONTEND_URL", "http://localhost:3000").rstrip("/")


def public_api_url() -> str:
    return os.environ.get("PUBLIC_API_URL", "http://localhost:8000").rstrip("/")


def require_json(request: Request) -> None:
    """JSON-only bodies: a cross-site HTML form can't send application/json
    without a CORS preflight, which closes off login/signup CSRF."""
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(415, "send a JSON body (Content-Type: application/json)")


router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(require_json)])
oauth_router = APIRouter(prefix="/auth", tags=["auth"])  # GET redirects and session-protected calls


def _error(e: AccountError) -> HTTPException:
    return HTTPException(e.status, e.message)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _signed_in(user: User, body: dict, status: int = 200) -> JSONResponse:
    """The CSRF token is also returned in the body: when the website and the API
    are on different subdomains, the site's scripts can't read the API's cookie."""
    token, csrf = create_session(user.id)
    response = JSONResponse({**body, "csrf_token": csrf}, status_code=status)
    set_auth_cookies(response, token, csrf)
    return response


# ---------- password accounts ----------

class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    name: str | None = Field(default=None, max_length=200)


CHECK_EMAIL = {"status": "check_email", "message": "If this address can be used, a verification email has been sent."}


@router.post("/signup", status_code=201)
def auth_signup(req: SignupRequest) -> dict:
    with SessionLocal() as db:
        try:
            user, created = signup(db, req.email, req.password, req.name)
        except AccountError as e:
            raise _error(e)
        if created or not user.email_verified:
            token = issue_token(db, user.id, "verify")
            mailer.send_email(user.email, "Verify your email",
                              f"Confirm your email address to finish creating your account:\n\n"
                              f"{frontend_url()}/verify-email?token={token}\n\nThe link expires in 24 hours.")
        else:
            mailer.send_email(user.email, "Someone tried to create an account with your email",
                              "Somebody (maybe you) tried to sign up with this address, but it already has an account.\n\n"
                              f"Sign in: {frontend_url()}/login\nForgot your password? {frontend_url()}/forgot-password")
    return CHECK_EMAIL


class TokenRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@router.post("/verify-email")
def auth_verify_email(req: TokenRequest) -> JSONResponse:
    """Verifies the address and signs the user in (the link proves inbox ownership)."""
    with SessionLocal() as db:
        try:
            user = verify_email(db, req.token)
        except AccountError as e:
            raise _error(e)
        return _signed_in(user, {"user": user_view(db, user)})


class EmailRequest(BaseModel):
    email: EmailStr


@router.post("/verify-email/resend")
def auth_resend_verification(req: EmailRequest) -> dict:
    with SessionLocal() as db:
        user = find_by_email(db, req.email)
        if user is not None and not user.email_verified and user.is_active:
            token = issue_token(db, user.id, "verify")
            mailer.send_email(user.email, "Verify your email",
                              f"Confirm your email address:\n\n{frontend_url()}/verify-email?token={token}\n\n"
                              "The link expires in 24 hours.")
    return CHECK_EMAIL


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def auth_login(req: LoginRequest, request: Request) -> JSONResponse:
    ip = _client_ip(request)
    check_login_throttle(req.email, ip)
    with SessionLocal() as db:
        user = authenticate(db, req.email, req.password)
        if user is None:
            record_login_failure(req.email, ip)
            raise HTTPException(401, "invalid email or password")
        if not user.email_verified:
            # Only reachable with the correct password, so this reveals nothing new.
            raise HTTPException(403, "verify your email first (check your inbox, or request a new link)")
        clear_login_failures(req.email)
        return _signed_in(user, {"user": user_view(db, user)})


@router.post("/password/forgot")
def auth_forgot_password(req: EmailRequest) -> dict:
    with SessionLocal() as db:
        user = find_by_email(db, req.email)
        if user is not None and user.is_active:
            token = issue_token(db, user.id, "reset")
            mailer.send_email(user.email, "Reset your password",
                              f"Choose a new password:\n\n{frontend_url()}/reset-password?token={token}\n\n"
                              "The link expires in 1 hour. If you didn't ask for this, ignore this email.")
    return {"status": "check_email", "message": "If the address has an account, a reset link has been sent."}


class ResetRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=1, max_length=200)


@router.post("/password/reset")
def auth_reset_password(req: ResetRequest) -> dict:
    """Sets the new password and signs out every existing session; sign in again afterwards."""
    with SessionLocal() as db:
        try:
            reset_password(db, req.token, req.password)
        except AccountError as e:
            raise _error(e)
    return {"status": "password_changed"}


# ---------- session ----------

@oauth_router.get("/me")
def auth_me(request: Request, principal: Principal = Depends(require_user)) -> dict:
    session = get_session(request.cookies.get(SESSION_COOKIE))
    with SessionLocal() as db:
        return {"user": user_view(db, db.get(User, principal.user_id)), "csrf_token": session["csrf"] if session else None}


@router.post("/logout")
def auth_logout(request: Request, principal: Principal = Depends(require_user)) -> Response:
    delete_session(request.cookies.get(SESSION_COOKIE))
    response = JSONResponse({"status": "signed_out"})
    clear_auth_cookies(response)
    return response


class DeleteAccountRequest(BaseModel):
    confirm: str = Field(max_length=50)                     # must be "delete my account"
    password: str | None = Field(default=None, max_length=200)  # required if the account has one


@router.post("/account/delete")
def auth_delete_account(req: DeleteAccountRequest, request: Request, principal: Principal = Depends(require_user)) -> Response:
    """Permanently deletes the account and everything it owns: searches, uploaded
    PDFs, downloads (files included), access-request drafts, sign-in methods and
    all sessions. Asks for the password again (if the account has one) so a
    borrowed, signed-in browser can't do it."""
    from data_deletion import delete_account
    from security import verify_password

    if req.confirm.strip().lower() != "delete my account":
        raise HTTPException(400, 'type "delete my account" to confirm')
    with SessionLocal() as db:
        user = db.get(User, principal.user_id)
        if user.password_hash is not None and not verify_password(user.password_hash, req.password or ""):
            raise HTTPException(403, "password is incorrect")
        delete_account(db, user.id)
    response = JSONResponse({"status": "account_deleted"})
    clear_auth_cookies(response)
    return response


# ---------- OAuth ----------

@oauth_router.get("/providers")
def auth_providers() -> dict:
    """Which sign-in buttons the frontend should show."""
    return {"password": True, "oauth": enabled_providers()}


def _check_provider(provider: str) -> None:
    if provider not in enabled_providers():
        raise HTTPException(404, f"sign-in with {provider} is not configured")


@oauth_router.get("/oauth/{provider}/start")
async def oauth_start(provider: str, request: Request, mode: str = "login"):
    _check_provider(provider)
    if mode == "link":
        if not request.session.get("oauth_link_uid"):
            raise HTTPException(400, "start linking from your account settings")
    else:
        mode = "login"
        request.session.pop("oauth_link_uid", None)
    request.session["oauth_mode"] = mode
    return await redirect_to_provider(provider, request, f"{public_api_url()}/auth/oauth/{provider}/callback")


@oauth_router.post("/oauth/{provider}/link")
def oauth_link(provider: str, request: Request, principal: Principal = Depends(require_user)) -> dict:
    """Step 1 of linking a provider to the signed-in account. CSRF-protected,
    so another site can't start a link on the user's behalf."""
    _check_provider(provider)
    request.session["oauth_link_uid"] = principal.user_id
    return {"start": f"/auth/oauth/{provider}/start?mode=link"}


@oauth_router.get("/oauth/{provider}/callback")
async def oauth_callback(provider: str, request: Request):
    _check_provider(provider)
    mode = request.session.pop("oauth_mode", "login")
    link_uid = request.session.pop("oauth_link_uid", None) if mode == "link" else None
    front = frontend_url()
    try:
        identity = await fetch_identity(provider, request)
    except Exception as e:
        print(f"[auth] {provider} sign-in failed: {type(e).__name__}: {e}")
        return RedirectResponse(f"{front}/login?error=oauth_failed", status_code=303)

    if link_uid is not None:
        try:
            current = get_session(request.cookies.get(SESSION_COOKIE))
        except Exception:
            current = None
        if not current or current["uid"] != link_uid:
            return RedirectResponse(f"{front}/login?error=session_expired", status_code=303)

    with SessionLocal() as db:
        try:
            user = oauth_login(db, identity, link_user_id=link_uid)
        except AccountError as e:
            return RedirectResponse(f"{front}/login?error={quote(e.code)}", status_code=303)

    if link_uid is not None:
        return RedirectResponse(f"{front}/settings?linked={quote(provider)}", status_code=303)
    token, csrf = create_session(user.id)
    response = RedirectResponse(f"{front}/", status_code=303)
    set_auth_cookies(response, token, csrf)
    return response


@oauth_router.delete("/oauth/{provider}")
def oauth_unlink(provider: str, principal: Principal = Depends(require_user)) -> dict:
    with SessionLocal() as db:
        try:
            unlink(db, principal.user_id, provider)
        except AccountError as e:
            raise _error(e)
        return {"user": user_view(db, db.get(User, principal.user_id))}

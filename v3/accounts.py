"""Account logic, independent of HTTP: signup, email tokens, password sign-in
and reset, and sign-in/linking through OAuth providers."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import EmailToken, OAuthAccount, User
from security import hash_password, needs_rehash, new_token, revoke_all_sessions, token_hash, verify_password

VERIFY_TTL = timedelta(hours=24)
RESET_TTL = timedelta(hours=1)
MIN_PASSWORD = 10
MAX_PASSWORD = 128


class AccountError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Identity:
    """What an OAuth provider told us about the person signing in."""

    provider: str
    subject: str
    email: str | None
    email_verified: bool
    name: str | None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_password(password: str, email: str | None = None) -> None:
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise AccountError(400, "weak_password", f"password must be {MIN_PASSWORD}-{MAX_PASSWORD} characters")
    if email and password.strip().lower() == normalize_email(email):
        raise AccountError(400, "weak_password", "password must not be your email address")


def find_by_email(db: Session, email: str) -> User | None:
    return db.execute(select(User).where(User.email == normalize_email(email))).scalar_one_or_none()


# ---------- signup and email tokens ----------

def signup(db: Session, email: str, password: str, name: str | None) -> tuple[User, bool]:
    """Returns (user, created). For an existing email returns that user and
    created=False; the caller must answer exactly as for a new signup so the
    response doesn't reveal which emails have accounts."""
    validate_password(password, email)
    existing = find_by_email(db, email)
    if existing is not None:
        return existing, False
    user = User(email=normalize_email(email), email_verified=False, password_hash=hash_password(password),
                name=(name or "").strip()[:200] or None)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # concurrent signup with the same email
        db.rollback()
        return find_by_email(db, email), False
    return user, True


def issue_token(db: Session, user_id: int, purpose: str) -> str:
    raw = new_token()
    ttl = VERIFY_TTL if purpose == "verify" else RESET_TTL
    db.add(EmailToken(user_id=user_id, purpose=purpose, token_hash=token_hash(raw), expires_at=_now() + ttl))
    db.commit()
    return raw


def consume_token(db: Session, raw: str, purpose: str) -> User | None:
    """Atomically marks the token used; a token works once, before it expires."""
    row = db.execute(
        update(EmailToken)
        .where(EmailToken.token_hash == token_hash(raw), EmailToken.purpose == purpose,
               EmailToken.used_at.is_(None), EmailToken.expires_at > _now())
        .values(used_at=_now())
        .returning(EmailToken.user_id)
    ).first()
    db.commit()
    return db.get(User, row.user_id) if row else None


def verify_email(db: Session, raw: str) -> User:
    user = consume_token(db, raw, "verify")
    if user is None:
        raise AccountError(400, "invalid_token", "this verification link is invalid, expired or already used")
    user.email_verified = True
    db.commit()
    return user


# ---------- password sign-in and reset ----------

def authenticate(db: Session, email: str, password: str) -> User | None:
    user = find_by_email(db, email)
    ok = verify_password(user.password_hash if user else None, password)
    if not ok or user is None or not user.is_active:
        return None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = _now()
    db.commit()
    return user


def _token_owner(db: Session, raw: str, purpose: str) -> User | None:
    """Look a token up without using it."""
    row = db.execute(
        select(EmailToken.user_id).where(EmailToken.token_hash == token_hash(raw), EmailToken.purpose == purpose,
                                         EmailToken.used_at.is_(None), EmailToken.expires_at > _now())
    ).first()
    return db.get(User, row.user_id) if row else None


def reset_password(db: Session, raw: str, new_password: str) -> User:
    invalid = AccountError(400, "invalid_token", "this reset link is invalid, expired or already used")
    owner = _token_owner(db, raw, "reset")
    if owner is None:
        raise invalid
    validate_password(new_password, owner.email)  # before consuming: a weak choice must not burn the link
    user = consume_token(db, raw, "reset")
    if user is None:  # used concurrently
        raise invalid
    user.password_hash = hash_password(new_password)
    user.email_verified = True  # the reset link proved they own the inbox
    db.commit()
    revoke_all_sessions(user.id)  # sign out everywhere: the old password may be compromised
    return user


# ---------- OAuth ----------

def oauth_login(db: Session, identity: Identity, link_user_id: int | None = None) -> User:
    """Sign in (or create an account) with a provider identity, or link the
    identity to the signed-in user when link_user_id is given.

    Accounts are merged automatically only on an email the provider says is
    verified. If that email belongs to an account whose own email was never
    verified, its password is removed and its sessions revoked: otherwise
    someone could pre-register the victim's address with a password they
    know and wait for the victim to sign in with Google (pre-account takeover).
    """
    existing = db.execute(
        select(OAuthAccount).where(OAuthAccount.provider == identity.provider, OAuthAccount.subject == identity.subject)
    ).scalar_one_or_none()

    if existing is not None:
        if link_user_id is not None and existing.user_id != link_user_id:
            raise AccountError(409, "already_linked", f"this {identity.provider} account is already linked to another user")
        user = db.get(User, existing.user_id)
    elif link_user_id is not None:
        user = db.get(User, link_user_id)
        if user is None:
            raise AccountError(401, "not_signed_in", "sign in again to link an account")
    else:
        verified_email = normalize_email(identity.email) if identity.email and identity.email_verified else None
        user = find_by_email(db, verified_email) if verified_email else None
        if user is not None and not user.email_verified:
            user.password_hash = None
            user.email_verified = True
            revoke_all_sessions(user.id)
        if user is None:
            user = User(email=verified_email, email_verified=verified_email is not None,
                        name=(identity.name or "")[:200] or None)
            db.add(user)
            db.flush()

    if existing is None:
        db.add(OAuthAccount(user_id=user.id, provider=identity.provider, subject=identity.subject,
                            email=normalize_email(identity.email) if identity.email else None))
    if not user.is_active:
        db.rollback()
        raise AccountError(403, "disabled", "this account is disabled")
    if not user.name and identity.name:
        user.name = identity.name[:200]
    user.last_login_at = _now()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AccountError(409, "conflict", "the account changed while signing in; try again")
    return user


def unlink(db: Session, user_id: int, provider: str) -> None:
    user = db.get(User, user_id)
    accounts = db.execute(select(OAuthAccount).where(OAuthAccount.user_id == user_id)).scalars().all()
    target = next((a for a in accounts if a.provider == provider), None)
    if target is None:
        raise AccountError(404, "not_linked", f"{provider} is not linked to this account")
    if user.password_hash is None and len(accounts) == 1:
        raise AccountError(409, "last_method", "this is your only way to sign in; set a password or link another provider first")
    db.delete(target)
    db.commit()


def user_view(db: Session, user: User) -> dict:
    providers = db.execute(select(OAuthAccount.provider).where(OAuthAccount.user_id == user.id)).scalars().all()
    return {
        "id": user.id,
        "email": user.email,
        "email_verified": user.email_verified,
        "name": user.name,
        "has_password": user.password_hash is not None,
        "providers": sorted(providers),
    }

"""Google, GitHub and ORCID sign-in through Authlib.

A provider is enabled only when its client id and secret are set in the
environment. Each provider's answer is normalised to an accounts.Identity.
"""

import os

from authlib.integrations.starlette_client import OAuth
from starlette.requests import Request

from accounts import Identity

oauth = OAuth()
_enabled: list[str] = []


def _register() -> None:
    env = os.environ.get
    if env("GOOGLE_CLIENT_ID") and env("GOOGLE_CLIENT_SECRET"):
        oauth.register(
            name="google",
            client_id=env("GOOGLE_CLIENT_ID"),
            client_secret=env("GOOGLE_CLIENT_SECRET"),
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )
        _enabled.append("google")
    if env("GITHUB_CLIENT_ID") and env("GITHUB_CLIENT_SECRET"):
        oauth.register(
            name="github",
            client_id=env("GITHUB_CLIENT_ID"),
            client_secret=env("GITHUB_CLIENT_SECRET"),
            access_token_url="https://github.com/login/oauth/access_token",
            authorize_url="https://github.com/login/oauth/authorize",
            api_base_url="https://api.github.com/",
            client_kwargs={"scope": "read:user user:email"},
        )
        _enabled.append("github")
    if env("ORCID_CLIENT_ID") and env("ORCID_CLIENT_SECRET"):
        base = "https://sandbox.orcid.org" if env("ORCID_SANDBOX", "false").lower() == "true" else "https://orcid.org"
        oauth.register(
            name="orcid",
            client_id=env("ORCID_CLIENT_ID"),
            client_secret=env("ORCID_CLIENT_SECRET"),
            server_metadata_url=f"{base}/.well-known/openid-configuration",
            client_kwargs={"scope": "openid"},
        )
        _enabled.append("orcid")


_register()


def enabled_providers() -> list[str]:
    return list(_enabled)


async def redirect_to_provider(provider: str, request: Request, redirect_uri: str):
    return await oauth.create_client(provider).authorize_redirect(request, redirect_uri)


async def fetch_identity(provider: str, request: Request) -> Identity:
    """Completes the OAuth exchange (Authlib checks the state parameter, and for
    OpenID Connect the ID token's signature and nonce) and returns who it is."""
    client = oauth.create_client(provider)
    token = await client.authorize_access_token(request)

    if provider == "google":
        info = token.get("userinfo") or {}
        return Identity("google", str(info["sub"]), info.get("email"), bool(info.get("email_verified")), info.get("name"))

    if provider == "orcid":
        info = token.get("userinfo") or {}
        subject = info.get("sub") or token.get("orcid")
        name = info.get("name") or " ".join(filter(None, [info.get("given_name"), info.get("family_name")])) or token.get("name")
        return Identity("orcid", str(subject), None, False, name)  # ORCID does not share emails by default

    if provider == "github":
        profile = (await client.get("user", token=token)).json()
        emails = (await client.get("user/emails", token=token)).json()
        primary = next((e for e in emails if isinstance(e, dict) and e.get("primary") and e.get("verified")), None)
        return Identity("github", str(profile["id"]), primary["email"] if primary else None, primary is not None,
                        profile.get("name") or profile.get("login"))

    raise ValueError(f"unknown provider {provider!r}")

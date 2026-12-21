from functools import lru_cache

import jwt
from fastapi import Depends, Header, HTTPException, Request
from jwt import PyJWKClient, PyJWKClientError

from app.core.config import settings


class Principal:
    def __init__(self, subject: str, email: str | None = None):
        self.subject = subject
        self.email = email


@lru_cache(maxsize=4)
def _get_jwk_client(tenant_id: str) -> PyJWKClient:
    jwks_uri = f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys"
    return PyJWKClient(jwks_uri)


@lru_cache(maxsize=1)
def _get_google_jwk_client() -> PyJWKClient:
    return PyJWKClient("https://www.googleapis.com/oauth2/v3/certs")


def _validate_entra_token(token: str) -> Principal:
    if not settings.azure_tenant_id or not settings.azure_api_client_id:
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured. Set AZURE_TENANT_ID and AZURE_API_CLIENT_ID.",
        )

    try:
        signing_key = _get_jwk_client(settings.azure_tenant_id).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.azure_api_client_id,
            issuer=f"https://login.microsoftonline.com/{settings.azure_tenant_id}/v2.0",
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from exc

    subject = claims.get("oid") or claims.get("sub")
    if not subject:
        raise HTTPException(status_code=401, detail="Token has no subject")
    return Principal(subject=subject, email=claims.get("preferred_username") or claims.get("email"))


def _validate_google_token(token: str) -> Principal:
    if not settings.google_client_id:
        raise HTTPException(
            status_code=503,
            detail="Google sign-in is not configured. Set GOOGLE_CLIENT_ID.",
        )

    try:
        signing_key = _get_google_jwk_client().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.google_client_id,
            issuer=["https://accounts.google.com", "accounts.google.com"],
        )
    except (jwt.PyJWTError, PyJWKClientError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired Google access token") from exc

    subject = claims.get("sub")
    if not subject or claims.get("email_verified") is not True:
        raise HTTPException(status_code=401, detail="Google account must have a verified email")
    return Principal(subject=f"google:{subject}", email=claims.get("email"))


def _validate_bearer_token(token: str) -> Principal:
    try:
        unverified_claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid access token") from exc

    issuer = unverified_claims.get("iss")
    if issuer in {"https://accounts.google.com", "accounts.google.com"}:
        return _validate_google_token(token)
    return _validate_entra_token(token)


async def require_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    easy_auth_user: str | None = Header(default=None, alias="X-MS-CLIENT-PRINCIPAL-ID"),
) -> Principal:
    if not settings.auth_required:
        return Principal(subject="local-development")

    if easy_auth_user:
        return Principal(subject=easy_auth_user)

    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            return _validate_bearer_token(token)

    raise HTTPException(
        status_code=401,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )

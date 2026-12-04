"""Verify Firebase ID tokens without the Admin SDK.

Follows Firebase's documented checks for third-party JWT libraries: RS256
signature by a current Google securetoken key, ``aud`` = project ID,
``iss`` = https://securetoken.google.com/<project>, unexpired, non-empty ``sub``.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import jwt
from fastapi import Header, HTTPException

from app.core.config import settings

JWKS_URL = (
    "https://www.googleapis.com/service_accounts/v1/jwk/"
    "securetoken@system.gserviceaccount.com"
)
_jwks_client: jwt.PyJWKClient | None = None


@dataclass(frozen=True)
class AuthUser:
    uid: str
    email: str | None = None
    email_verified: bool = False
    sign_in_provider: str | None = None


class InvalidToken(Exception):
    pass


def _signing_key(token: str):
    global _jwks_client
    if _jwks_client is None:
        # Keys are cached in-process and refreshed when an unknown kid appears.
        _jwks_client = jwt.PyJWKClient(JWKS_URL, cache_keys=True, lifespan=3600)
    return _jwks_client.get_signing_key_from_jwt(token).key


def verify_id_token(token: str, project_id: str, key=None) -> AuthUser:
    try:
        if key is None:
            key = _signing_key(token)
    except jwt.PyJWKClientConnectionError:
        raise  # Google's key endpoint is unreachable: not the user's fault
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=project_id,
            issuer=f"https://securetoken.google.com/{project_id}",
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
    uid = claims.get("sub")
    if not isinstance(uid, str) or not uid or len(uid) > 128:
        raise InvalidToken("Token has no valid subject")
    auth_time = claims.get("auth_time")
    if isinstance(auth_time, (int, float)) and auth_time > time.time() + 30:
        raise InvalidToken("Token auth_time is in the future")
    firebase = claims.get("firebase") or {}
    return AuthUser(
        uid=uid,
        email=claims.get("email"),
        email_verified=bool(claims.get("email_verified")),
        sign_in_provider=firebase.get("sign_in_provider"),
    )


async def current_user(authorization: str | None = Header(default=None)) -> AuthUser:
    """FastAPI dependency: the verified Firebase user, or 401."""
    project_id = settings.firebase_project_id
    if not project_id:
        raise HTTPException(
            status_code=503, detail="Authentication is not configured on the server"
        )
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="Sign in to continue",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return await asyncio.to_thread(verify_id_token, token.strip(), project_id)
    except InvalidToken as exc:
        raise HTTPException(
            status_code=401,
            detail="Your session has expired. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.PyJWKClientConnectionError as exc:
        raise HTTPException(
            status_code=503, detail="Could not verify sign-in right now. Try again."
        ) from exc

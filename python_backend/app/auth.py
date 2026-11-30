"""Shared-secret authentication for the engine.

The engine is the service that actually approves live orders. Until now
anything that could open a TCP connection to it could call
`POST /approvals/{id}/approve`, and the Node BFF -- which exists to hold auth --
held none.

This is a shared secret between the BFF and the engine, not a user identity.
The engine has no users: it has exactly one caller, and the question it needs
answered is "are you the BFF?". User identity lives one layer up, in the BFF.

Fails closed. An unset `ENGINE_SHARED_SECRET` refuses every guarded request
rather than waving them through, because "auth is off because nobody configured
it" is precisely how this gap survived six phases.
"""
import hmac
import logging
import os

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

HEADER = 'X-Engine-Secret'

# Open paths. `/health` must answer without a secret or it cannot report that
# the secret is missing, and a monitor that needs credentials to say "I am down"
# is not a monitor. The docs routes are the API's shape, not its data; they are
# left open so a misconfigured secret is diagnosable from a browser.
EXEMPT_PATHS = frozenset({'/', '/health', '/docs', '/redoc', '/openapi.json'})


def configured_secret() -> str:
    """Read per request, not once at import, so tests and deployments can
    change it without rebuilding the app."""
    return os.getenv('ENGINE_SHARED_SECRET', '')


def secret_is_configured() -> bool:
    return bool(configured_secret())


async def engine_auth_middleware(request: Request, call_next):
    if request.url.path in EXEMPT_PATHS:
        return await call_next(request)

    # CORS preflight carries no custom headers by definition, so demanding one
    # here would fail every browser request before the real call is made.
    if request.method == 'OPTIONS':
        return await call_next(request)

    expected = configured_secret()
    if not expected:
        logger.error(
            'ENGINE_SHARED_SECRET is not set; refusing %s %s',
            request.method, request.url.path,
        )
        return JSONResponse(
            status_code=503,
            content={
                'detail': 'ENGINE_SHARED_SECRET is not configured. The engine '
                          'refuses requests rather than running unauthenticated.'
            },
        )

    presented = request.headers.get(HEADER, '')
    # compare_digest, not ==, so a wrong secret takes the same time to reject
    # whatever its first byte is.
    if not presented or not hmac.compare_digest(presented, expected):
        return JSONResponse(
            status_code=401,
            content={'detail': 'Missing or invalid engine credentials.'},
        )

    return await call_next(request)

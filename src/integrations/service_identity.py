"""The access token of this service's own identity (spec 015, FR-016; research R9).

The only credentials of this service: an Auth0 machine-to-machine client, used to tell the users API the
account access of each organization and to list the organizations of the clinics API in the periodic
recalculation. Every operation of a person keeps forwarding that person's own token, untouched; no token
is ever verified here (Principle VIII; the deviation is justified in the plan, C1).

The same idea as `M2mTokenProvider` of mailySoft-clinicas (`src/security/m2m_token.py`): a token obtained
here is kept in memory until shortly before it expires, downloaded again only then, and simultaneous
callers share one request instead of each asking Auth0 on its own. Neither the token nor the secret is
ever stored, logged or returned.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from src.integrations.errors import ServiceIdentityUnavailable

logger = logging.getLogger(__name__)

TOKEN_PATH = "/oauth/token"
# Refreshed a minute before it really expires, so a token handed out is never stale mid-call.
EXPIRY_MARGIN_SECONDS = 60


class ServiceTokenProvider:
    """A client_credentials access token for one audience, cached until shortly before it expires."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        domain: str,
        client_id: str,
        client_secret: str,
        audience: str,
        timeout_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http_client
        self._domain = domain
        self._client_id = client_id
        self._client_secret = client_secret
        self._audience = audience
        self._timeout = timeout_seconds
        self._clock = clock
        self._token: str | None = None
        self._expires_at: float | None = None
        self._lock = asyncio.Lock()

    def __repr__(self) -> str:  # never the secret nor the token
        return f"ServiceTokenProvider(domain={self._domain!r}, audience={self._audience!r})"

    async def get_token(self) -> str:
        """A valid access token; `ServiceIdentityUnavailable` if Auth0 does not give one."""
        if self._is_usable():
            return self._token  # type: ignore[return-value]
        async with self._lock:
            if self._is_usable():
                return self._token  # type: ignore[return-value]
            return await self._refresh()

    def forget(self) -> None:
        """Drop the cached token (the users API refused it): the next call asks Auth0 again."""
        self._token = None
        self._expires_at = None

    def _is_usable(self) -> bool:
        return (
            self._token is not None
            and self._expires_at is not None
            and self._clock() < self._expires_at
        )

    async def _refresh(self) -> str:
        body = {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "audience": self._audience,
        }
        try:
            # The time limit covers the whole call; `httpx` only limits each phase separately.
            async with asyncio.timeout(self._timeout):
                response = await self._http.post(
                    f"https://{self._domain}{TOKEN_PATH}",
                    json=body,
                    headers={"Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            # Only the kind of failure is logged: never the secret, the token or the body.
            logger.warning("Could not get the token of the service identity (%s)", type(error).__name__)
            raise ServiceIdentityUnavailable() from None
        if response.status_code != 200:
            logger.warning("Auth0 answered %s to the token request of the service identity", response.status_code)
            raise ServiceIdentityUnavailable()
        try:
            data: Any = response.json()
            token, expires_in = data["access_token"], data["expires_in"]
            if (
                not isinstance(token, str)
                or not token
                or isinstance(expires_in, bool)
                or not isinstance(expires_in, int | float)
            ):
                raise ValueError("unexpected body")
        except (ValueError, KeyError, TypeError):
            logger.error("Auth0 answered the token of the service identity with an unexpected body")
            raise ServiceIdentityUnavailable() from None
        self._token = token
        self._expires_at = self._clock() + max(expires_in - EXPIRY_MARGIN_SECONDS, 0)
        return token

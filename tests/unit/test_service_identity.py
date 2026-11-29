"""The token of the service identity (spec 015, research R9): client credentials of Auth0, cached.

The network is an in-memory transport: no test talks to Auth0.
"""

import asyncio
import json
import logging

import httpx
import pytest

from src.config import ServiceIdentity, ServiceIdentitySettings, service_identity_from
from src.integrations.errors import ServiceIdentityUnavailable
from src.integrations.service_identity import EXPIRY_MARGIN_SECONDS, ServiceTokenProvider

SECRET = "SECRETO-DEL-CLIENTE-M2M"
DOMAIN = "dev-maily.us.auth0.com"


class Auth0:
    """A fake token endpoint: answers what the test says and counts the requests."""

    def __init__(self, status: int = 200, body: object | None = None) -> None:
        self.status = status
        self.body = body if body is not None else {"access_token": "token-1", "expires_in": 3600, "token_type": "Bearer"}
        self.requests: list[httpx.Request] = []
        self.fail = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            raise httpx.ConnectError("down", request=request)
        if isinstance(self.body, bytes):
            return httpx.Response(self.status, content=self.body)
        return httpx.Response(self.status, json=self.body)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def provider(auth0: Auth0, clock: Clock | None = None) -> tuple[ServiceTokenProvider, httpx.AsyncClient]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(auth0.handler))
    return (
        ServiceTokenProvider(
            http,
            domain=DOMAIN,
            client_id="client-id",
            client_secret=SECRET,
            audience="https://api.mailysoft.test",
            timeout_seconds=5.0,
            clock=clock or Clock(),
        ),
        http,
    )


async def test_it_asks_auth0_with_client_credentials_and_returns_the_token():
    auth0 = Auth0()
    tokens, http = provider(auth0)
    async with http:
        token = await tokens.get_token()

    assert token == "token-1"
    [request] = auth0.requests
    assert str(request.url) == f"https://{DOMAIN}/oauth/token"
    assert json.loads(request.content) == {
        "grant_type": "client_credentials",
        "client_id": "client-id",
        "client_secret": SECRET,
        "audience": "https://api.mailysoft.test",
    }


async def test_the_token_is_kept_until_shortly_before_it_expires():
    auth0, clock = Auth0(), Clock()
    tokens, http = provider(auth0, clock)
    async with http:
        await tokens.get_token()
        clock.now += 3600 - EXPIRY_MARGIN_SECONDS - 1
        await tokens.get_token()
        assert len(auth0.requests) == 1
        clock.now += 2
        await tokens.get_token()

    assert len(auth0.requests) == 2


async def test_simultaneous_callers_share_one_request():
    auth0 = Auth0()
    tokens, http = provider(auth0)
    async with http:
        results = await asyncio.gather(*(tokens.get_token() for _ in range(10)))

    assert set(results) == {"token-1"}
    assert len(auth0.requests) == 1


async def test_forget_makes_the_next_call_ask_again():
    auth0 = Auth0()
    tokens, http = provider(auth0)
    async with http:
        await tokens.get_token()
        tokens.forget()
        await tokens.get_token()

    assert len(auth0.requests) == 2


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (401, {"error": "access_denied"}),
        (500, {"error": "server"}),
        (200, {"expires_in": 3600}),
        (200, {"access_token": "", "expires_in": 3600}),
        (200, {"access_token": "t", "expires_in": "3600"}),
        (200, {"access_token": "t", "expires_in": True}),
        (200, b"not json"),
        (200, ["access_token"]),
    ],
)
async def test_anything_but_a_token_is_unavailable(status, body, caplog):
    caplog.set_level(logging.DEBUG)
    tokens, http = provider(Auth0(status, body))
    async with http:
        with pytest.raises(ServiceIdentityUnavailable):
            await tokens.get_token()

    assert SECRET not in caplog.text


async def test_a_network_failure_is_unavailable_and_never_logs_the_secret(caplog):
    caplog.set_level(logging.DEBUG)
    auth0 = Auth0()
    auth0.fail = True
    tokens, http = provider(auth0)
    async with http:
        with pytest.raises(ServiceIdentityUnavailable):
            await tokens.get_token()

    assert SECRET not in caplog.text
    assert SECRET not in repr(tokens)


def test_the_identity_never_shows_its_secret():
    identity = ServiceIdentity("dev.auth0.com", "aud", "id", SECRET)

    assert SECRET not in repr(identity)


def test_without_any_variable_there_is_no_service_identity(monkeypatch):
    assert service_identity_from(ServiceIdentitySettings()) is None


def test_with_the_four_variables_there_is_a_service_identity(monkeypatch):
    monkeypatch.setenv("AUTH0_DOMAIN", "DEV-Maily.us.auth0.com")
    monkeypatch.setenv("AUTH0_AUDIENCE", "https://api.mailysoft.test")
    monkeypatch.setenv("AUTH0_M2M_CLIENT_ID", "client-id")
    monkeypatch.setenv("AUTH0_M2M_CLIENT_SECRET", SECRET)

    identity = service_identity_from(ServiceIdentitySettings())

    assert identity == ServiceIdentity("dev-maily.us.auth0.com", "https://api.mailysoft.test", "client-id", SECRET, 5.0)

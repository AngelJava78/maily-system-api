"""The two calls that spec 015 adds to the clients of other APIs, against their simulations.

`UsersApiClient.put_account_access` (the contract agreed with spec 025 of the users API) and
`ClinicsApiClient.list_organization_ids` (the listing of organizations of the clinics API for a System
role). The real client code runs; only the network is an in-memory transport.
"""

import asyncio
import json
import logging
import uuid

import httpx
import pytest

from src.integrations.clinics_api import ClinicsApiClient
from src.integrations.errors import AccountAccessNotAccepted, ClinicsApiUnavailable, UsersApiUnavailable
from src.integrations.users_api import UsersApiClient
from tests.account_support import at
from tests.helpers import CLINICS_BASE_URL, USERS_BASE_URL

SERVICE_TOKEN = "SERVICE-TOKEN-015"
TENANT = uuid.UUID("0f4e2b9a-6d1c-4f7e-9a3b-5c8d7e6f1a2b")
ACCESS = {
    "read_only_from": at("2026-12-01T18:00:00Z"),
    "blocked_from": at("2027-01-01T18:00:00Z"),
    "reason": "non_payment",
    "computed_at": at("2026-11-20T10:00:00Z"),
}


async def register_service(users_stub: httpx.AsyncClient, permissions=("account_access:update",)) -> None:
    response = await users_stub.post(
        "/__test__/tokens", json={"token": SERVICE_TOKEN, "permissions": list(permissions)}
    )
    assert response.status_code == 200


async def users_fault(users_stub: httpx.AsyncClient, mode: str, delay: float = 30) -> None:
    response = await users_stub.post(
        "/__test__/faults", json={"mode": mode, "operation": "account_access", "delay_seconds": delay}
    )
    assert response.status_code == 200


# --- the users API: PUT /api/v1/tenants/{tenant_id}/account-access ---


async def test_the_account_access_is_registered_with_the_agreed_body(users_api_client, users_stub):
    await register_service(users_stub)

    await users_api_client.put_account_access(SERVICE_TOKEN, TENANT, **ACCESS)

    registered = (await users_stub.get("/__test__/account-access")).json()
    assert registered == {
        str(TENANT): {
            "read_only_from": "2026-12-01T18:00:00Z",
            "blocked_from": "2027-01-01T18:00:00Z",
            "reason": "non_payment",
            "computed_at": "2026-11-20T10:00:00Z",
        }
    }
    [call] = [c for c in (await users_stub.get("/__test__/calls")).json() if "account-access" in c["path"]]
    assert call["authorization"] == f"Bearer {SERVICE_TOKEN}"
    assert call["path"] == f"/api/v1/tenants/{TENANT}/account-access"


async def test_an_older_computation_is_confirmed_too_but_the_newer_one_is_kept(users_api_client, users_stub):
    await register_service(users_stub)
    newer = {**ACCESS, "reason": "cancelled", "blocked_from": ACCESS["read_only_from"], "computed_at": at("2026-11-21T10:00:00Z")}
    await users_api_client.put_account_access(SERVICE_TOKEN, TENANT, **newer)

    await users_api_client.put_account_access(SERVICE_TOKEN, TENANT, **ACCESS)  # 204 all the same

    assert (await users_stub.get("/__test__/account-access")).json()[str(TENANT)]["reason"] == "cancelled"


@pytest.mark.parametrize("permissions", [(), ("subscription_periods:write",)])
async def test_a_service_identity_without_the_permission_is_a_configuration_error(
    users_api_client, users_stub, permissions, caplog
):
    await register_service(users_stub, permissions)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(AccountAccessNotAccepted) as refused:
        await users_api_client.put_account_access(SERVICE_TOKEN, TENANT, **ACCESS)

    assert refused.value.status_code == 403
    assert SERVICE_TOKEN not in caplog.text


async def test_an_unknown_token_is_a_401(users_api_client, users_stub):
    with pytest.raises(AccountAccessNotAccepted) as refused:
        await users_api_client.put_account_access("not-registered", TENANT, **ACCESS)

    assert refused.value.status_code == 401


async def test_an_invalid_body_is_a_422_of_this_service(users_api_client, users_stub):
    await register_service(users_stub)
    inverted = {**ACCESS, "read_only_from": ACCESS["blocked_from"], "blocked_from": ACCESS["read_only_from"]}

    with pytest.raises(AccountAccessNotAccepted) as refused:
        await users_api_client.put_account_access(SERVICE_TOKEN, TENANT, **inverted)

    assert refused.value.status_code == 422


@pytest.mark.parametrize("mode", ["unavailable", "rate_limited", "redirect"])
async def test_any_other_answer_is_unavailable(users_api_client, users_stub, mode):
    await register_service(users_stub)
    await users_fault(users_stub, mode)

    with pytest.raises(UsersApiUnavailable) as failure:
        await users_api_client.put_account_access(SERVICE_TOKEN, TENANT, **ACCESS)

    assert not isinstance(failure.value, AccountAccessNotAccepted)


async def test_a_slow_users_api_is_unavailable_after_the_time_limit(users_stub):
    await register_service(users_stub)
    await users_fault(users_stub, "slow", delay=5)
    client = UsersApiClient(users_stub, USERS_BASE_URL, 0.05)

    with pytest.raises(UsersApiUnavailable):
        await client.put_account_access(SERVICE_TOKEN, TENANT, **ACCESS)


async def test_a_network_failure_is_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(UsersApiUnavailable):
            await UsersApiClient(http, USERS_BASE_URL, 5.0).put_account_access(SERVICE_TOKEN, TENANT, **ACCESS)


async def test_null_dates_and_reason_travel_as_null():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await UsersApiClient(http, USERS_BASE_URL, 5.0).put_account_access(
            SERVICE_TOKEN, TENANT, read_only_from=None, blocked_from=None, reason=None, computed_at=ACCESS["computed_at"]
        )

    assert bodies == [{"read_only_from": None, "blocked_from": None, "reason": None, "computed_at": "2026-11-20T10:00:00Z"}]


# --- /authorization/me: who the person is (research R5) ---


async def test_me_reports_the_user_id_when_it_is_a_uuid_and_none_otherwise():
    user_id = uuid.uuid4()
    answers = iter(
        [
            {"user": {"id": str(user_id)}, "tenant_id": None, "roles": [], "password_change_required": False},
            {"user": {"id": "stub-user"}, "tenant_id": None, "roles": [], "password_change_required": False},
            {"user": None, "tenant_id": None, "roles": [], "password_change_required": False},
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=next(answers))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = UsersApiClient(http, USERS_BASE_URL, 5.0)
        found = [(await client.get_current_access("t")).user_id for _ in range(3)]

    assert found == [user_id, None, None]


# --- the clinics API: GET /api/v1/organizations ---


async def register_organizations(clinics_stub: httpx.AsyncClient, count: int) -> list[uuid.UUID]:
    identifiers = sorted(uuid.uuid4() for _ in range(count))
    for identifier in identifiers:
        response = await clinics_stub.post(
            "/__test__/organizations",
            json={"id": str(identifier), "subscription_id": 1, "created_at": "2026-11-20T15:30:00Z", "owner_token": "owner"},
        )
        assert response.status_code == 200
    await clinics_stub.post("/__test__/system-tokens", json={"token": SERVICE_TOKEN})
    return identifiers


async def test_every_organization_is_listed_page_after_page(clinics_api_client, clinics_stub):
    identifiers = await register_organizations(clinics_stub, 205)

    listed = await clinics_api_client.list_organization_ids(SERVICE_TOKEN)

    assert sorted(listed) == identifiers
    pages = [c for c in (await clinics_stub.get("/__test__/calls")).json() if c["path"] == "/api/v1/organizations"]
    assert len(pages) == 3


async def test_no_organizations_is_an_empty_list(clinics_api_client, clinics_stub):
    await clinics_stub.post("/__test__/system-tokens", json={"token": SERVICE_TOKEN})

    assert await clinics_api_client.list_organization_ids(SERVICE_TOKEN) == []


async def test_a_system_role_reads_any_organization(clinics_api_client, clinics_stub):
    [identifier] = await register_organizations(clinics_stub, 1)

    organization = await clinics_api_client.get_organization(SERVICE_TOKEN, identifier)

    assert organization.id == identifier


async def test_a_token_that_is_not_a_system_role_cannot_list(clinics_api_client, clinics_stub):
    with pytest.raises(ClinicsApiUnavailable):
        await clinics_api_client.list_organization_ids("owner")


@pytest.mark.parametrize("mode", ["unavailable", "malformed", "not_json", "forbidden"])
async def test_an_unexpected_listing_is_unavailable(clinics_api_client, clinics_stub, mode):
    await register_organizations(clinics_stub, 1)
    await clinics_stub.post("/__test__/faults", json={"mode": mode, "operation": "organization_list"})

    with pytest.raises(ClinicsApiUnavailable):
        await clinics_api_client.list_organization_ids(SERVICE_TOKEN)


@pytest.mark.parametrize(
    "body",
    [
        {"items": [{"id": "not-a-uuid"}], "total": 1, "page": 1, "limit": 100},
        {"items": [], "total": True, "page": 1, "limit": 100},
        {"items": [], "total": 0, "page": 2, "limit": 100},
        {"items": "x", "total": 0, "page": 1, "limit": 100},
    ],
)
async def test_an_invalid_page_is_unavailable(body):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))) as http:
        with pytest.raises(ClinicsApiUnavailable):
            await ClinicsApiClient(http, CLINICS_BASE_URL, 5.0).list_organization_ids(SERVICE_TOKEN)


async def test_a_slow_listing_is_unavailable_after_the_time_limit(clinics_stub):
    await register_organizations(clinics_stub, 1)
    await clinics_stub.post("/__test__/faults", json={"mode": "slow", "operation": "organization_list", "delay_seconds": 5})

    with pytest.raises(ClinicsApiUnavailable):
        await asyncio.wait_for(ClinicsApiClient(clinics_stub, CLINICS_BASE_URL, 0.05).list_organization_ids(SERVICE_TOKEN), 2)

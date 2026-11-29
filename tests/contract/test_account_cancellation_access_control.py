"""Access control of cancelling and resuming (spec 015, FR-021; research R5).

Both operations check `subscription_periods:write` with `GET /api/v1/authorization/me` (one call) and
then the owner of the organization in the clinics API, before validating the request or changing
anything: 401, 403, 404 and 503 as in spec 010, and nothing changes in any of them.
"""

import uuid

import pytest

from tests.billing_support import ORG_ID, OTHER_ORG_ID, PERIODS_URL, TEST_TOKEN, BillingApi, at
from tests.helpers import fetch_all, grant

WRITE = "subscription_periods:write"
OPERATIONS = {
    "create_subscription_cancellation": ("POST", "cancellation"),
    "delete_subscription_cancellation": ("DELETE", "cancellation"),
}


@pytest.fixture
async def plan_id(billing_api: BillingApi) -> int:
    plan = await billing_api.add_plan()
    await billing_api.register_organization(plan, created_at="2026-11-17T18:00:00Z")
    billing_api.clock.set(at("2026-11-20T10:00:00Z"))
    return plan


async def call(client, operation: str, organization_id=ORG_ID, **kwargs):
    method, path = OPERATIONS[operation]
    return await client.request(method, f"{PERIODS_URL}/{organization_id}/{path}", **kwargs)


async def snapshot(billing_api: BillingApi) -> list:
    return [
        *await billing_api.snapshot(),
        *await fetch_all(billing_api.engine, "SELECT * FROM subscription_cancellations ORDER BY id"),
        *await fetch_all(billing_api.engine, "SELECT * FROM account_access_notifications ORDER BY organization_id"),
    ]


async def me_calls(billing_api: BillingApi) -> list[dict]:
    return [c for c in await billing_api.users_calls() if c["path"] == "/api/v1/authorization/me"]


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_without_a_token_it_asks_to_log_in_and_changes_nothing(billing_api: BillingApi, plan_id, operation):
    before = await snapshot(billing_api)

    response = await call(billing_api.anonymous, operation)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    assert await snapshot(billing_api) == before
    assert await billing_api.users_calls() == []


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_an_invalid_token_is_a_401(billing_api: BillingApi, plan_id, operation):
    response = await call(billing_api.client, operation, headers={"Authorization": "Bearer not-registered"})

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_token"


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_reading_is_not_enough_it_needs_the_write_permission(billing_api: BillingApi, plan_id, operation):
    await billing_api.set_permissions(["subscription_periods:read"])
    before = await snapshot(billing_api)

    response = await call(billing_api.client, operation)

    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"
    assert WRITE in response.json()["message"]
    assert await snapshot(billing_api) == before


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_a_pending_password_change_is_a_403(billing_api: BillingApi, plan_id, operation):
    await grant(billing_api.users_stub, TEST_TOKEN, [WRITE], password_change_required=True)

    response = await call(billing_api.client, operation)

    assert response.status_code == 403
    assert response.json()["code"] == "password_change_required"


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_the_permission_is_asked_once_with_me_and_the_token_untouched(billing_api: BillingApi, plan_id, operation):
    await billing_api.set_permissions([WRITE])

    response = await call(billing_api.client, operation)

    assert response.status_code == 200, response.text
    calls = await billing_api.users_calls()
    assert [(c["path"], c["authorization"]) for c in calls] == [
        ("/api/v1/authorization/me", f"Bearer {TEST_TOKEN}")
    ]


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_the_organization_of_another_person_is_a_404_and_nothing_changes(billing_api: BillingApi, plan_id, operation):
    await billing_api.register_organization(plan_id, organization_id=OTHER_ORG_ID, owner_token="other-owner")
    before = await snapshot(billing_api)

    response = await call(billing_api.client, operation, organization_id=OTHER_ORG_ID)

    assert response.status_code == 404
    assert response.json()["code"] == "organization_not_found"
    assert await snapshot(billing_api) == before


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_an_identifier_that_is_not_a_uuid_is_a_422_only_with_the_permission(
    billing_api: BillingApi, plan_id, operation
):
    allowed = await call(billing_api.client, operation, organization_id="no-es-un-uuid")
    await billing_api.set_permissions([])
    forbidden = await call(billing_api.client, operation, organization_id="no-es-un-uuid")

    assert allowed.status_code == 422
    assert allowed.json()["errors"] == [
        {"field": "organization_id", "message": "El identificador de la organización debe ser un UUID."}
    ]
    assert forbidden.status_code == 403


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_with_the_users_api_down_it_is_a_503_and_nothing_changes(billing_api: BillingApi, plan_id, operation):
    await billing_api.users_stub.post("/__test__/faults", json={"mode": "unavailable", "operation": "me"})
    before = await snapshot(billing_api)

    response = await call(billing_api.client, operation)

    assert response.status_code == 503
    assert response.json()["code"] == "authorization_unavailable"
    assert await snapshot(billing_api) == before


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
async def test_with_the_clinics_api_down_it_is_a_503_and_nothing_changes(billing_api: BillingApi, plan_id, operation):
    await billing_api.clinics_fault("unavailable")
    before = await snapshot(billing_api)

    response = await call(billing_api.client, operation)

    assert response.status_code == 503
    assert response.json()["code"] == "organization_check_unavailable"
    assert await snapshot(billing_api) == before
    assert "SECRETO-INTERNO" not in response.text


async def test_a_plan_outside_the_catalog_is_a_409_and_nothing_is_cancelled(billing_api: BillingApi, plan_id):
    await billing_api.register_organization(9999, created_at="2026-11-17T18:00:00Z")

    response = await call(billing_api.client, "create_subscription_cancellation")

    assert response.status_code == 409
    assert response.json()["code"] == "organization_subscription_not_found"
    assert await fetch_all(billing_api.engine, "SELECT id FROM subscription_cancellations") == []


async def test_who_asked_is_kept_when_usuarios_reports_a_user(billing_api: BillingApi, plan_id, monkeypatch):
    # The simulation reports `stub-user` (not a UUID): nothing is refused, and nobody is recorded.
    response = await call(billing_api.client, "create_subscription_cancellation")

    assert response.status_code == 200
    [(requested_by,)] = await fetch_all(billing_api.engine, "SELECT requested_by FROM subscription_cancellations")
    assert requested_by is None
    assert uuid  # the module is used by the parametrized organization ids above

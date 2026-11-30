"""Every route declares its permission and every operation obeys the users API (SC-002).

Principles V and VIII: a route that has no declared permission and is not one of the public routes
(the documentation and, since spec 005, the public health routes) fails this test; and each real
operation is checked one by one against the simulation of the users API.
"""

from datetime import date
from typing import Any
from uuid import UUID

import pytest
from fastapi.routing import APIRoute

from src.main import create_app
from tests.health_support import insert_component
from tests.helpers import TEST_TOKEN, Api

# The permission matrix: contracts/permission-matrix.md of spec 001 (the six subscriptions), the
# row of spec 003 (the dashboard), the rows of spec 005 (the health of the services), the rows of
# spec 010-cobro-real-suscripciones (the clinic subscriptions and their charge), the two of
# spec 010-subscription-periods (the subscription periods) and the one of spec 012 (their history of
# charges, same permission as reading the period).
EXPECTED_PERMISSIONS = {
    "list_subscriptions": "subscriptions:read",
    "get_subscription": "subscriptions:read",
    "create_subscription": "subscriptions:write",
    "update_subscription": "subscriptions:update",
    "change_subscription_status": "subscriptions:update",
    "delete_subscription": "subscriptions:delete",
    "get_dashboard": "dashboard:read",
    "get_health": "health:read",
    "list_monitored_components": "health:read",
    "get_monitored_component": "health:read",
    "create_monitored_component": "health:write",
    "update_monitored_component": "health:update",
    "delete_monitored_component": "health:delete",
    "list_clinic_subscription_charges": "clinic_subscriptions:read",
    "get_clinic_subscription_charge": "clinic_subscriptions:read",
    "charge_clinic_subscription": "clinic_subscriptions:charge",
    "get_subscription_period": "subscription_periods:read",
    "create_subscription_payment": "subscription_periods:write",
    "list_subscription_charges": "subscription_periods:read",
    # spec 015-account-suspension-cancellation: cancel and resume, same permission as paying.
    "create_subscription_cancellation": "subscription_periods:write",
    "delete_subscription_cancellation": "subscription_periods:write",
}
# charge_clinic_subscription is checked with GET /authorization/me, not /check (research R1): it
# also needs the caller's own tenant_id to match the subscription's, which none of the stub tokens
# this file's generic battery registers carries. Its own access-control matrix (401/403 missing
# permission/403 password_change_required/503 Usuarios down/404 tenant mismatch/success) is
# covered on its own in test_clinic_subscriptions_access_control.py instead.
# Spec 015 (research R5): cancelling and resuming are checked with /me too, which also says who the
# person is (FR-013); their access matrix lives in test_account_cancellation_access_control.py.
ME_BASED_OPERATIONS = frozenset(
    {"charge_clinic_subscription", "create_subscription_cancellation", "delete_subscription_cancellation"}
)
# The documentation and the public health routes that spec 005 defines (Principle VIII exception).
PUBLIC_ROUTES = {
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
    "/health/live",
    "/health/ready",
    "/info",
    "/health/status",
}
ALL_PERMISSIONS = sorted(set(EXPECTED_PERMISSIONS.values()))

URL = "/api/v1/subscriptions"
COMPONENTS_URL = "/api/v1/monitored-components"
COMPONENT_ID = "00000000-0000-4000-8000-000000000001"
CLINIC_SUBSCRIPTIONS_URL = "/api/v1/clinic-subscriptions"
CLINIC_SUBSCRIPTION_ID = "6b1b1e2a-7c9d-4e2a-9c3e-1a2b3c4d5e70"
CLINIC_SUBSCRIPTION_TENANT_ID = "3f1b1e2a-7c9d-4e2a-9c3e-1a2b3c4d5e6f"
PERIODS_URL = "/api/v1/subscription-periods"
ORGANIZATION_ID = "0f4e2b9a-6d1c-4f7e-9a3b-5c8d7e6f1a2b"
# operation_id -> (method, path, JSON body) against the subscription with id 1, the clinic
# subscription charge of CLINIC_SUBSCRIPTION_ID with id 1, the component COMPONENT_ID and the
# organization ORGANIZATION_ID
REQUESTS: dict[str, tuple[str, str, dict[str, Any] | None]] = {
    "list_subscriptions": ("GET", URL, None),
    "get_subscription": ("GET", f"{URL}/1", None),
    "create_subscription": (
        "POST",
        URL,
        {
            "name": "Nueva",
            "subscription_type_id": 1,
            "monthly_price": 1,
            "annual_price": 10,
            "consulting_rooms_limit": 1,
            "doctors_limit": 1,
            "assistants_limit": 1,
            "new_patients_per_year_limit": 1,
            "clinics_limit": 1,
        },
    ),
    "update_subscription": ("PATCH", f"{URL}/1", {"name": "Cambio"}),
    "change_subscription_status": ("PATCH", f"{URL}/1/status", {"status_id": 2}),
    "delete_subscription": ("DELETE", f"{URL}/1", None),
    "list_clinic_subscription_charges": (
        "GET", f"{CLINIC_SUBSCRIPTIONS_URL}/{CLINIC_SUBSCRIPTION_ID}/charges", None,
    ),
    "get_clinic_subscription_charge": (
        "GET", f"{CLINIC_SUBSCRIPTIONS_URL}/{CLINIC_SUBSCRIPTION_ID}/charges/1", None,
    ),
    "get_dashboard": ("GET", "/api/v1/dashboard", None),
    "get_health": ("GET", "/api/v1/health", None),
    "list_monitored_components": ("GET", COMPONENTS_URL, None),
    "get_monitored_component": ("GET", f"{COMPONENTS_URL}/{COMPONENT_ID}", None),
    "create_monitored_component": (
        "POST",
        COMPONENTS_URL,
        {"code": "nuevo", "name": "Nuevo", "kind": "service", "base_url": "http://components.test/healthy"},
    ),
    "update_monitored_component": ("PATCH", f"{COMPONENTS_URL}/{COMPONENT_ID}", {"name": "Cambio"}),
    "delete_monitored_component": ("DELETE", f"{COMPONENTS_URL}/{COMPONENT_ID}", None),
    "get_subscription_period": ("GET", f"{PERIODS_URL}/{ORGANIZATION_ID}", None),
    "create_subscription_payment": ("POST", f"{PERIODS_URL}/{ORGANIZATION_ID}/payments", None),
    "list_subscription_charges": ("GET", f"{PERIODS_URL}/{ORGANIZATION_ID}/charges", None),
}


def declared_permissions() -> dict[str, str]:
    """operation_id -> x-required-permission, as the generated OpenAPI declares it."""
    schema = create_app().openapi()
    return {
        operation["operationId"]: operation["x-required-permission"]
        for path, item in schema["paths"].items()
        if path not in PUBLIC_ROUTES  # the public health routes declare no permission
        for operation in item.values()
    }


# --- the routes of the application ---


def test_every_route_declares_its_permission_or_is_public_documentation():
    app = create_app()
    schema = app.openapi()
    undeclared = []
    checked = 0
    public_seen = set()
    for route in app.routes:
        # FastAPI nests every included router: its routes are the ones with the operations.
        nested = getattr(route, "original_router", None)
        if nested is not None:
            api_routes = nested.routes
        elif isinstance(route, APIRoute):
            api_routes = [route]
        else:
            assert route.path in PUBLIC_ROUTES, f"unexpected public route {route.path}"
            public_seen.add(route.path)
            continue
        for api_route in api_routes:
            assert isinstance(api_route, APIRoute), f"unexpected route {api_route!r}"
            if api_route.path in PUBLIC_ROUTES:  # a public health route of spec 005
                public_seen.add(api_route.path)
                continue
            for method in api_route.methods - {"HEAD", "OPTIONS"}:
                checked += 1
                operation = schema["paths"][api_route.path][method.lower()]
                if "x-required-permission" not in operation:
                    undeclared.append(f"{method} {api_route.path}")

    assert undeclared == []
    assert checked == len(EXPECTED_PERMISSIONS)  # the walk really visited every operation
    assert public_seen == PUBLIC_ROUTES


def test_the_declared_permissions_match_the_matrix_exactly():
    assert declared_permissions() == EXPECTED_PERMISSIONS


def test_the_matrix_and_the_requests_of_this_test_cover_the_same_operations():
    assert set(REQUESTS) | ME_BASED_OPERATIONS == set(EXPECTED_PERMISSIONS)


# --- each real operation against the users API ---


async def snapshot(api: Api) -> list[tuple]:
    subscriptions = await api.fetch_all(
        "SELECT id, name, monthly_price, status_id, updated_at FROM subscriptions ORDER BY id"
    )
    components = await api.fetch_all(
        "SELECT id, code, name, enabled, deleted_at, updated_at FROM monitored_components ORDER BY id"
    )
    clinic_subscription_charges = await api.fetch_all(
        "SELECT id, payment_status, updated_at FROM clinic_subscription_charges ORDER BY id"
    )
    periods = await api.fetch_all(
        "SELECT organization_id, started_at, trial_ends_at, paid_until, updated_at "
        "FROM subscription_periods ORDER BY organization_id"
    )
    charges = await api.fetch_all(
        "SELECT id, organization_id, payment_id, status, updated_at FROM subscription_charges ORDER BY id"
    )
    # spec 015: the cancellations and the outbox of the notifications to the users API.
    cancellations = await api.fetch_all(
        "SELECT id, organization_id, outcome, updated_at FROM subscription_cancellations ORDER BY id"
    )
    notifications = await api.fetch_all(
        "SELECT organization_id, computed_at, status, updated_at FROM account_access_notifications "
        "ORDER BY organization_id"
    )
    return (
        subscriptions + components + clinic_subscription_charges + periods + charges + cancellations
        + notifications
    )


@pytest.fixture
async def seeded(api: Api) -> Api:
    await api.insert(name="Base")  # the subscription with id 1
    await insert_component(api.engine, code="base", id=UUID(COMPONENT_ID))
    # Resolved (not pending): the sync-on-read never needs to reach the payments stub for it.
    await api.insert_clinic_subscription_charge(
        clinic_subscription_id=CLINIC_SUBSCRIPTION_ID,
        tenant_id=CLINIC_SUBSCRIPTION_TENANT_ID,
        period=date(2026, 11, 10),
        payment_status="approved",
    )
    # The organization of the subscription periods, on that plan and owned by the person of TEST_TOKEN.
    await api.register_organization(ORGANIZATION_ID, subscription_id=1)
    return api


@pytest.mark.parametrize("operation_id", sorted(REQUESTS))
async def test_without_a_token_the_operation_asks_to_log_in_and_changes_nothing(
    seeded: Api, operation_id: str
):
    method, path, body = REQUESTS[operation_id]
    before = await snapshot(seeded)

    response = await seeded.anonymous.request(method, path, json=body)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    assert await snapshot(seeded) == before
    assert await seeded.users_calls() == []


@pytest.mark.parametrize("operation_id", sorted(REQUESTS))
async def test_with_an_invalid_token_the_operation_is_rejected_and_changes_nothing(
    seeded: Api, operation_id: str
):
    method, path, body = REQUESTS[operation_id]
    before = await snapshot(seeded)

    response = await seeded.client.request(
        method, path, json=body, headers={"Authorization": "Bearer not-a-registered-token"}
    )

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_token"
    assert await snapshot(seeded) == before


@pytest.mark.parametrize("operation_id", sorted(REQUESTS))
async def test_without_the_permission_the_operation_is_forbidden_and_changes_nothing(
    seeded: Api, operation_id: str
):
    method, path, body = REQUESTS[operation_id]
    permission = EXPECTED_PERMISSIONS[operation_id]
    await seeded.set_permissions([p for p in ALL_PERMISSIONS if p != permission])
    before = await snapshot(seeded)

    response = await seeded.client.request(method, path, json=body)

    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"
    assert permission in response.json()["message"]
    assert await snapshot(seeded) == before


@pytest.mark.parametrize("operation_id", sorted(REQUESTS))
async def test_with_the_users_api_down_the_operation_is_refused_and_changes_nothing(
    seeded: Api, operation_id: str
):
    method, path, body = REQUESTS[operation_id]
    await seeded.users_fault("unavailable")
    before = await snapshot(seeded)

    response = await seeded.client.request(method, path, json=body)

    assert response.status_code == 503
    assert response.json()["code"] == "authorization_unavailable"
    assert await snapshot(seeded) == before


@pytest.mark.parametrize("operation_id", sorted(REQUESTS))
async def test_the_operation_asks_for_exactly_its_permission_and_runs_when_it_is_the_only_one(
    seeded: Api, operation_id: str
):
    method, path, body = REQUESTS[operation_id]
    permission = EXPECTED_PERMISSIONS[operation_id]
    await seeded.set_permissions([permission])  # only the permission of this operation

    response = await seeded.client.request(method, path, json=body)

    assert response.status_code in (200, 201, 204), response.text
    calls = await seeded.users_calls()
    assert [(c["permission"], c["authorization"]) for c in calls] == [
        (permission, f"Bearer {TEST_TOKEN}")
    ]

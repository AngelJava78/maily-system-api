"""The status of the account, cancelling and resuming over HTTP (spec 015; stories 1 to 4).

The real application with the real PostgreSQL, the simulated users, clinics and payments APIs and a clock
that each test moves (`billing_api`). The organization is created on 2026-11-17T18:00:00Z on a plan of 14
days of trial, so its payment date is 2026-12-01T18:00:00Z, the date of the examples of the spec.
"""

import pytest

from tests.billing_support import ORG_ID, BillingApi, at

CREATED = "2026-11-17T18:00:00Z"
D = "2026-12-01T18:00:00Z"
GRACE_END = "2026-12-04T18:00:00Z"
BLOCKED = "2027-01-01T18:00:00Z"
ACCOUNT_KEYS = {"account_status", "access", "read_only_from", "blocked_from", "cancels_at", "cancellation_reason"}


@pytest.fixture
async def plan_id(billing_api: BillingApi) -> int:
    plan = await billing_api.add_plan()
    await billing_api.register_organization(plan, created_at=CREATED)
    return plan


def account(body: dict) -> dict:
    return {key: body[key] for key in ACCOUNT_KEYS}


async def start_and_read_payment(billing_api: BillingApi, when: str) -> str:
    billing_api.clock.set(at(when))
    assert (await billing_api.start_payment()).status_code in (200, 201)
    return (await billing_api.payments())[-1]["id"]


# ===================== story 4 and story 1: the consultation =====================


async def test_the_consultation_has_the_fifteen_fields_and_the_future_dates(billing_api: BillingApi, plan_id: int):
    billing_api.clock.set(at("2026-11-25T10:00:00Z"))

    response = await billing_api.get_period()

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 15
    assert account(body) == {
        "account_status": "active",
        "access": "full",
        "read_only_from": D,
        "blocked_from": BLOCKED,
        "cancels_at": None,
        "cancellation_reason": None,
    }


async def test_without_payment_the_account_is_read_only_and_then_blocked(billing_api: BillingApi, plan_id: int):
    billing_api.clock.set(at(D))
    suspended = (await billing_api.get_period()).json()
    billing_api.clock.set(at(BLOCKED))
    blocked = (await billing_api.get_period()).json()

    assert (suspended["state"], suspended["account_status"], suspended["access"]) == ("overdue", "suspended", "read_only")
    assert (blocked["account_status"], blocked["access"]) == ("suspended", "blocked")


async def test_a_charge_started_before_the_payment_date_gives_up_to_72_hours(billing_api: BillingApi, plan_id: int):
    await start_and_read_payment(billing_api, "2026-11-30T12:00:00Z")
    billing_api.clock.set(at(D))

    body = (await billing_api.get_period()).json()

    assert (body["state"], body["payment_in_progress"]) == ("overdue", True)
    assert (body["account_status"], body["access"], body["read_only_from"]) == ("active", "full", GRACE_END)
    [(initiated_at,)] = await billing_api_fetch(billing_api, "SELECT initiated_at FROM subscription_charges")
    assert initiated_at == at("2026-11-30T12:00:00Z")  # the clock of the service, not of the database


async def billing_api_fetch(billing_api: BillingApi, sql: str):
    from tests.helpers import fetch_all

    return await fetch_all(billing_api.engine, sql)


async def test_a_payment_of_a_blocked_account_gives_the_access_back(billing_api: BillingApi, plan_id: int):
    payment = await start_and_read_payment(billing_api, "2027-02-15T09:00:00Z")
    await billing_api.set_payment_status(payment, "approved", updated_at="2027-02-15T10:00:00Z")
    billing_api.clock.set(at("2027-02-15T10:05:00Z"))

    body = (await billing_api.get_period()).json()

    assert body["payment_due_at"] == "2027-03-15T10:00:00Z"
    assert (body["account_status"], body["access"]) == ("active", "full")


# --- the notification to Usuarios (FR-014, FR-015) ---


async def test_the_consultation_tells_usuarios_the_dates_once(billing_api: BillingApi, plan_id: int):
    await billing_api.enable_service_identity()
    billing_api.clock.set(at("2026-11-25T10:00:00Z"))

    await billing_api.get_period()
    await billing_api.get_period()

    assert await billing_api.account_access() == {
        str(ORG_ID): {
            "read_only_from": D,
            "blocked_from": BLOCKED,
            "reason": "non_payment",
            "computed_at": "2026-11-25T10:00:00Z",
        }
    }
    assert len(await billing_api.account_access_calls()) == 1
    [(_, _, _, _, status, attempts)] = await billing_api.notifications()
    assert (status, attempts) == ("confirmed", 0)


async def test_without_a_service_identity_the_consultation_works_and_the_notification_waits(
    billing_api: BillingApi, plan_id: int
):
    response = await billing_api.get_period()

    assert response.status_code == 200
    assert await billing_api.account_access_calls() == []
    [(_, _, _, reason, status, _)] = await billing_api.notifications()
    assert (reason, status) == ("non_payment", "pending")


async def test_with_usuarios_refusing_the_notification_the_consultation_still_answers(
    billing_api: BillingApi, plan_id: int
):
    await billing_api.enable_service_identity()
    await billing_api.users_stub.post("/__test__/faults", json={"mode": "unavailable", "operation": "account_access"})

    response = await billing_api.get_period()

    assert response.status_code == 200
    [(_, _, _, _, status, attempts)] = await billing_api.notifications()
    assert (status, attempts) == ("pending", 1)


# ===================== story 2: cancel and resume =====================


async def test_cancelling_schedules_it_for_the_payment_date_with_its_reason(billing_api: BillingApi, plan_id: int):
    await billing_api.enable_service_identity()
    billing_api.clock.set(at("2026-11-20T10:00:00Z"))

    response = await billing_api.cancel(json={"reason": "  Cerramos la clínica  "})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert account(response.json()) == {
        "account_status": "active",
        "access": "full",
        "read_only_from": D,
        "blocked_from": D,
        "cancels_at": D,
        "cancellation_reason": "Cerramos la clínica",
    }
    [(_, requested_at, cancels_at, reason, outcome, resolved_at)] = await billing_api.cancellations()
    assert (requested_at, cancels_at, reason, outcome, resolved_at) == (
        at("2026-11-20T10:00:00Z"),
        at(D),
        "Cerramos la clínica",
        "active",
        None,
    )
    registered = (await billing_api.account_access())[str(ORG_ID)]
    assert (registered["read_only_from"], registered["blocked_from"], registered["reason"]) == (D, D, "cancelled")


async def test_cancelling_again_returns_the_same_cancellation(billing_api: BillingApi, plan_id: int):
    billing_api.clock.set(at("2026-11-20T10:00:00Z"))
    first = await billing_api.cancel(json={"reason": "Primera"})
    billing_api.clock.set(at("2026-11-22T10:00:00Z"))

    second = await billing_api.cancel(json={"reason": "Segunda"})

    assert second.status_code == 200
    assert account(second.json()) == account(first.json())
    assert len(await billing_api.cancellations()) == 1


@pytest.mark.parametrize("kwargs", [{}, {"json": {}}, {"json": {"reason": None}}])
async def test_the_body_is_optional(billing_api: BillingApi, plan_id: int, kwargs):
    response = await billing_api.cancel(**kwargs)

    assert response.status_code == 200
    assert (response.json()["cancels_at"], response.json()["cancellation_reason"]) == (D, None)


@pytest.mark.parametrize(
    ("body", "field", "message"),
    [
        ({"reason": "   "}, "reason", "El motivo de la cancelación debe tener de 1 a 500 caracteres."),
        ({"reason": "x" * 501}, "reason", "El motivo de la cancelación debe tener de 1 a 500 caracteres."),
        ({"reason": 5}, "reason", "El motivo de la cancelación debe ser un texto."),
        ({"reason": "ok", "cancels_at": D}, "cancels_at", "El campo «cancels_at» no está permitido."),
    ],
)
async def test_an_invalid_body_is_refused_and_nothing_is_cancelled(
    billing_api: BillingApi, plan_id: int, body, field, message
):
    response = await billing_api.cancel(json=body)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert response.json()["errors"] == [{"field": field, "message": message}]
    assert await billing_api.cancellations() == []


async def test_a_reason_of_500_characters_after_trimming_is_accepted(billing_api: BillingApi, plan_id: int):
    response = await billing_api.cancel(json={"reason": "  " + "x" * 500 + "  "})

    assert response.status_code == 200
    assert len(response.json()["cancellation_reason"]) == 500


async def test_an_unreadable_body_is_the_accepted_exception_and_answers_422_even_without_token(
    billing_api: BillingApi, plan_id: int
):
    response = await billing_api.anonymous.post(
        f"/api/v1/subscription-periods/{ORG_ID}/cancellation",
        content=b"{oops",
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422


async def test_resuming_before_the_date_goes_back_to_the_non_payment_rule(billing_api: BillingApi, plan_id: int):
    await billing_api.enable_service_identity()
    billing_api.clock.set(at("2026-11-20T10:00:00Z"))
    await billing_api.cancel(json={"reason": "Probando"})
    billing_api.clock.set(at("2026-11-25T10:00:00Z"))

    response = await billing_api.resume()

    assert response.status_code == 200
    assert account(response.json()) == {
        "account_status": "active",
        "access": "full",
        "read_only_from": D,
        "blocked_from": BLOCKED,
        "cancels_at": None,
        "cancellation_reason": None,
    }
    assert [row[4] for row in await billing_api.cancellations()] == ["resumed"]
    registered = (await billing_api.account_access())[str(ORG_ID)]
    assert (registered["read_only_from"], registered["blocked_from"], registered["reason"]) == (
        D,
        BLOCKED,
        "non_payment",
    )


async def test_resuming_without_a_cancellation_changes_nothing(billing_api: BillingApi, plan_id: int):
    response = await billing_api.resume()

    assert response.status_code == 200
    assert response.json()["cancels_at"] is None
    assert await billing_api.cancellations() == []


async def test_an_overdue_account_is_cancelled_right_away_and_then_only_paying_brings_it_back(
    billing_api: BillingApi, plan_id: int
):
    billing_api.clock.set(at("2026-12-05T10:00:00Z"))

    cancelled = await billing_api.cancel()
    again = await billing_api.cancel()
    resumed = await billing_api.resume()

    assert cancelled.status_code == 200
    assert account(cancelled.json())["account_status"] == "cancelled"
    assert (cancelled.json()["access"], cancelled.json()["cancels_at"]) == ("blocked", "2026-12-05T10:00:00Z")
    for refused in (again, resumed):
        assert refused.status_code == 409
        assert refused.json() == {
            "code": "already_cancelled",
            "message": "La cuenta ya está cancelada. Para volver a usarla, realice su pago.",
        }


async def test_a_scheduled_cancellation_takes_effect_on_its_date(billing_api: BillingApi, plan_id: int):
    billing_api.clock.set(at("2026-11-20T10:00:00Z"))
    await billing_api.cancel()
    billing_api.clock.set(at(D))

    body = (await billing_api.get_period()).json()

    assert (body["account_status"], body["access"], body["cancels_at"]) == ("cancelled", "blocked", D)


# ===================== story 3: back by paying =====================


async def test_a_cancelled_account_pays_and_comes_back_with_a_new_period(billing_api: BillingApi, plan_id: int):
    billing_api.clock.set(at("2026-12-05T10:00:00Z"))
    await billing_api.cancel()
    payment = await start_and_read_payment(billing_api, "2027-02-15T09:00:00Z")
    await billing_api.set_payment_status(payment, "approved", updated_at="2027-02-15T10:00:00Z")
    billing_api.clock.set(at("2027-02-15T10:05:00Z"))

    body = (await billing_api.get_period()).json()

    assert (body["account_status"], body["access"], body["cancels_at"]) == ("active", "full", None)
    assert body["payment_due_at"] == "2027-03-15T10:00:00Z"
    assert [row[4] for row in await billing_api.cancellations()] == ["paid"]


async def test_a_pending_charge_approved_ends_a_scheduled_cancellation(billing_api: BillingApi, plan_id: int):
    payment = await start_and_read_payment(billing_api, "2026-11-21T10:00:00Z")
    billing_api.clock.set(at("2026-11-22T10:00:00Z"))
    await billing_api.cancel()
    await billing_api.set_payment_status(payment, "approved", updated_at="2026-11-23T10:00:00Z")
    billing_api.clock.set(at("2026-11-23T10:05:00Z"))

    body = (await billing_api.get_period()).json()

    assert body["cancels_at"] is None
    assert [row[4] for row in await billing_api.cancellations()] == ["paid"]

"""The status of the account through the Service of the periods (spec 015; stories 1 to 3), with doubles.

The organization is created on 2026-11-17T18:00:00Z on a plan of 14 days of trial, so its payment date `D`
is 2026-12-01T18:00:00Z, the date of the examples of the spec: read only from `D` (or 2026-12-04T18:00:00Z
with a charge started before) and blocked from 2027-01-01T18:00:00Z. The real Notifier sends to a double of
the users API, so each test also sees what Usuarios received.
"""

import uuid

import pytest

from src.exceptions import AccountAlreadyCancelledError, OrganizationNotFoundError
from src.models.subscription_cancellation import CancellationOutcome
from tests.account_support import SERVICE_TOKEN, AccountWorld, FakeUsersAccess, at, make_account_world
from tests.billing_support import ORG_ID, make_organization, make_plan

CREATED = "2026-11-17T18:00:00Z"
D = "2026-12-01T18:00:00Z"
GRACE_END = "2026-12-04T18:00:00Z"
BLOCKED = "2027-01-01T18:00:00Z"
TOKEN = "owner-token"
OWNER = uuid.UUID("7d3c1b2a-0000-4000-8000-0000000000aa")


def world_at(now: str, **options) -> AccountWorld:
    options.setdefault("organization", make_organization(created_at=CREATED))
    return make_account_world(now=now, **options)


async def start_charge(world: AccountWorld, when: str) -> uuid.UUID:
    world.at(when)
    await world.service.start_payment(TOKEN, ORG_ID)
    return world.world.payments.created()[-1]


def sent(world: AccountWorld) -> tuple:
    call = world.users.last()
    return (call["read_only_from"], call["blocked_from"], call["reason"])


# ===================== story 1: suspended for non-payment, then blocked =====================


async def test_scenario_1_without_charges_the_account_is_read_only_on_its_payment_date():
    world = world_at("2026-11-25T10:00:00Z")
    before = await world.service.get_status(TOKEN, ORG_ID)

    assert (before.account_status, before.access) == ("active", "full")
    assert (before.read_only_from, before.blocked_from) == (at(D), at(BLOCKED))
    # Usuarios already had the dates before they arrived, with the reason non_payment.
    assert sent(world) == (at(D), at(BLOCKED), "non_payment")
    assert world.users.last()["token"] == SERVICE_TOKEN
    assert world.users.last()["tenant_id"] == ORG_ID

    world.at(D)
    view = await world.service.get_status(TOKEN, ORG_ID)

    assert (view.account_status, view.access) == ("suspended", "read_only")
    assert len(world.users.calls) == 1  # nothing changed: Usuarios applies the date with its own clock


async def test_scenario_2_a_charge_started_before_the_payment_date_keeps_the_access_up_to_72_hours():
    world = world_at("2026-11-25T10:00:00Z")
    await start_charge(world, "2026-11-30T12:00:00Z")
    world.at(D)

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert (view.account_status, view.access) == ("active", "full")
    assert (view.state, view.payment_in_progress) == ("overdue", True)
    assert view.read_only_from == at(GRACE_END)
    assert sent(world) == (at(GRACE_END), at(BLOCKED), "non_payment")


async def test_scenario_3_the_charge_approved_after_the_payment_date_starts_a_new_period_at_the_approval():
    world = world_at("2026-11-25T10:00:00Z")
    payment = await start_charge(world, "2026-11-30T12:00:00Z")
    world.world.payments.set_status(payment, "approved", updated_at="2026-12-02T09:00:00Z")
    world.at("2026-12-02T09:30:00Z")

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert view.payment_due_at == at("2027-01-02T09:00:00Z")
    assert (view.account_status, view.access) == ("active", "full")
    assert sent(world) == (at("2027-01-02T09:00:00Z"), at("2027-02-02T09:00:00Z"), "non_payment")


async def test_scenario_4_the_grace_ends_after_72_hours_even_if_the_charge_is_still_pending():
    world = world_at("2026-11-25T10:00:00Z")
    await start_charge(world, "2026-11-30T12:00:00Z")
    world.at(GRACE_END)

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert (view.account_status, view.access, view.payment_in_progress) == ("suspended", "read_only", True)


async def test_scenario_5_a_rejected_charge_ends_the_grace_right_away():
    world = world_at("2026-11-25T10:00:00Z")
    payment = await start_charge(world, "2026-11-30T12:00:00Z")
    world.at("2026-12-02T08:00:00Z")
    await world.service.get_status(TOKEN, ORG_ID)  # still in grace
    world.world.payments.set_status(payment, "rejected")
    world.at("2026-12-02T09:00:00Z")

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert (view.account_status, view.access, view.read_only_from) == ("suspended", "read_only", at(D))
    assert sent(world) == (at(D), at(BLOCKED), "non_payment")


async def test_an_unverifiable_charge_counts_as_in_progress_but_never_gives_more_than_72_hours():
    world = world_at("2026-11-25T10:00:00Z")
    await start_charge(world, "2026-11-30T12:00:00Z")
    world.world.payments.fail_get = True
    world.at("2026-12-02T09:00:00Z")

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert (view.payment_in_progress, view.access, view.read_only_from) == (None, "full", at(GRACE_END))


async def test_scenario_6_starting_a_payment_after_the_payment_date_keeps_the_account_read_only():
    world = world_at("2026-11-25T10:00:00Z")
    await start_charge(world, "2026-12-10T10:00:00Z")

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert (view.account_status, view.access, view.read_only_from) == ("suspended", "read_only", at(D))


async def test_scenario_7_a_month_after_the_payment_date_the_account_is_blocked():
    world = world_at(BLOCKED)

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert (view.account_status, view.access) == ("suspended", "blocked")


async def test_scenario_8_a_payment_of_a_blocked_account_gives_the_access_back():
    world = world_at("2027-02-01T00:00:00Z")
    await world.service.get_status(TOKEN, ORG_ID)
    payment = await start_charge(world, "2027-02-15T09:00:00Z")
    world.world.payments.set_status(payment, "approved", updated_at="2027-02-15T10:00:00Z")
    world.at("2027-02-15T10:05:00Z")

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert view.payment_due_at == at("2027-03-15T10:00:00Z")
    assert (view.account_status, view.access) == ("active", "full")
    assert sent(world) == (at("2027-03-15T10:00:00Z"), at("2027-04-15T10:00:00Z"), "non_payment")


async def test_starting_a_payment_before_the_payment_date_tells_usuarios_the_grace():
    world = world_at("2026-11-25T10:00:00Z")
    await world.service.get_status(TOKEN, ORG_ID)

    await start_charge(world, "2026-11-30T12:00:00Z")

    assert sent(world) == (at(GRACE_END), at(BLOCKED), "non_payment")
    assert len(world.users.calls) == 2


# --- FR-018: the entry into force ---


async def test_an_organization_overdue_before_the_entry_into_force_is_read_only_only_from_it():
    world = world_at("2026-12-10T00:00:00Z", restrictions_start_at="2026-12-15T00:00:00Z")

    before = await world.service.get_status(TOKEN, ORG_ID)
    world.at("2026-12-15T00:00:00Z")
    after = await world.service.get_status(TOKEN, ORG_ID)

    assert (before.state, before.account_status, before.access) == ("overdue", "active", "full")
    assert before.payment_due_at == at(D)  # its payment date does not change
    assert (before.read_only_from, before.blocked_from) == (at("2026-12-15T00:00:00Z"), at("2027-01-15T00:00:00Z"))
    assert (after.account_status, after.access) == ("suspended", "read_only")


# --- FR-015: Usuarios does not answer ---


async def test_a_notification_that_usuarios_does_not_confirm_stays_pending_and_never_fails_the_operation():
    world = world_at("2026-11-25T10:00:00Z")
    world.users.fail_with = FakeUsersAccess.unavailable()

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert view.account_status == "active"
    stored = world.notifications.rows[ORG_ID]
    assert (stored.status, stored.attempts) == ("pending", 1)

    world.users.fail_with = None
    assert await world.notifier.retry_pending() == 1
    assert world.notifications.rows[ORG_ID].status == "confirmed"


async def test_without_a_service_identity_the_computation_is_kept_pending_and_nothing_is_sent():
    world = world_at("2026-11-25T10:00:00Z", with_identity=False)

    await world.service.get_status(TOKEN, ORG_ID)

    assert world.users.calls == []
    assert world.notifications.rows[ORG_ID].status == "pending"
    assert await world.notifier.retry_pending() == 0


async def test_nothing_is_told_when_the_owner_check_fails():
    world = world_at("2026-11-25T10:00:00Z")

    with pytest.raises(OrganizationNotFoundError):
        await world.service.get_status(TOKEN, uuid.uuid4())

    assert world.notifications.rows == {}


# ===================== story 2: cancel, and change one's mind =====================


async def paid_until_d(world: AccountWorld) -> None:
    """Make the organization «al corriente»: no trial, paid until `D`."""
    period = await world.world.periods.get(ORG_ID)
    period.trial_ends_at = None
    period.paid_until = at(D)


async def test_story_2_scenario_1_a_cancellation_takes_effect_when_what_was_paid_ends():
    world = world_at("2026-11-20T10:00:00Z")
    await world.service.get_status(TOKEN, ORG_ID)
    await paid_until_d(world)

    view = await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason="Cerramos la clínica")

    assert view.state == "current"
    assert (view.cancels_at, view.cancellation_reason) == (at(D), "Cerramos la clínica")
    assert (view.account_status, view.access) == ("active", "full")
    assert (view.read_only_from, view.blocked_from) == (at(D), at(D))
    assert sent(world) == (at(D), at(D), "cancelled")
    [cancellation] = world.world.periods.cancellations
    assert (cancellation.requested_by, cancellation.requested_at) == (OWNER, at("2026-11-20T10:00:00Z"))


async def test_story_2_scenario_2_from_its_date_the_account_is_cancelled_and_blocked():
    world = world_at("2026-11-20T10:00:00Z")
    await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)
    world.at(D)

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert (view.account_status, view.access) == ("cancelled", "blocked")
    assert len(world.users.calls) == 1  # Usuarios applies cancels_at by itself (FR-017)


async def test_story_2_scenario_3_resuming_before_the_date_goes_back_to_the_non_payment_rule():
    world = world_at("2026-11-20T10:00:00Z")
    await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason="Probando")
    world.at("2026-11-25T10:00:00Z")

    view = await world.service.resume(TOKEN, ORG_ID, resolved_by=OWNER)

    assert (view.cancels_at, view.cancellation_reason, view.account_status) == (None, None, "active")
    assert sent(world) == (at(D), at(BLOCKED), "non_payment")
    [cancellation] = world.world.periods.cancellations
    assert (cancellation.outcome, cancellation.resolved_by) == (CancellationOutcome.RESUMED, OWNER)


async def test_story_2_scenario_4_resuming_a_cancellation_that_took_effect_is_refused():
    world = world_at("2026-11-20T10:00:00Z")
    await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)
    world.at("2026-12-05T00:00:00Z")

    with pytest.raises(AccountAlreadyCancelledError):
        await world.service.resume(TOKEN, ORG_ID, resolved_by=OWNER)

    assert world.world.periods.cancellations[0].outcome == CancellationOutcome.ACTIVE


async def test_story_2_scenario_5_in_trial_the_cancellation_takes_effect_when_the_trial_ends():
    world = world_at("2026-11-25T10:00:00Z", plan=make_plan(trial_days=23))  # trial until 2026-12-10T18:00

    view = await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)

    assert view.state == "trial"
    assert view.cancels_at == at("2026-12-10T18:00:00Z") == view.trial_ends_at


async def test_story_2_scenario_6_without_anything_paid_the_cancellation_is_immediate():
    world = world_at("2026-12-05T10:00:00Z")  # overdue (and read only) since D

    view = await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)

    assert view.cancels_at == at("2026-12-05T10:00:00Z")
    assert (view.account_status, view.access) == ("cancelled", "blocked")
    assert sent(world) == (at("2026-12-05T10:00:00Z"), at("2026-12-05T10:00:00Z"), "cancelled")


async def test_story_2_scenario_6_also_when_the_account_is_already_blocked():
    world = world_at("2027-01-10T00:00:00Z")

    view = await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)

    assert (view.account_status, view.cancels_at) == ("cancelled", at("2027-01-10T00:00:00Z"))


async def test_story_2_scenario_7_cancelling_again_returns_the_same_cancellation_unchanged():
    world = world_at("2026-11-20T10:00:00Z")
    await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason="Primera")
    world.at("2026-11-22T10:00:00Z")

    view = await world.service.cancel(TOKEN, ORG_ID, requested_by=uuid.uuid4(), reason="Segunda")

    assert (view.cancels_at, view.cancellation_reason) == (at(D), "Primera")
    assert len(world.world.periods.cancellations) == 1
    assert len(world.users.calls) == 1


async def test_cancelling_an_account_that_is_already_cancelled_is_refused():
    world = world_at("2026-12-05T10:00:00Z")
    await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)

    with pytest.raises(AccountAlreadyCancelledError):
        await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)


async def test_resuming_without_a_cancellation_changes_nothing():
    world = world_at("2026-11-20T10:00:00Z")

    view = await world.service.resume(TOKEN, ORG_ID, resolved_by=OWNER)

    assert (view.cancels_at, view.account_status) == (None, "active")
    assert world.world.periods.cancellations == []


async def test_before_the_entry_into_force_a_cancellation_of_an_overdue_account_waits_for_it():
    world = world_at("2026-12-05T10:00:00Z", restrictions_start_at="2026-12-15T00:00:00Z")

    view = await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)

    assert (view.cancels_at, view.account_status) == (at("2026-12-15T00:00:00Z"), "active")


async def test_cancelling_checks_the_owner_first_and_changes_nothing_otherwise():
    world = world_at("2026-11-20T10:00:00Z")

    with pytest.raises(OrganizationNotFoundError):
        await world.service.cancel(TOKEN, uuid.uuid4(), requested_by=OWNER, reason=None)

    assert world.world.periods.cancellations == []


# ===================== story 3: a cancelled account comes back by paying =====================


async def test_story_3_a_cancelled_account_pays_and_starts_a_new_period_at_the_approval():
    world = world_at("2026-11-20T10:00:00Z")
    await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)
    world.at("2027-02-15T09:00:00Z")
    start = await world.service.start_payment(TOKEN, ORG_ID)  # scenario 1: like any other payment
    payment = world.world.payments.created()[-1]
    world.world.payments.set_status(payment, "approved", updated_at="2027-02-15T10:00:00Z")
    world.at("2027-02-15T10:05:00Z")

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert start.amount == make_plan().monthly_price
    assert (view.account_status, view.access, view.cancels_at) == ("active", "full", None)
    assert view.payment_due_at == at("2027-03-15T10:00:00Z")
    assert world.world.periods.cancellations[0].outcome == CancellationOutcome.PAID
    assert sent(world) == (at("2027-03-15T10:00:00Z"), at("2027-04-15T10:00:00Z"), "non_payment")


async def test_story_3_scenario_3_a_cheaper_plan_chosen_in_clinicas_sets_the_amount():
    cheaper = make_plan(2, name="Plan Básico", monthly_price="199.00", annual_price="1990.00")
    world = world_at("2026-12-05T10:00:00Z")
    world.world.plans.plans[cheaper.id] = cheaper
    await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)
    world.world.organizations.organization = make_organization(created_at=CREATED, subscription_id=2)

    start = await world.service.start_payment(TOKEN, ORG_ID)

    assert str(start.amount) == "199.00"


async def test_story_3_scenario_4_a_pending_charge_approved_ends_a_scheduled_cancellation_too():
    world = world_at("2026-11-20T10:00:00Z")
    payment = await start_charge(world, "2026-11-21T10:00:00Z")
    world.at("2026-11-22T10:00:00Z")
    await world.service.cancel(TOKEN, ORG_ID, requested_by=OWNER, reason=None)
    world.world.payments.set_status(payment, "approved", updated_at="2026-11-23T10:00:00Z")
    world.at("2026-11-23T10:05:00Z")

    view = await world.service.get_status(TOKEN, ORG_ID)

    assert view.cancels_at is None
    assert view.payment_due_at == at("2027-01-01T18:00:00Z")  # paid on time: it continues from D
    assert world.world.periods.cancellations[0].outcome == CancellationOutcome.PAID


# ===================== the periodic recalculation (FR-016) =====================


async def test_the_recalculation_reconciles_with_the_service_token_and_tells_usuarios():
    world = world_at("2026-11-25T10:00:00Z")
    payment = await start_charge(world, "2026-11-30T12:00:00Z")
    world.world.payments.set_status(payment, "approved", updated_at="2026-12-02T09:00:00Z")
    world.at("2026-12-02T09:30:00Z")
    calls_before = len(world.world.payments.get_calls)

    access = await world.service.refresh_as_service(ORG_ID)

    assert world.world.payments.service_get_calls == [payment]  # never the person's token
    assert len(world.world.payments.get_calls) == calls_before
    assert access.read_only_from == at("2027-01-02T09:00:00Z")
    assert sent(world) == (at("2027-01-02T09:00:00Z"), at("2027-02-02T09:00:00Z"), "non_payment")


async def test_the_recalculation_counts_an_unverifiable_charge_as_in_progress():
    world = world_at("2026-11-25T10:00:00Z")
    await start_charge(world, "2026-11-30T12:00:00Z")
    world.world.payments.fail_service_get = True
    world.at("2026-12-02T09:30:00Z")

    access = await world.service.refresh_as_service(ORG_ID)

    assert (access.access, access.read_only_from) == ("full", at(GRACE_END))


async def test_the_recalculation_of_an_organization_without_a_period_does_nothing():
    world = world_at("2026-11-25T10:00:00Z")

    assert await world.service.refresh_as_service(ORG_ID) is None
    assert world.users.calls == []


async def test_the_recalculation_creates_the_period_of_an_organization_nobody_consulted():
    world = world_at("2026-11-25T10:00:00Z")

    assert await world.service.has_period(ORG_ID) is False
    assert await world.service.ensure_period_as_service(make_organization(created_at=CREATED)) is True
    assert await world.service.has_period(ORG_ID) is True
    assert await world.service.list_organization_ids() == [ORG_ID]


async def test_an_organization_whose_plan_is_not_in_the_catalog_gets_no_period():
    world = world_at("2026-11-25T10:00:00Z")

    created = await world.service.ensure_period_as_service(make_organization(subscription_id=99))

    assert created is False
    assert await world.service.has_period(ORG_ID) is False

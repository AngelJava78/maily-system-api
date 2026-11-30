"""The Repositories of the account status against a real PostgreSQL (spec 015; research R2, R4, R8).

What must hold with simultaneous requests — one cancellation in force, a payment that ends it in the same
transaction, an outbox that never goes back to an older computation — is tested with sessions of their own.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from src.models.subscription_cancellation import CancellationOutcome
from src.repositories.account_access_notification_repository import AccountAccessNotificationRepository
from src.repositories.subscription_period_repository import ApplyOutcome, SubscriptionPeriodRepository
from tests.helpers import fetch_all

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
TRIAL_END = NOW + timedelta(days=14)
ORGANIZATION = uuid.UUID("0f4e2b9a-6d1c-4f7e-9a3b-5c8d7e6f1a2b")
OTHER = uuid.UUID("1f4e2b9a-6d1c-4f7e-9a3b-5c8d7e6f1a2b")
OWNER = uuid.UUID("7d3c1b2a-0000-4000-8000-0000000000aa")


@pytest.fixture(autouse=True)
async def empty_tables(engine: AsyncEngine, migrated_db: None) -> AsyncIterator[None]:
    async def truncate() -> None:
        async with engine.begin() as connection:
            await connection.execute(text("TRUNCATE subscription_charges, subscription_periods CASCADE"))

    await truncate()
    yield
    await truncate()


@asynccontextmanager
async def periods(engine: AsyncEngine) -> AsyncIterator[SubscriptionPeriodRepository]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield SubscriptionPeriodRepository(session)


@asynccontextmanager
async def outbox(engine: AsyncEngine) -> AsyncIterator[AccountAccessNotificationRepository]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield AccountAccessNotificationRepository(session)


async def create_period(engine: AsyncEngine, organization_id: uuid.UUID = ORGANIZATION) -> None:
    async with periods(engine) as repo:
        await repo.create_if_absent(organization_id, NOW, TRIAL_END)


async def cancel(engine: AsyncEngine, **overrides):
    values = {
        "organization_id": ORGANIZATION,
        "requested_by": OWNER,
        "requested_at": NOW,
        "cancels_at": TRIAL_END,
        "reason": "Cerramos",
        **overrides,
    }
    async with periods(engine) as repo:
        return await repo.create_cancellation(**values)


# --- the start of a charge ---


async def test_a_charge_keeps_the_start_that_the_service_gives_it(engine: AsyncEngine):
    await create_period(engine)
    async with periods(engine) as repo:
        charge = await repo.add_charge(
            organization_id=ORGANIZATION,
            payment_id=uuid.uuid4(),
            amount=Decimal("499.00"),
            billing_period="monthly",
            settles_due_at=TRIAL_END,
            attempt=1,
            initiated_at=NOW - timedelta(days=2),
        )
        [pending] = await repo.list_pending(ORGANIZATION)

    assert charge.initiated_at == pending.initiated_at == NOW - timedelta(days=2)


async def test_without_a_start_the_charge_takes_the_clock_of_the_database(engine: AsyncEngine):
    await create_period(engine)
    async with periods(engine) as repo:
        charge = await repo.add_charge(
            organization_id=ORGANIZATION,
            payment_id=uuid.uuid4(),
            amount=Decimal("499.00"),
            billing_period="monthly",
            settles_due_at=TRIAL_END,
            attempt=1,
        )

    assert charge.initiated_at == charge.created_at


# --- the cancellations ---


async def test_a_cancellation_is_kept_with_who_when_and_why(engine: AsyncEngine):
    await create_period(engine)

    cancellation, created = await cancel(engine)

    assert created is True
    assert (cancellation.requested_by, cancellation.requested_at, cancellation.cancels_at) == (OWNER, NOW, TRIAL_END)
    assert (cancellation.reason, cancellation.outcome) == ("Cerramos", CancellationOutcome.ACTIVE)
    async with periods(engine) as repo:
        assert (await repo.get_active_cancellation(ORGANIZATION)).id == cancellation.id
        assert await repo.get_active_cancellation(OTHER) is None


async def test_simultaneous_cancellations_leave_one_in_force_and_all_get_it(engine: AsyncEngine):
    await create_period(engine)

    results = await asyncio.gather(*(cancel(engine, reason=f"Motivo {n}") for n in range(8)))

    assert sum(created for _, created in results) == 1
    assert len({cancellation.id for cancellation, _ in results}) == 1
    [(count,)] = await fetch_all(engine, "SELECT count(*) FROM subscription_cancellations")
    assert count == 1


async def test_resuming_ends_the_cancellation_and_a_new_one_can_follow(engine: AsyncEngine):
    await create_period(engine)
    first, _ = await cancel(engine)

    async with periods(engine) as repo:
        assert await repo.resume_cancellation(first.id, resolved_at=NOW, resolved_by=OWNER) is True
        assert await repo.resume_cancellation(first.id, resolved_at=NOW, resolved_by=OWNER) is False
        assert await repo.get_active_cancellation(ORGANIZATION) is None
    second, created = await cancel(engine, reason=None)

    assert created is True and second.id != first.id
    rows = await fetch_all(engine, "SELECT outcome, resolved_by FROM subscription_cancellations ORDER BY created_at")
    assert sorted(rows, key=str) == sorted([("resumed", OWNER), ("active", None)], key=str)


async def test_applying_a_charge_ends_the_cancellation_in_force_as_paid_in_the_same_transaction(engine: AsyncEngine):
    await create_period(engine)
    await cancel(engine)
    async with periods(engine) as repo:
        charge = await repo.add_charge(
            organization_id=ORGANIZATION,
            payment_id=uuid.uuid4(),
            amount=Decimal("499.00"),
            billing_period="monthly",
            settles_due_at=TRIAL_END,
            attempt=1,
        )
        outcome = await repo.apply_charge(
            charge_id=charge.id,
            organization_id=ORGANIZATION,
            expected_paid_until=None,
            period_starts_at=TRIAL_END,
            period_ends_at=TRIAL_END + timedelta(days=31),
            resolved_at=NOW + timedelta(hours=1),
        )

    assert outcome is ApplyOutcome.APPLIED
    [(outcome_name, resolved_at, resolved_by)] = await fetch_all(
        engine, "SELECT outcome, resolved_at, resolved_by FROM subscription_cancellations"
    )
    assert (outcome_name, resolved_at, resolved_by) == ("paid", NOW + timedelta(hours=1), None)


async def test_a_stale_application_leaves_the_cancellation_in_force(engine: AsyncEngine):
    await create_period(engine)
    await cancel(engine)
    async with periods(engine) as repo:
        charge = await repo.add_charge(
            organization_id=ORGANIZATION,
            payment_id=uuid.uuid4(),
            amount=Decimal("499.00"),
            billing_period="monthly",
            settles_due_at=TRIAL_END,
            attempt=1,
        )
        outcome = await repo.apply_charge(
            charge_id=charge.id,
            organization_id=ORGANIZATION,
            expected_paid_until=TRIAL_END,  # not what is stored: nothing changes
            period_starts_at=TRIAL_END,
            period_ends_at=TRIAL_END + timedelta(days=31),
            resolved_at=NOW,
        )

    assert outcome is ApplyOutcome.STALE
    [(outcome_name,)] = await fetch_all(engine, "SELECT outcome FROM subscription_cancellations")
    assert outcome_name == "active"


async def test_the_organizations_with_a_period_are_walked_in_order(engine: AsyncEngine):
    identifiers = sorted(uuid.uuid4() for _ in range(5))
    for identifier in identifiers:
        await create_period(engine, identifier)

    async with periods(engine) as repo:
        first = await repo.list_organization_ids(limit=3)
        rest = await repo.list_organization_ids(after=first[-1], limit=3)

    assert first + rest == identifiers


# --- the outbox ---


async def record(engine: AsyncEngine, *, at: datetime, reason: str = "non_payment", blocked: datetime | None = None):
    async with outbox(engine) as repo:
        return await repo.record(
            ORGANIZATION,
            read_only_from=TRIAL_END,
            blocked_from=blocked or TRIAL_END + timedelta(days=31),
            reason=reason,
            computed_at=at,
        )


async def test_a_new_computation_is_pending_and_the_same_values_are_not_recorded_again(engine: AsyncEngine):
    await create_period(engine)

    stored = await record(engine, at=NOW)
    again = await record(engine, at=NOW + timedelta(hours=1))

    assert (stored.status, stored.attempts, stored.computed_at) == ("pending", 0, NOW)
    assert again is None
    async with outbox(engine) as repo:
        assert (await repo.get(ORGANIZATION)).computed_at == NOW


async def test_a_change_replaces_the_values_and_an_older_one_never_does(engine: AsyncEngine):
    await create_period(engine)
    await record(engine, at=NOW)

    newer = await record(engine, at=NOW + timedelta(minutes=5), reason="cancelled", blocked=TRIAL_END)
    older = await record(engine, at=NOW + timedelta(minutes=1), blocked=TRIAL_END + timedelta(days=40))

    assert (newer.reason, newer.computed_at) == ("cancelled", NOW + timedelta(minutes=5))
    assert older is None


async def test_a_change_at_the_same_instant_still_grows_the_computed_at(engine: AsyncEngine):
    await create_period(engine)
    await record(engine, at=NOW)

    stored = await record(engine, at=NOW, reason="cancelled", blocked=TRIAL_END)

    assert stored.computed_at == NOW + timedelta(microseconds=1)


async def test_a_delivery_confirms_only_the_computation_it_carried(engine: AsyncEngine):
    await create_period(engine)
    first = await record(engine, at=NOW)
    await record(engine, at=NOW + timedelta(minutes=1), reason="cancelled", blocked=TRIAL_END)

    async with outbox(engine) as repo:
        assert await repo.confirm(ORGANIZATION, first.computed_at, NOW + timedelta(minutes=2)) is False
        assert await repo.fail(ORGANIZATION, first.computed_at, NOW + timedelta(minutes=2)) is False
        current = await repo.get(ORGANIZATION)
        assert await repo.fail(ORGANIZATION, current.computed_at, NOW + timedelta(minutes=3)) is True
        assert (await repo.get(ORGANIZATION)).attempts == 1
        assert [p.organization_id for p in await repo.list_pending()] == [ORGANIZATION]
        assert await repo.confirm(ORGANIZATION, current.computed_at, NOW + timedelta(minutes=4)) is True
        assert (await repo.get(ORGANIZATION)).status == "confirmed"
        assert await repo.list_pending() == []


async def test_a_new_computation_after_a_confirmed_one_is_pending_again(engine: AsyncEngine):
    await create_period(engine)
    first = await record(engine, at=NOW)
    async with outbox(engine) as repo:
        await repo.confirm(ORGANIZATION, first.computed_at, NOW)

    stored = await record(engine, at=NOW + timedelta(days=1), reason="cancelled", blocked=TRIAL_END)

    assert (stored.status, stored.attempts) == ("pending", 0)
    [(confirmed_at, last_attempt_at)] = await fetch_all(
        engine, "SELECT confirmed_at, last_attempt_at FROM account_access_notifications"
    )
    assert (confirmed_at, last_attempt_at) == (None, None)


async def test_the_pending_ones_come_never_tried_first(engine: AsyncEngine):
    await create_period(engine)
    await create_period(engine, OTHER)
    tried = await record(engine, at=NOW)
    async with outbox(engine) as repo:
        await repo.fail(ORGANIZATION, tried.computed_at, NOW)
        await repo.record(OTHER, read_only_from=None, blocked_from=None, reason=None, computed_at=NOW)

        assert [p.organization_id for p in await repo.list_pending()] == [OTHER, ORGANIZATION]

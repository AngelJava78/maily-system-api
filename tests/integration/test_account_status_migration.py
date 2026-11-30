"""Migration 0013 (spec 015): the start of each charge, the cancellations and the outbox to Usuarios.

Reproduces `specs/015-account-suspension-cancellation/contracts/database-schema.sql`. The restrictions are
tested with direct inserts: the service never writes an invalid row, but the database must refuse it.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.helpers import Migrator, fetch_all

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
ORGANIZATION = uuid.UUID("0f4e2b9a-6d1c-4f7e-9a3b-5c8d7e6f1a2b")
CANCELLATION_CONSTRAINTS = {
    "subscription_cancellations_pkey",
    "subscription_cancellations_organization_id_fkey",
    "subscription_cancellations_outcome_check",
    "subscription_cancellations_cancels_at_check",
    "subscription_cancellations_reason_check",
    "subscription_cancellations_resolution_check",
}
NOTIFICATION_CONSTRAINTS = {
    "account_access_notifications_pkey",
    "account_access_notifications_organization_id_fkey",
    "account_access_notifications_reason_check",
    "account_access_notifications_dates_check",
    "account_access_notifications_status_check",
    "account_access_notifications_attempts_check",
}


@pytest.fixture
async def restore_head(migrator: Migrator):
    yield
    await migrator.upgrade("head")


async def names(engine: AsyncEngine, sql: str) -> set[str]:
    return {name for (name,) in await fetch_all(engine, sql)}


async def execute(engine: AsyncEngine, sql: str, **params) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(sql), params)


async def a_period(engine: AsyncEngine) -> None:
    await execute(engine, "TRUNCATE subscription_periods CASCADE")
    await execute(
        engine,
        "INSERT INTO subscription_periods (organization_id, started_at, trial_ends_at) VALUES (:o, :s, :t)",
        o=ORGANIZATION,
        s=NOW,
        t=NOW + timedelta(days=14),
    )


async def test_0013_creates_the_two_tables_their_constraints_indexes_and_triggers(
    engine: AsyncEngine, migrated_db: None
):
    tables = await names(engine, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    constraints = await names(engine, "SELECT conname FROM pg_constraint")
    indexes = await names(engine, "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
    triggers = await names(engine, "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")

    assert {"subscription_cancellations", "account_access_notifications"} <= tables
    assert CANCELLATION_CONSTRAINTS | NOTIFICATION_CONSTRAINTS <= constraints
    assert {
        "subscription_cancellations_active_key",
        "subscription_cancellations_organization_idx",
        "account_access_notifications_pending_idx",
    } <= indexes
    assert {
        "subscription_cancellations_set_updated_at",
        "account_access_notifications_set_updated_at",
    } <= triggers


async def test_0013_fills_the_start_of_the_existing_charges_and_downgrades_cleanly(
    engine: AsyncEngine, migrator: Migrator, restore_head
):
    await migrator.downgrade("0012")
    await a_period(engine)
    await execute(
        engine,
        "INSERT INTO subscription_charges (organization_id, payment_id, amount, currency, billing_period, "
        "settles_due_at, attempt, created_at) VALUES (:o, :p, 499, 'MXN', 'monthly', :d, 1, :c)",
        o=ORGANIZATION,
        p=uuid.uuid4(),
        d=NOW + timedelta(days=14),
        c=NOW - timedelta(days=3),
    )

    await migrator.upgrade("0013")

    [(initiated_at, created_at)] = await fetch_all(engine, "SELECT initiated_at, created_at FROM subscription_charges")
    assert initiated_at == created_at == NOW - timedelta(days=3)
    [(nullable,)] = await fetch_all(
        engine,
        "SELECT is_nullable FROM information_schema.columns "
        "WHERE table_name = 'subscription_charges' AND column_name = 'initiated_at'",
    )
    assert nullable == "NO"

    await migrator.downgrade("0012")

    tables = await names(engine, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    columns = await names(
        engine, "SELECT column_name FROM information_schema.columns WHERE table_name = 'subscription_charges'"
    )
    assert not {"subscription_cancellations", "account_access_notifications"} & tables
    assert "initiated_at" not in columns
    functions = await names(engine, "SELECT proname FROM pg_proc WHERE proname = 'set_updated_at'")
    assert functions == {"set_updated_at"}  # it belongs to 0001


async def insert_cancellation(engine: AsyncEngine, **overrides) -> None:
    values = {
        "o": ORGANIZATION,
        "requested_at": NOW,
        "cancels_at": NOW + timedelta(days=3),
        "reason": None,
        "outcome": "active",
        "resolved_at": None,
        "resolved_by": None,
        **overrides,
    }
    await execute(
        engine,
        "INSERT INTO subscription_cancellations (organization_id, requested_at, cancels_at, reason, outcome, "
        "resolved_at, resolved_by) VALUES (:o, :requested_at, :cancels_at, :reason, :outcome, :resolved_at, "
        ":resolved_by)",
        **values,
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"outcome": "effective"},
        {"cancels_at": NOW - timedelta(seconds=1)},
        {"reason": ""},
        {"reason": "x" * 501},
        {"outcome": "resumed"},  # without resolved_at
        {"outcome": "paid", "resolved_at": NOW, "resolved_by": uuid.uuid4()},
        {"resolved_at": NOW},  # active with a resolution
    ],
)
async def test_the_database_refuses_an_invalid_cancellation(engine: AsyncEngine, migrated_db: None, overrides):
    await a_period(engine)

    with pytest.raises(DBAPIError):
        await insert_cancellation(engine, **overrides)


async def test_the_database_allows_only_one_cancellation_in_force(engine: AsyncEngine, migrated_db: None):
    await a_period(engine)
    await insert_cancellation(engine, outcome="resumed", resolved_at=NOW)
    await insert_cancellation(engine)

    with pytest.raises(DBAPIError):
        await insert_cancellation(engine)


async def insert_notification(engine: AsyncEngine, **overrides) -> None:
    values = {
        "o": ORGANIZATION,
        "ro": NOW,
        "bf": NOW + timedelta(days=31),
        "reason": "non_payment",
        "status": "pending",
        "confirmed_at": None,
        "attempts": 0,
        **overrides,
    }
    await execute(
        engine,
        "INSERT INTO account_access_notifications (organization_id, read_only_from, blocked_from, reason, "
        "computed_at, status, confirmed_at, attempts) VALUES (:o, :ro, :bf, :reason, now(), :status, "
        ":confirmed_at, :attempts)",
        **values,
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"reason": "other"},
        {"reason": None},  # dates without a reason
        {"ro": None, "bf": None},  # a reason without dates
        {"ro": NOW + timedelta(days=40)},  # read only after blocked
        {"status": "sent"},
        {"status": "confirmed"},  # without confirmed_at
        {"confirmed_at": NOW},  # pending with confirmed_at
        {"attempts": -1},
    ],
)
async def test_the_database_refuses_an_invalid_notification(engine: AsyncEngine, migrated_db: None, overrides):
    await a_period(engine)

    with pytest.raises(DBAPIError):
        await insert_notification(engine, **overrides)


async def test_a_notification_without_restriction_is_allowed(engine: AsyncEngine, migrated_db: None):
    await a_period(engine)

    await insert_notification(engine, ro=None, bf=None, reason=None)

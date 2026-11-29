"""Migration 0012 makes every plan price greater than 0 without touching any price (spec 016,
FR-004 and FR-005)."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.helpers import Migrator, fetch_all, insert_subscription

CHECKS = ("subscriptions_monthly_price_check", "subscriptions_annual_price_check")


@pytest.fixture
async def restore_head(migrator: Migrator, engine: AsyncEngine):
    """Leaves the database at `head`, without the plans these tests add, whatever happens."""
    yield
    await remove_test_plans(engine)
    await migrator.upgrade("head")


async def remove_test_plans(engine: AsyncEngine) -> None:
    """Removes the plans of these tests and their modules (the foreign key does not cascade)."""
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "DELETE FROM subscription_modules WHERE subscription_id IN "
                "(SELECT id FROM subscriptions WHERE name LIKE 'Migración 0012%')"
            )
        )
        await connection.execute(text("DELETE FROM subscriptions WHERE name LIKE 'Migración 0012%'"))


async def definitions(engine: AsyncEngine) -> dict[str, str]:
    rows = await fetch_all(
        engine,
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'subscriptions'::regclass AND conname = ANY(:names)",
        names=list(CHECKS),
    )
    return dict(rows)


async def add_plan(engine: AsyncEngine, name: str, monthly: str, annual: str) -> int:
    async with AsyncSession(engine) as session:
        return await insert_subscription(
            session, name=name, monthly_price=monthly, annual_price=annual
        )


async def test_upgrade_requires_prices_greater_than_zero(
    migrator: Migrator, engine: AsyncEngine, restore_head
):
    await migrator.upgrade("head")

    found = await definitions(engine)

    assert found["subscriptions_monthly_price_check"] == "CHECK ((monthly_price > (0)::numeric))"
    assert found["subscriptions_annual_price_check"] == "CHECK ((annual_price > (0)::numeric))"


async def test_downgrade_goes_back_to_zero_or_more(
    migrator: Migrator, engine: AsyncEngine, restore_head
):
    await migrator.upgrade("head")
    await migrator.downgrade("0011")

    found = await definitions(engine)

    assert found["subscriptions_monthly_price_check"] == "CHECK ((monthly_price >= (0)::numeric))"
    assert found["subscriptions_annual_price_check"] == "CHECK ((annual_price >= (0)::numeric))"


async def test_upgrade_keeps_every_price(migrator: Migrator, engine: AsyncEngine, restore_head):
    await migrator.downgrade("0011")
    plan_id = await add_plan(engine, "Migración 0012 conserva", "0.01", "12990.00")

    await migrator.upgrade("head")

    [(monthly, annual)] = await fetch_all(
        engine, "SELECT monthly_price, annual_price FROM subscriptions WHERE id = :id", id=plan_id
    )
    assert (str(monthly), str(annual)) == ("0.01", "12990.00")


async def test_upgrade_stops_and_names_each_plan_with_a_zero_price(
    migrator: Migrator, engine: AsyncEngine, restore_head
):
    await migrator.downgrade("0011")
    monthly_id = await add_plan(engine, "Migración 0012 mensual", "0", "4990.00")
    annual_id = await add_plan(engine, "Migración 0012 anual", "499.00", "0.00")

    with pytest.raises(RuntimeError) as stopped:
        await migrator.upgrade("head")

    message = str(stopped.value)
    assert f"{monthly_id} «Migración 0012 mensual»" in message
    assert f"{annual_id} «Migración 0012 anual»" in message
    # Nothing changed: the old checks and both prices are still there.
    found = await definitions(engine)
    assert found["subscriptions_monthly_price_check"] == "CHECK ((monthly_price >= (0)::numeric))"
    rows = await fetch_all(
        engine,
        "SELECT monthly_price, annual_price FROM subscriptions WHERE id IN (:a, :b) ORDER BY id",
        a=monthly_id,
        b=annual_id,
    )
    assert [(str(m), str(y)) for m, y in rows] == [("0.00", "4990.00"), ("499.00", "0.00")]

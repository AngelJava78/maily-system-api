"""The periodic recalculation and the background job of the account status (spec 015, FR-015, FR-016)."""

import asyncio
import uuid
from contextlib import asynccontextmanager

import pytest

from src.integrations.errors import ClinicsApiUnavailable, OrganizationNotFound
from src.services.account_status_job import AccountStatusJob
from src.services.account_status_recalculation import AccountStatusRecalculation
from tests.account_support import SERVICE_TOKEN, AccountWorld, make_account_world
from tests.billing_support import ORG_ID, OTHER_ORG_ID, make_organization

CREATED = "2026-11-17T18:00:00Z"
THIRD_ORG_ID = uuid.UUID("2f4e2b9a-6d1c-4f7e-9a3b-5c8d7e6f1a2b")


class FakeClinicsDirectory:
    """Double of the two reads of the clinics API that the recalculation makes with the service token."""

    def __init__(self, *organizations) -> None:
        self.organizations = {organization.id: organization for organization in organizations}
        self.fail_list = False
        self.missing: set[uuid.UUID] = set()
        self.tokens: list[str] = []
        self.reads: list[uuid.UUID] = []

    async def list_organization_ids(self, token: str) -> list[uuid.UUID]:
        self.tokens.append(token)
        if self.fail_list:
            raise ClinicsApiUnavailable()
        return sorted(self.organizations)

    async def get_organization(self, token: str, organization_id: uuid.UUID):
        self.tokens.append(token)
        self.reads.append(organization_id)
        if organization_id in self.missing:
            raise OrganizationNotFound()
        return self.organizations[organization_id]


def recalculation(world: AccountWorld, directory: FakeClinicsDirectory, *, identity: bool = True):
    @asynccontextmanager
    async def services():
        yield world.service

    return AccountStatusRecalculation(
        period_services=services, clinics_api=directory, tokens=world.tokens if identity else None, page_size=2
    )


def organizations():
    return (
        make_organization(created_at=CREATED),
        make_organization(organization_id=OTHER_ORG_ID, created_at=CREATED),
        make_organization(organization_id=THIRD_ORG_ID, created_at=CREATED),
    )


async def test_a_cycle_creates_the_missing_periods_and_tells_usuarios_about_every_organization():
    world = make_account_world(now="2026-11-25T10:00:00Z", organization=make_organization(created_at=CREATED))
    await world.service.get_status("owner", ORG_ID)  # one organization was already consulted
    directory = FakeClinicsDirectory(*organizations())

    summary = await recalculation(world, directory).run_once()

    assert (summary.listed, summary.created, summary.refreshed, summary.failed) == (3, 2, 3, 0)
    assert sorted(directory.reads) == sorted([OTHER_ORG_ID, THIRD_ORG_ID])  # the known one is not read
    assert set(directory.tokens) == {SERVICE_TOKEN}  # never a person's token
    assert {call["tenant_id"] for call in world.users.calls} == {ORG_ID, OTHER_ORG_ID, THIRD_ORG_ID}


async def test_a_second_cycle_without_changes_tells_nothing_new():
    world = make_account_world(now="2026-11-25T10:00:00Z")
    directory = FakeClinicsDirectory(*organizations())
    job = recalculation(world, directory)
    await job.run_once()
    sent = len(world.users.calls)

    summary = await job.run_once()

    assert (summary.created, summary.refreshed) == (0, 3)
    assert len(world.users.calls) == sent


async def test_with_the_clinics_api_down_the_known_organizations_are_still_recalculated():
    world = make_account_world(now="2026-11-25T10:00:00Z", organization=make_organization(created_at=CREATED))
    await world.service.get_status("owner", ORG_ID)
    world.users.calls.clear()
    world.at("2026-11-30T12:00:00Z")
    await world.service.start_payment("owner", ORG_ID)  # a charge before D: the grace changes the dates
    world.users.calls.clear()
    directory = FakeClinicsDirectory(*organizations())
    directory.fail_list = True

    summary = await recalculation(world, directory).run_once()

    assert (summary.listed, summary.created, summary.refreshed) == (0, 0, 1)


async def test_without_a_service_identity_the_clinics_api_is_not_listed():
    world = make_account_world(now="2026-11-25T10:00:00Z", with_identity=False)
    directory = FakeClinicsDirectory(*organizations())

    summary = await recalculation(world, directory, identity=False).run_once()

    assert (summary.listed, summary.created) == (0, 0)
    assert directory.tokens == []


async def test_an_organization_that_cannot_be_read_is_skipped_and_the_others_go_on():
    world = make_account_world(now="2026-11-25T10:00:00Z")
    directory = FakeClinicsDirectory(*organizations())
    directory.missing = {OTHER_ORG_ID}

    summary = await recalculation(world, directory).run_once()

    assert (summary.listed, summary.created, summary.refreshed) == (3, 2, 2)


async def test_an_organization_that_fails_to_recalculate_does_not_stop_the_others():
    world = make_account_world(now="2026-11-25T10:00:00Z")
    directory = FakeClinicsDirectory(*organizations())
    original = world.service.refresh_as_service

    async def flaky(organization_id):
        if organization_id == OTHER_ORG_ID:
            raise RuntimeError("boom")
        return await original(organization_id)

    world.world.service.refresh_as_service = flaky

    summary = await recalculation(world, directory).run_once()

    assert (summary.refreshed, summary.failed) == (2, 1)


# --- the job ---


class FakeTime:
    """A monotonic clock that only moves when the job sleeps; stops the job after `limit` sleeps."""

    def __init__(self, limit: int) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []
        self.limit = limit

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        if len(self.sleeps) >= self.limit:
            raise asyncio.CancelledError
        self.now += seconds


async def test_the_job_recalculates_at_once_and_then_on_each_cadence():
    events: list[tuple[str, float]] = []
    time = FakeTime(limit=8)

    async def recalculate():
        events.append(("recalculate", time.now))

    async def retry():
        events.append(("retry", time.now))

    job = AccountStatusJob(
        recalculate=recalculate,
        retry_pending=retry,
        recalculation_interval_seconds=1000,
        retry_interval_seconds=300,
        sleep=time.sleep,
        monotonic=time.monotonic,
    )

    with pytest.raises(asyncio.CancelledError):
        await job.run()

    assert events[0] == ("recalculate", 0.0)
    assert [moment for name, moment in events if name == "retry"][:3] == [300.0, 600.0, 900.0]
    assert ("recalculate", 1000.0) in events


async def test_a_failing_pass_never_stops_the_job():
    time = FakeTime(limit=4)
    calls = {"recalculate": 0, "retry": 0}

    async def recalculate():
        calls["recalculate"] += 1
        raise RuntimeError("the database is down")

    async def retry():
        calls["retry"] += 1
        raise RuntimeError("the users API is down")

    job = AccountStatusJob(
        recalculate=recalculate,
        retry_pending=retry,
        recalculation_interval_seconds=10,
        retry_interval_seconds=10,
        sleep=time.sleep,
        monotonic=time.monotonic,
    )

    with pytest.raises(asyncio.CancelledError):
        await job.run()

    assert calls["recalculate"] >= 2 and calls["retry"] >= 2


async def test_the_job_starts_in_the_background_and_stops_cleanly():
    started = asyncio.Event()

    async def recalculate():
        started.set()

    async def retry():
        return None

    job = AccountStatusJob(
        recalculate=recalculate,
        retry_pending=retry,
        recalculation_interval_seconds=3600,
        retry_interval_seconds=3600,
    )

    job.start()
    await asyncio.wait_for(started.wait(), 2)
    await job.stop()
    await job.stop()  # a second stop is harmless

"""Support for the tests of the account status (spec 015): doubles of the outbox, the users API and the
service token, and a world that wires the real Service and the real Notifier with them.

No fixtures here (they live in `conftest.py`). The doubles keep the semantics of the real ones: the outbox
only records a computation whose values changed and whose `computed_at` is newer, and only confirms the
computation that a delivery carried.
"""

import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from src.integrations.errors import (
    AccountAccessNotAccepted,
    ServiceIdentityUnavailable,
    UsersApiUnavailable,
)
from src.repositories.account_access_notification_repository import StoredAccess
from src.services.account_access_notifier import AccountAccessNotifier
from tests.billing_support import World, at, make_world

SERVICE_TOKEN = "service-identity-token"


class FakeNotifications:
    """Double of `AccountAccessNotificationRepository`, in memory."""

    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, StoredAccess] = {}
        self.confirmed_at: dict[uuid.UUID, datetime] = {}
        self.last_attempt_at: dict[uuid.UUID, datetime] = {}

    async def get(self, organization_id: uuid.UUID) -> StoredAccess | None:
        return self.rows.get(organization_id)

    async def record(
        self,
        organization_id: uuid.UUID,
        *,
        read_only_from: datetime | None,
        blocked_from: datetime | None,
        reason: str | None,
        computed_at: datetime,
    ) -> StoredAccess | None:
        stored = self.rows.get(organization_id)
        values = (read_only_from, blocked_from, reason)
        if stored is not None and (
            (stored.read_only_from, stored.blocked_from, stored.reason) == values
            or stored.computed_at > computed_at
        ):
            return None
        if stored is not None:  # it always grows, like the real Repository
            computed_at = max(computed_at, stored.computed_at + timedelta(microseconds=1))
        row = StoredAccess(organization_id, read_only_from, blocked_from, reason, computed_at, "pending", 0)
        self.rows[organization_id] = row
        self.confirmed_at.pop(organization_id, None)
        self.last_attempt_at.pop(organization_id, None)
        return row

    async def confirm(self, organization_id: uuid.UUID, computed_at: datetime, at_: datetime) -> bool:
        stored = self.rows.get(organization_id)
        if stored is None or stored.computed_at != computed_at:
            return False
        self.rows[organization_id] = replace(stored, status="confirmed")
        self.confirmed_at[organization_id] = at_
        self.last_attempt_at[organization_id] = at_
        return True

    async def fail(self, organization_id: uuid.UUID, computed_at: datetime, at_: datetime) -> bool:
        stored = self.rows.get(organization_id)
        if stored is None or stored.computed_at != computed_at or stored.status != "pending":
            return False
        self.rows[organization_id] = replace(stored, attempts=stored.attempts + 1)
        self.last_attempt_at[organization_id] = at_
        return True

    async def list_pending(self, limit: int = 100) -> list[StoredAccess]:
        pending = [row for row in self.rows.values() if row.status == "pending"]
        pending.sort(key=lambda row: (self.last_attempt_at.get(row.organization_id) is not None, str(row.organization_id)))
        return pending[:limit]


class FakeUsersAccess:
    """Double of `UsersApiClient.put_account_access`: records every call; `fail_with` makes it raise."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_with: Exception | None = None

    async def put_account_access(
        self,
        service_token: str,
        tenant_id: uuid.UUID,
        *,
        read_only_from: datetime | None,
        blocked_from: datetime | None,
        reason: str | None,
        computed_at: datetime,
    ) -> None:
        self.calls.append(
            {
                "token": service_token,
                "tenant_id": tenant_id,
                "read_only_from": read_only_from,
                "blocked_from": blocked_from,
                "reason": reason,
                "computed_at": computed_at,
            }
        )
        if self.fail_with is not None:
            raise self.fail_with

    def last(self) -> dict[str, Any]:
        return self.calls[-1]

    @staticmethod
    def unavailable() -> Exception:
        return UsersApiUnavailable()

    @staticmethod
    def refused(status: int) -> Exception:
        return AccountAccessNotAccepted(status)


class FakeTokens:
    """Double of `ServiceTokenProvider`."""

    def __init__(self) -> None:
        self.fail = False
        self.forgotten = 0
        self.calls = 0

    async def get_token(self) -> str:
        self.calls += 1
        if self.fail:
            raise ServiceIdentityUnavailable()
        return SERVICE_TOKEN

    def forget(self) -> None:
        self.forgotten += 1


@dataclass
class AccountWorld:
    """A `World` of the subscription periods plus the real Notifier and its doubles."""

    world: World
    notifications: FakeNotifications
    users: FakeUsersAccess
    tokens: FakeTokens | None
    notifier: AccountAccessNotifier

    @property
    def service(self) -> Any:
        return self.world.service

    def at(self, text: str) -> None:
        self.world.at(text)


def make_account_world(
    *,
    now: str = "2026-11-20T10:00:00Z",
    restrictions_start_at: str = "2020-01-01T00:00:00Z",
    with_identity: bool = True,
    **world_options: Any,
) -> AccountWorld:
    """The Service of the periods with a real Notifier over in-memory doubles (no network, no database)."""
    notifications = FakeNotifications()
    users = FakeUsersAccess()
    tokens = FakeTokens() if with_identity else None
    clock_holder: dict[str, Any] = {}

    class _Clock:  # the world's clock, created below
        def now(self) -> datetime:
            return clock_holder["clock"].now()

        def monotonic(self) -> float:
            return clock_holder["clock"].monotonic()

    notifier = AccountAccessNotifier(notifications, users, tokens, _Clock())
    world = make_world(now=now, restrictions_start_at=restrictions_start_at, notifier=notifier, **world_options)
    clock_holder["clock"] = world.clock
    return AccountWorld(world, notifications, users, tokens, notifier)


__all__ = [
    "SERVICE_TOKEN",
    "AccountWorld",
    "FakeNotifications",
    "FakeTokens",
    "FakeUsersAccess",
    "at",
    "make_account_world",
]

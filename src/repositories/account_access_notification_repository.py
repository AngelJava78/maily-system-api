from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.account_access_notification import AccountAccessNotification, NotificationStatus
from src.repositories.transactions import execute_and_commit


@dataclass(frozen=True, slots=True)
class StoredAccess:
    """A row of the outbox as the Service sees it: a plain snapshot, detached from any session."""

    organization_id: UUID
    read_only_from: datetime | None
    blocked_from: datetime | None
    reason: str | None
    computed_at: datetime
    status: str
    attempts: int


def _snapshot(row: AccountAccessNotification) -> StoredAccess:
    return StoredAccess(
        organization_id=row.organization_id,
        read_only_from=row.read_only_from,
        blocked_from=row.blocked_from,
        reason=row.reason,
        computed_at=row.computed_at,
        status=row.status,
        attempts=row.attempts,
    )


class AccountAccessNotificationRepository:
    """All the persistence of the notifications to the users API (spec 015, FR-014, FR-015).

    The only layer that builds queries over `account_access_notifications`. It holds no business rule: the
    Service decides what to compute and when to send; the Repository keeps the outbox consistent with
    simultaneous writers — a newer computation is never replaced by an older one, and a delivery only
    confirms the computation that it carried (compare-and-swap on `computed_at`).
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, organization_id: UUID) -> StoredAccess | None:
        statement = (
            select(AccountAccessNotification)
            .where(AccountAccessNotification.organization_id == organization_id)
            .execution_options(populate_existing=True)
        )
        row = (await self._session.scalars(statement)).one_or_none()
        return None if row is None else _snapshot(row)

    async def record(
        self,
        organization_id: UUID,
        *,
        read_only_from: datetime | None,
        blocked_from: datetime | None,
        reason: str | None,
        computed_at: datetime,
    ) -> StoredAccess | None:
        """Keep a new computation as pending and commit; `None` when nothing changed.

        Inserts the row, or replaces it only when one of the three values differs from the stored ones and
        the stored computation is not newer: equal values keep their `computed_at` (repeating is harmless)
        and an older computation that arrives late never replaces a newer one. The stored `computed_at`
        always grows (at least by a microsecond), because the users API ignores a notification whose
        `computed_at` is not later than the one it holds.
        """
        table = AccountAccessNotification.__table__
        insert = postgresql_insert(AccountAccessNotification).values(
            organization_id=organization_id,
            read_only_from=read_only_from,
            blocked_from=blocked_from,
            reason=reason,
            computed_at=computed_at,
            status=NotificationStatus.PENDING,
            attempts=0,
        )
        excluded = insert.excluded
        statement = insert.on_conflict_do_update(
            index_elements=[AccountAccessNotification.organization_id],
            set_={
                "read_only_from": excluded.read_only_from,
                "blocked_from": excluded.blocked_from,
                "reason": excluded.reason,
                "computed_at": func.greatest(
                    excluded.computed_at, table.c.computed_at + timedelta(microseconds=1)
                ),
                "status": NotificationStatus.PENDING,
                "attempts": 0,
                "last_attempt_at": None,
                "confirmed_at": None,
            },
            where=(
                (
                    table.c.read_only_from.is_distinct_from(excluded.read_only_from)
                    | table.c.blocked_from.is_distinct_from(excluded.blocked_from)
                    | table.c.reason.is_distinct_from(excluded.reason)
                )
                & (table.c.computed_at <= excluded.computed_at)
            ),
        ).returning(AccountAccessNotification.organization_id)
        if await execute_and_commit(self._session, statement) is None:
            return None
        return await self.get(organization_id)

    async def confirm(self, organization_id: UUID, computed_at: datetime, at: datetime) -> bool:
        """The users API confirmed the computation of `computed_at`: mark it confirmed and commit.

        `False` when the row now holds another computation (a newer one arrived meanwhile): that one stays
        pending and is sent on its own.
        """
        statement = (
            update(AccountAccessNotification)
            .where(
                AccountAccessNotification.organization_id == organization_id,
                AccountAccessNotification.computed_at == computed_at,
            )
            .values(status=NotificationStatus.CONFIRMED, confirmed_at=at, last_attempt_at=at)
            .returning(AccountAccessNotification.organization_id)
        )
        return await execute_and_commit(self._session, statement) is not None

    async def fail(self, organization_id: UUID, computed_at: datetime, at: datetime) -> bool:
        """A delivery of the computation of `computed_at` failed: count it and commit (it stays pending)."""
        statement = (
            update(AccountAccessNotification)
            .where(
                AccountAccessNotification.organization_id == organization_id,
                AccountAccessNotification.computed_at == computed_at,
                AccountAccessNotification.status == NotificationStatus.PENDING,
            )
            .values(
                attempts=AccountAccessNotification.attempts + 1,
                last_attempt_at=at,
            )
            .returning(AccountAccessNotification.organization_id)
        )
        return await execute_and_commit(self._session, statement) is not None

    async def list_pending(self, limit: int = 100) -> list[StoredAccess]:
        """The pending notifications, the never tried and the least recently tried first."""
        statement = (
            select(AccountAccessNotification)
            .where(AccountAccessNotification.status == NotificationStatus.PENDING)
            .order_by(
                AccountAccessNotification.last_attempt_at.asc().nulls_first(),
                AccountAccessNotification.organization_id,
            )
            .limit(limit)
            .execution_options(populate_existing=True)
        )
        return [_snapshot(row) for row in (await self._session.scalars(statement)).all()]
